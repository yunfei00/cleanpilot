from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot

from cleanpilot.core.migration_models import CacheMigrationCheckResult, CacheMigrationRule, MigrationResult
from cleanpilot.services.cache_migration_service import CacheMigrationService


class MigrationWorker(QObject):
    message_changed = Signal(str)
    progress_changed = Signal(int)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        task_type: str,
        target_root: str,
        rules: list[CacheMigrationRule] | None = None,
        rule: CacheMigrationRule | None = None,
    ) -> None:
        super().__init__()
        self.task_type = task_type
        self.target_root = target_root
        self.rules = rules or []
        self.rule = rule
        self._cancel_requested = False
        self._service = CacheMigrationService()

    @Slot()
    def run(self) -> None:
        try:
            self.progress_changed.emit(0)
            if self.task_type == "check_one":
                if self.rule is None:
                    raise ValueError("缺少迁移规则")
                self.message_changed.emit(f"检查迁移规则：{self.rule.name}")
                self.finished.emit(self._service.check_rule(self.rule, self.target_root))
            elif self.task_type == "check_all":
                results: list[CacheMigrationCheckResult] = []
                total = max(len(self.rules), 1)
                for index, rule in enumerate(self.rules, start=1):
                    self.message_changed.emit(f"检查迁移规则：{rule.name}")
                    results.append(self._service.check_rule(rule, self.target_root))
                    self.progress_changed.emit(int(index / total * 100))
                self.finished.emit(results)
            elif self.task_type == "migrate_one":
                if self.rule is None:
                    raise ValueError("缺少迁移规则")
                self.message_changed.emit(f"开始迁移：{self.rule.name}")
                if self._cancel_requested:
                    raise RuntimeError("迁移已取消")
                self.finished.emit(self._service.migrate_rule(self.rule, self.target_root))
            elif self.task_type == "restore_one":
                if self.rule is None:
                    raise ValueError("缺少迁移规则")
                self.message_changed.emit(f"开始恢复：{self.rule.name}")
                self.finished.emit(self._service.restore_rule(self.rule, self.target_root))
            else:
                raise ValueError(f"未知迁移任务类型: {self.task_type}")
            self.progress_changed.emit(100)
        except Exception as exc:
            self.failed.emit(str(exc))

    @Slot()
    def cancel(self) -> None:
        self._cancel_requested = True
        self.message_changed.emit("正在取消迁移任务...")


class NpmCacheWorker(QObject):
    message_changed = Signal(str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, task_type: str, target_path: str = "") -> None:
        super().__init__()
        self.task_type = task_type
        self.target_path = target_path
        self._service = CacheMigrationService()

    @Slot()
    def run(self) -> None:
        try:
            if self.task_type == "npm_detect":
                self.finished.emit(self._detect())
            elif self.task_type == "npm_apply":
                self.finished.emit(self._apply())
            elif self.task_type == "npm_verify":
                self.finished.emit(self._verify())
            elif self.task_type == "npm_clean_old":
                self.finished.emit(self._clean_old())
            else:
                raise ValueError(f"未知 npm 缓存任务类型: {self.task_type}")
        except Exception as exc:
            self.failed.emit(str(exc))

    def _detect(self) -> dict[str, object]:
        npm_available = self._service.is_command_available("npm")
        current = self._service.get_npm_cache_path() if npm_available else None
        old_paths = self._old_path_payload()
        if npm_available:
            self.message_changed.emit(f"当前 npm cache：{current or '未设置'}")
        else:
            self.message_changed.emit("未检测到 npm，可使用 .npmrc 备用配置方式。")
        return {
            "task": "npm_detect",
            "npm_available": npm_available,
            "current_path": current,
            "old_paths": old_paths,
            "npmrc_path": str(self._service.get_user_npmrc_path()),
        }

    def _apply(self) -> dict[str, object]:
        target = str(Path(self.target_path).expanduser().resolve(strict=False))
        if self._service.is_command_available("npm"):
            self.message_changed.emit(f"正在配置 npm cache：{target}")
            ok, msg = self._service.set_npm_cache_path(target)
            if not ok:
                return self._result("npm_apply", False, msg, target)
            verified, verify_msg = self._service.verify_npm_cache_path(target)
            return self._result("npm_apply", verified, verify_msg if verified else f"{msg}\n{verify_msg}", target)

        self.message_changed.emit("未检测到 npm，改用 .npmrc 备用配置。")
        ok, msg = self._service.set_npm_cache_by_npmrc(target)
        return self._result("npm_apply", ok, msg, target, npmrc_fallback=True)

    def _verify(self) -> dict[str, object]:
        if not self._service.is_command_available("npm"):
            return self._result("npm_verify", False, "未检测到 npm，无法通过 npm config get cache 验证。")
        ok, msg = self._service.verify_npm_cache_path(self.target_path)
        current = self._service.get_npm_cache_path()
        payload = self._result("npm_verify", ok, msg, self.target_path)
        payload["current_path"] = current
        return payload

    def _clean_old(self) -> dict[str, object]:
        npm_available = self._service.is_command_available("npm")
        current = self._service.get_npm_cache_path() if npm_available else None
        target = str(Path(self.target_path).expanduser().resolve(strict=False)) if self.target_path else ""
        cleaned: list[str] = []
        skipped: list[str] = []
        failed: list[str] = []

        for path in self._service.get_default_old_npm_cache_paths():
            if not path.exists():
                skipped.append(f"{path}：不存在")
                continue
            if current and self._paths_equal(str(path), current):
                skipped.append(f"{path}：当前 npm cache 路径，已跳过")
                continue
            if target and self._paths_equal(str(path), target):
                skipped.append(f"{path}：目标 npm cache 路径，已跳过")
                continue
            self.message_changed.emit(f"正在清理旧 npm-cache：{path}")
            ok, msg = self._service.delete_directory(path)
            if ok:
                cleaned.append(msg)
            else:
                failed.append(f"{path}：{msg}")

        ok = not failed
        if cleaned:
            message = "\n".join(cleaned + skipped + failed)
        elif failed:
            message = "\n".join(skipped + failed)
        else:
            message = "旧缓存目录不存在，无需清理。" if not skipped else "\n".join(skipped)
        return {
            "task": "npm_clean_old",
            "ok": ok,
            "message": message,
            "cleaned": cleaned,
            "skipped": skipped,
            "failed": failed,
            "old_paths": self._old_path_payload(),
        }

    def _old_path_payload(self) -> list[dict[str, object]]:
        return [
            {
                "path": str(path),
                "exists": path.exists(),
            }
            for path in self._service.get_default_old_npm_cache_paths()
        ]

    @staticmethod
    def _result(
        task: str,
        ok: bool,
        message: str,
        target_path: str = "",
        npmrc_fallback: bool = False,
    ) -> dict[str, object]:
        return {
            "task": task,
            "ok": ok,
            "message": message,
            "target_path": target_path,
            "npmrc_fallback": npmrc_fallback,
        }

    @staticmethod
    def _paths_equal(left: str, right: str) -> bool:
        return (
            str(Path(left).expanduser().resolve(strict=False)).replace("/", "\\").rstrip("\\").casefold()
            == str(Path(right).expanduser().resolve(strict=False)).replace("/", "\\").rstrip("\\").casefold()
        )
