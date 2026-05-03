from __future__ import annotations

import csv
import io
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from loguru import logger

from cleanpilot.core.cleaner import DiskCleaner
from cleanpilot.core.cache_migration_types import STRATEGY_LABELS
from cleanpilot.core.junction_utils import JunctionError, create_junction, is_junction, remove_junction
from cleanpilot.core.migration_models import (
    CacheMigrationCheckResult,
    CacheMigrationRecord,
    CacheMigrationRule,
    MigrationPlan,
    MigrationResult,
)
from cleanpilot.core.migration_safety import validate_migration_paths
from cleanpilot.core.models import ScanRuleResult, ScanSummary, ScanTargetItem
from cleanpilot.core.path_utils import expand_env_vars
from cleanpilot.core.size_utils import format_bytes
from cleanpilot.storage.migration_records_repository import MigrationRecordsRepository

if os.name == "nt":
    import ctypes
    import winreg


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _now_compact() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _measure_directory(path: Path) -> tuple[int, int]:
    file_count = 0
    total_size = 0
    try:
        for file_path in path.rglob("*"):
            try:
                if file_path.is_file():
                    file_count += 1
                    total_size += file_path.stat().st_size
            except OSError:
                continue
    except OSError:
        pass
    return file_count, total_size


def _configured_target_root(rule: CacheMigrationRule, target_root: str) -> str:
    return (target_root or "").strip() or (rule.target_base_dir or "").strip()


def _target_relative_path(rule: CacheMigrationRule) -> Path:
    return Path(rule.target_relative_path.replace("/", os.sep))


def _target_paths(rule: CacheMigrationRule, target_root: str) -> tuple[Path, Path]:
    root = _configured_target_root(rule, target_root)
    source = Path(expand_env_vars(rule.source_path_template)).expanduser().resolve(strict=False)
    rel = _target_relative_path(rule)
    if not root:
        return source, rel
    target = (Path(root).expanduser().resolve(strict=False) / rel).resolve(strict=False)
    return source, target


def _disk_free_bytes(path: Path) -> int:
    """目标路径可能尚未创建，需在 Windows 上对盘符根目录统计剩余空间。"""
    try:
        p = path.resolve(strict=False)
        if os.name == "nt" and p.drive:
            root = Path(p.drive + "\\")
            usage = shutil.disk_usage(str(root))
            return int(usage.free)
        cur = p
        while not cur.exists() and cur != cur.parent:
            cur = cur.parent
        usage = shutil.disk_usage(str(cur))
        return int(usage.free)
    except OSError:
        return 0


def _running_process_images() -> set[str]:
    if os.name != "nt":
        return set()
    try:
        creationflags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
        proc = subprocess.run(
            ["tasklist", "/fo", "csv", "/nh"],
            capture_output=True,
            text=True,
            timeout=90,
            creationflags=creationflags,
        )
        if proc.returncode != 0:
            return set()
        reader = csv.reader(io.StringIO(proc.stdout))
        names: set[str] = set()
        for row in reader:
            if row:
                names.add(row[0].strip('"').casefold())
        return names
    except Exception as exc:
        logger.warning("读取进程列表失败: {}", exc)
        return set()


def _processes_running(rule: CacheMigrationRule) -> list[str]:
    if not rule.process_names:
        return []
    running = _running_process_images()
    blocked: list[str] = []
    for name in rule.process_names:
        key = name.strip().casefold()
        if key and key in running:
            blocked.append(name)
    return blocked


def _get_user_env(name: str) -> str | None:
    if os.name != "nt":
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment", 0, winreg.KEY_READ) as key:
            try:
                value, _ = winreg.QueryValueEx(key, name)
                return str(value)
            except OSError:
                return None
    except OSError:
        return None


def _set_user_env(name: str, value: str) -> None:
    if os.name != "nt":
        raise RuntimeError("仅支持 Windows 用户环境变量。")
    reg_type = winreg.REG_EXPAND_SZ if "%" in value else winreg.REG_SZ
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, r"Environment", 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, name, 0, reg_type, value)
    _notify_env_change()


def _delete_user_env(name: str) -> None:
    if os.name != "nt":
        return
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment", 0, winreg.KEY_SET_VALUE) as key:
            try:
                winreg.DeleteValue(key, name)
            except FileNotFoundError:
                pass
        _notify_env_change()
    except OSError:
        pass


def _notify_env_change() -> None:
    if os.name != "nt":
        return
    try:
        HWND_BROADCAST = 0xFFFF
        WM_SETTINGCHANGE = 0x001A
        SMTO_ABORTIFHUNG = 0x0002
        buf = ctypes.create_unicode_buffer("Environment")
        ctypes.windll.user32.SendMessageTimeoutW(
            HWND_BROADCAST,
            WM_SETTINGCHANGE,
            0,
            buf,
            SMTO_ABORTIFHUNG,
            5000,
            ctypes.byref(ctypes.c_ulong()),
        )
    except Exception as exc:
        logger.warning("广播环境变量变更失败: {}", exc)


def _npm_config_get_cache() -> str | None:
    try:
        creationflags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
        proc = subprocess.run(
            ["cmd", "/c", "npm config get cache"],
            capture_output=True,
            text=True,
            timeout=120,
            creationflags=creationflags,
        )
        val = (proc.stdout or "").strip().strip('"')
        if not val or val.lower() == "undefined":
            return None
        return val
    except Exception as exc:
        logger.warning("npm config get cache 失败: {}", exc)
        return None


def _run_shell_command(command: str) -> tuple[int, str, str]:
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW") else 0
    proc = subprocess.run(
        ["cmd", "/c", command],
        capture_output=True,
        text=True,
        timeout=300,
        creationflags=creationflags,
    )
    return proc.returncode, (proc.stdout or "").strip(), (proc.stderr or "").strip()


def _target_has_files(target: Path) -> bool:
    if not target.exists():
        return False
    try:
        return any(target.iterdir())
    except OSError:
        return True


def _paths_equal(a: str, b: str) -> bool:
    def key(value: str) -> str:
        return (
            str(Path(expand_env_vars(value)).expanduser().resolve(strict=False))
            .replace("/", "\\")
            .rstrip("\\")
            .casefold()
        )

    try:
        return key(a) == key(b)
    except (OSError, ValueError):
        return a.strip().rstrip("\\").casefold() == b.strip().rstrip("\\").casefold()


class CacheMigrationService:
    def __init__(self, records: MigrationRecordsRepository | None = None) -> None:
        self.records = records or MigrationRecordsRepository()

    def is_command_available(self, command: str) -> bool:
        return shutil.which(command) is not None

    def run_command(self, args: list[str]) -> tuple[bool, str, str]:
        if not args:
            return False, "", "命令不能为空。"
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW") else 0
        command_args = args
        if os.name == "nt":
            command_args = ["cmd", "/d", "/s", "/c", subprocess.list2cmdline(args)]
        try:
            proc = subprocess.run(
                command_args,
                capture_output=True,
                text=True,
                timeout=120,
                shell=False,
                creationflags=creationflags,
            )
        except FileNotFoundError as exc:
            return False, "", f"命令不存在：{exc.filename or args[0]}"
        except subprocess.TimeoutExpired:
            return False, "", "命令执行超时。"
        except Exception as exc:
            return False, "", f"{type(exc).__name__}: {exc}"
        return proc.returncode == 0, (proc.stdout or "").strip(), (proc.stderr or "").strip()

    def get_npm_cache_path(self) -> str | None:
        ok, out, err = self.run_command(["npm", "config", "get", "cache"])
        if not ok:
            logger.warning("npm config get cache 失败: {}", err)
            return None
        val = out.strip().strip('"')
        if not val or val.lower() in {"undefined", "null"}:
            return None
        return str(Path(val).expanduser().resolve(strict=False))

    def set_npm_cache_path(self, target_path: str) -> tuple[bool, str]:
        target = Path(target_path).expanduser().resolve(strict=False)
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return False, f"创建目标目录失败：{exc}"
        ok, out, err = self.run_command(["npm", "config", "set", "cache", str(target), "--global"])
        if not ok:
            return False, err or out or "npm config set cache 执行失败。"
        return True, out or f"已配置 npm cache：{target}"

    def verify_npm_cache_path(self, target_path: str) -> tuple[bool, str]:
        current = self.get_npm_cache_path()
        if current is None:
            return False, "无法读取 npm 当前 cache 路径。"
        expected = str(Path(target_path).expanduser().resolve(strict=False))
        if _paths_equal(current, expected):
            return True, f"验证成功：npm cache = {current}"
        return False, f"验证失败：当前为 {current}，预期为 {expected}"

    def get_default_old_npm_cache_paths(self) -> list[Path]:
        home = Path.home()
        return [
            home / "AppData" / "Local" / "npm-cache",
            home / "AppData" / "Roaming" / "npm-cache",
        ]

    def get_user_npmrc_path(self) -> Path:
        return Path.home() / ".npmrc"

    def set_npm_cache_by_npmrc(self, target_path: str) -> tuple[bool, str]:
        target = Path(target_path).expanduser().resolve(strict=False)
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return False, f"创建目标目录失败：{exc}"

        npmrc = self.get_user_npmrc_path()
        try:
            lines = npmrc.read_text(encoding="utf-8").splitlines() if npmrc.exists() else []
            cache_line = f"cache={target}"
            replaced = False
            output: list[str] = []
            for line in lines:
                if re.match(r"^\s*cache\s*=", line):
                    if not replaced:
                        output.append(cache_line)
                        replaced = True
                    continue
                output.append(line)
            if not replaced:
                output.append(cache_line)
            npmrc.write_text("\n".join(output) + "\n", encoding="utf-8")
        except OSError as exc:
            return False, f"写入 .npmrc 失败：{exc}"
        return True, f"已写入用户 .npmrc：{npmrc}"

    def delete_directory(self, path: Path) -> tuple[bool, str]:
        target = path.expanduser().resolve(strict=False)
        ok, reason = self._validate_old_npm_cache_path(target)
        if not ok:
            return False, reason
        file_count, total_size = _measure_directory(target)
        summary = ScanSummary(
            total_files=file_count,
            total_bytes=total_size,
            rule_results=[
                ScanRuleResult(
                    rule_id="npm_cache_old_cleanup",
                    rule_name="旧 npm-cache 清理",
                    risk_level="medium",
                    delete_target="directory",
                    delete_mode="permanent",
                    file_count=file_count,
                    total_bytes=total_size,
                    status="ok",
                    root_paths=[str(target)],
                    targets=[
                        ScanTargetItem(
                            rule_id="npm_cache_old_cleanup",
                            rule_name="旧 npm-cache 清理",
                            risk_level="medium",
                            path=str(target),
                            size=total_size,
                            file_count=file_count,
                            delete_target="directory",
                            delete_mode="permanent",
                            is_link=is_junction(target),
                        )
                    ],
                )
            ],
        )
        clean_summary = DiskCleaner().clean_scan_summary(summary)
        if clean_summary.failed_files:
            errors = [r.error_message for r in clean_summary.file_results if r.error_message]
            return False, "；".join(errors) or "删除失败。"
        return True, f"已删除旧 npm-cache：{target}（{file_count} 个文件，约 {format_bytes(total_size)}）"

    def _validate_old_npm_cache_path(self, path: Path) -> tuple[bool, str]:
        if not path.exists():
            return False, "旧缓存目录不存在，无需清理。"
        if not path.is_dir():
            return False, "路径不是目录。"
        key = str(path).replace("/", "\\").casefold()
        if "\\node_modules" in key or key.endswith("\\node_modules"):
            return False, "拒绝删除项目 node_modules。"
        forbidden_roots = [
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
        ]
        for root in forbidden_roots:
            try:
                path.relative_to(root)
                return False, "拒绝删除 Program Files 下的目录。"
            except ValueError:
                pass
        if path.name.casefold() != "npm-cache":
            return False, "仅允许清理名为 npm-cache 的旧缓存目录。"
        roaming_npm = Path.home() / "AppData" / "Roaming" / "npm"
        if _paths_equal(str(path), str(roaming_npm)):
            return False, "拒绝删除 npm 全局命令目录。"
        return True, "路径检查通过。"

    def resolve_paths(self, rule: CacheMigrationRule, target_root: str) -> tuple[Path, Path]:
        return _target_paths(rule, target_root)

    def check_rule(self, rule: CacheMigrationRule, target_root: str) -> CacheMigrationCheckResult:
        messages: list[str] = []
        warnings: list[str] = []
        errors: list[str] = []
        configured_root = _configured_target_root(rule, target_root)
        rel = _target_relative_path(rule)
        source, target = _target_paths(rule, target_root)
        source_s = str(source)
        target_s = str(target)
        active = self.records.find_active(rule.rule_id)
        source_exists = source.exists()
        source_is_junction = is_junction(source) if source_exists else False
        target_exists = target.exists() if configured_root else False
        file_count = 0
        total_size = 0
        if source_exists and source.is_dir():
            file_count, total_size = _measure_directory(source)
        elif source_exists and source.is_file():
            errors.append("源路径为文件，当前版本仅支持目录。")

        is_valid = True
        if not configured_root:
            is_valid = False
            errors.append("目标根目录不能为空，请选择其他磁盘上的目标目录。")
        if rel.is_absolute() or any(part == ".." for part in rel.parts):
            is_valid = False
            errors.append("目标相对路径必须是目标根目录下的相对路径，不能是绝对路径或包含 ..。")
        if is_valid:
            is_valid, safety_warnings, safety_errors = validate_migration_paths(source_s, target_s)
            warnings.extend(safety_warnings)
            errors.extend(safety_errors)

        free_bytes = _disk_free_bytes(target) if configured_root else 0
        if configured_root:
            messages.append(f"目标盘剩余空间：{format_bytes(free_bytes)}。")

        env_points = False
        current_env: str | None = None
        if rule.strategy == "env" and rule.env_name:
            current_env = _get_user_env(rule.env_name)
            if current_env:
                messages.append(f"用户环境变量 {rule.env_name} 当前值：{current_env}")
                env_points = _paths_equal(current_env, target_s)
            else:
                messages.append(f"用户环境变量 {rule.env_name} 未设置。")

        if rule.strategy == "detect_only":
            messages.append("该规则为「仅检测」策略，不允许执行迁移。")
            if not source_exists:
                status = "source_missing"
                can_migrate = False
                messages.append("源路径不存在（可能尚未生成缓存）。")
            else:
                status = "detect_only"
                can_migrate = False
        elif active:
            status = "migrated"
            can_migrate = False
            messages.append("迁移记录中存在未恢复的成功迁移，状态视为已迁移。")
        elif source_is_junction:
            status = "migrated"
            can_migrate = False
            warnings.append("源路径已是目录联接（Junction），可能已完成迁移。")
        elif not is_valid:
            status = "failed"
            can_migrate = False
        elif env_points and rule.strategy == "env":
            status = "migrated"
            can_migrate = False
            messages.append("环境变量已指向当前目标路径。")
        elif not source_exists:
            status = "source_missing"
            can_migrate = False
            messages.append("源路径不存在（可能尚未生成缓存）。")
        elif _target_has_files(target) and not (active or source_is_junction):
            status = "target_exists"
            can_migrate = False
            errors.append("目标路径已存在且非空，为避免覆盖，请先清理或更换目标根目录。")
        elif source_exists and total_size > free_bytes:
            status = "failed"
            can_migrate = False
            errors.append(
                f"目标盘剩余空间不足（需要约 {format_bytes(total_size)}，可用 {format_bytes(free_bytes)}）。"
            )
        elif errors:
            status = "failed"
            can_migrate = False
        else:
            status = "ready"
            can_migrate = rule.strategy != "detect_only" and not errors

        if rule.strategy == "detect_only":
            can_migrate = False

        return CacheMigrationCheckResult(
            rule_id=rule.rule_id,
            rule_name=rule.name,
            status=status,
            source_resolved=source_s,
            target_resolved=target_s,
            source_exists=source_exists,
            target_exists=target_exists,
            source_is_junction=source_is_junction,
            source_size_bytes=total_size,
            file_count=file_count,
            target_drive_free_bytes=free_bytes,
            env_name=rule.env_name,
            current_env_value=current_env,
            env_points_to_target=env_points,
            messages=messages,
            warnings=warnings,
            errors=errors,
            can_migrate=can_migrate,
        )

    def check_rule_as_plan(self, rule: CacheMigrationRule, target_root: str) -> MigrationPlan:
        r = self.check_rule(rule, target_root)
        return MigrationPlan(
            rule_id=r.rule_id,
            rule_name=r.rule_name,
            source_path=rule.source_path_template,
            source_resolved=r.source_resolved,
            target_path=r.target_resolved,
            target_resolved=r.target_resolved,
            source_exists=r.source_exists,
            target_exists=r.target_exists,
            source_size_bytes=r.source_size_bytes,
            file_count=r.file_count,
            is_source_junction=r.source_is_junction,
            can_migrate=r.can_migrate,
            warnings=r.warnings + r.messages,
            errors=r.errors,
        )

    def migrate_rule(self, rule: CacheMigrationRule, target_root: str) -> MigrationResult:
        started = _now_str()
        check = self.check_rule(rule, target_root)
        source = Path(check.source_resolved)
        target = Path(check.target_resolved)

        def finish(status: str, message: str, errs: list[str], files: int = 0, nbytes: int = 0) -> MigrationResult:
            return MigrationResult(
                rule_id=rule.rule_id,
                rule_name=rule.name,
                source_path=check.source_resolved,
                target_path=check.target_resolved,
                status=status,
                message=message,
                moved_files=files,
                moved_bytes=nbytes,
                started_at=started,
                finished_at=_now_str(),
                errors=errs,
            )

        if rule.strategy == "detect_only":
            return finish("failed", "策略为「仅检测」，不允许迁移。", ["detect_only"])

        if self.records.find_active(rule.rule_id):
            return finish("failed", "该规则已有未恢复的迁移记录，请先执行恢复或删除备份后再试。", ["已有活动迁移记录"])

        procs = _processes_running(rule)
        if procs:
            return finish("failed", f"请先关闭相关进程：{', '.join(procs)}", [f"进程占用: {', '.join(procs)}"])

        if not check.source_exists:
            return finish("failed", "源路径不存在，无法迁移。", check.errors or ["源不存在"])

        if is_junction(source):
            return finish("failed", "源路径已是 Junction，无法再次迁移。", ["源为 Junction"])

        if not check.can_migrate:
            return finish("failed", "检查未通过，无法迁移。", check.errors + check.warnings)

        if _target_has_files(target):
            return finish("failed", "目标路径已存在且非空，拒绝覆盖。", ["目标非空"])

        is_valid, _, safety_errors = validate_migration_paths(str(source), str(target))
        if not is_valid:
            return finish("failed", "路径安全检查未通过。", safety_errors)

        if check.source_size_bytes > check.target_drive_free_bytes:
            return finish("failed", "目标磁盘空间不足。", ["空间不足"])

        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists() and not any(target.iterdir()):
                target.rmdir()
            shutil.copytree(str(source), str(target), dirs_exist_ok=False)
        except Exception as exc:
            logger.exception("复制缓存目录失败")
            return finish("failed", f"复制到目标失败：{exc}", [str(exc)])

        if not target.exists() or not any(target.iterdir()):
            try:
                shutil.rmtree(str(target), ignore_errors=True)
            except Exception:
                pass
            return finish("failed", "复制后目标目录为空或不存在。", ["目标校验失败"])

        file_count, total_size = _measure_directory(target)
        old_env: str | None = None
        old_npm: str | None = None
        backup_path: str | None = None

        try:
            if rule.strategy == "env":
                if not rule.env_name:
                    shutil.rmtree(str(target), ignore_errors=True)
                    return finish("failed", "规则缺少 env_name。", ["配置错误"])
                old_env = _get_user_env(rule.env_name)
                _set_user_env(rule.env_name, str(target))
                messages = f"已设置环境变量 {rule.env_name}，并复制缓存到 {target}。"

            elif rule.strategy == "command":
                old_npm = _npm_config_get_cache() if rule.rule_id == "npm_cache" else None
                if not rule.config_command:
                    shutil.rmtree(str(target), ignore_errors=True)
                    return finish("failed", "规则缺少 config_command。", ["配置错误"])
                cmd = rule.config_command.replace("{target_path}", str(target))
                code, out, err = _run_shell_command(cmd)
                if code != 0:
                    shutil.rmtree(str(target), ignore_errors=True)
                    return finish("failed", f"配置命令失败：{err or out}", [err or out or "command failed"])
                messages = f"已执行配置命令并复制缓存。输出：{out or '（无）'}"

            elif rule.strategy == "junction":
                stamp = _now_compact()
                backup = source.parent / f"{source.name}.cleanpilot_backup.{stamp}"
                shutil.move(str(source), str(backup))
                backup_path = str(backup)
                try:
                    create_junction(source, target)
                except Exception as exc:
                    shutil.move(str(backup), str(source))
                    shutil.rmtree(str(target), ignore_errors=True)
                    logger.exception("创建 Junction 失败，已回滚")
                    return finish("failed", f"创建 Junction 失败：{exc}", [str(exc)])
                messages = f"已将原目录备份到 {backup}，并创建目录联接到目标。"

            else:
                shutil.rmtree(str(target), ignore_errors=True)
                return finish("failed", f"未知策略：{rule.strategy}", ["未知策略"])

            record = CacheMigrationRecord(
                rule_id=rule.rule_id,
                rule_name=rule.name,
                source_path=str(source),
                target_path=str(target),
                strategy=rule.strategy,
                env_name=rule.env_name,
                old_env_value=old_env,
                old_npm_cache=old_npm,
                backup_path=backup_path,
                migrated_at=_now_str(),
                status="active",
            )
            self.records.append_record(record)
            return finish(
                "success",
                messages + f" 共 {file_count} 个文件，约 {format_bytes(total_size)}。",
                [],
                file_count,
                total_size,
            )
        except Exception as exc:
            logger.exception("迁移过程异常")
            try:
                shutil.rmtree(str(target), ignore_errors=True)
            except Exception:
                pass
            return finish("failed", f"迁移失败：{exc}", [str(exc)])

    def restore_rule(self, rule: CacheMigrationRule, target_root: str) -> MigrationResult:
        started = _now_str()
        record = self.records.find_active(rule.rule_id)
        source, target = _target_paths(rule, target_root)

        def finish(status: str, message: str, errs: list[str]) -> MigrationResult:
            return MigrationResult(
                rule_id=rule.rule_id,
                rule_name=rule.name,
                source_path=str(source),
                target_path=str(target),
                status=status,
                message=message,
                started_at=started,
                finished_at=_now_str(),
                errors=errs,
            )

        if record is None and not is_junction(source):
            return finish("failed", "没有可恢复的迁移记录，且源路径不是 Junction。", ["无记录"])

        try:
            if rule.strategy == "junction" or record and record.strategy == "junction":
                if not is_junction(source):
                    return finish("failed", "源路径不是 Junction，无法按 Junction 策略恢复。", ["不是 Junction"])
                remove_junction(source)
                backup = Path(record.backup_path) if record and record.backup_path else None
                if backup and backup.exists():
                    shutil.move(str(backup), str(source))
                else:
                    return finish(
                        "failed",
                        "备份目录不存在，请从目标路径手动将数据移回源路径，或重新检查磁盘。",
                        ["备份缺失"],
                    )

            elif rule.strategy == "env" or (record and record.strategy == "env"):
                name = rule.env_name or (record.env_name if record else None)
                if not name:
                    return finish("failed", "无法确定环境变量名称。", ["无 env_name"])
                old_val = record.old_env_value if record else None
                if old_val is None or old_val == "":
                    _delete_user_env(name)
                else:
                    _set_user_env(name, old_val)

            elif rule.strategy == "command" or (record and record.strategy == "command"):
                if rule.rule_id == "npm_cache":
                    oldc = record.old_npm_cache if record else None
                    if oldc:
                        cmd = f'npm config set cache "{oldc}" --global'
                        code, out, err = _run_shell_command(cmd)
                        if code != 0:
                            return finish(
                                "failed",
                                f"无法自动恢复 npm 缓存配置，请手动执行：{cmd}。错误：{err or out}",
                                [err or out or "npm restore failed"],
                            )
                    else:
                        code, out, err = _run_shell_command("npm config delete cache --global")
                        if code != 0:
                            return finish(
                                "failed",
                                f"已尝试删除全局 cache 配置，可能仍需手动检查。输出：{err or out}",
                                [err or out or "npm delete failed"],
                            )
                else:
                    return finish(
                        "failed",
                        "该命令类规则无法自动推断恢复命令，请根据文档手动恢复。",
                        ["无自动恢复逻辑"],
                    )

            if record:
                self.records.mark_restored(record.rule_id)
            return finish("success", "恢复完成。", [])
        except JunctionError as exc:
            logger.exception("Junction 恢复失败")
            return finish("failed", str(exc), [str(exc)])
        except Exception as exc:
            logger.exception("恢复失败")
            return finish("failed", f"恢复失败：{exc}", [str(exc)])

    @staticmethod
    def open_source_path(path: str) -> tuple[bool, str]:
        p = Path(path)
        if not p.exists():
            return False, "路径不存在。"
        try:
            os.startfile(str(p))  # type: ignore[attr-defined]
            return True, ""
        except Exception as exc:
            return False, str(exc)

    @staticmethod
    def open_target_path(path: str) -> tuple[bool, str]:
        p = Path(path)
        p.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(p))  # type: ignore[attr-defined]
            return True, ""
        except Exception as exc:
            return False, str(exc)

    def delete_migration_backup(self, rule: CacheMigrationRule) -> tuple[bool, str]:
        record = self.records.find_active(rule.rule_id)
        if not record or not record.backup_path:
            return False, "当前规则没有可删除的备份路径（非 Junction 迁移或无备份）。"
        backup = Path(record.backup_path)
        if not backup.exists():
            return False, "备份路径已不存在。"
        try:
            shutil.rmtree(str(backup))
        except Exception as exc:
            logger.exception("删除备份失败")
            return False, str(exc)
        record.backup_path = None
        all_recs = self.records.load_all()
        for r in all_recs:
            if r.rule_id == rule.rule_id and r.status == "active":
                r.backup_path = None
        self.records.save_all(all_recs)
        return True, "备份已删除。"

    def list_records_text(self, limit: int = 50) -> str:
        lines: list[str] = []
        for rec in reversed(self.records.load_all()[-limit:]):
            lines.append(
                f"[{rec.migrated_at}] {rec.rule_name} ({rec.rule_id}) "
                f"策略={STRATEGY_LABELS.get(rec.strategy, rec.strategy)} 状态={rec.status}\n"
                f"  源: {rec.source_path}\n  目标: {rec.target_path}\n"
                f"  备份: {rec.backup_path or '无'}\n"
            )
        return "\n".join(lines) if lines else "暂无迁移记录。"

    def list_records_for_rule(self, rule_id: str, limit: int = 40) -> str:
        lines: list[str] = []
        count = 0
        for rec in reversed(self.records.load_all()):
            if rec.rule_id != rule_id:
                continue
            lines.append(
                f"[{rec.migrated_at}] {rec.rule_name} 状态={rec.status}\n"
                f"  策略: {STRATEGY_LABELS.get(rec.strategy, rec.strategy)}\n"
                f"  源: {rec.source_path}\n  目标: {rec.target_path}\n"
                f"  备份: {rec.backup_path or '无'}\n"
            )
            count += 1
            if count >= limit:
                break
        return "\n".join(lines) if lines else "该规则暂无迁移记录。"
