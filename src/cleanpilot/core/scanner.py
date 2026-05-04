from __future__ import annotations

import fnmatch
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Iterable

from loguru import logger

from cleanpilot.core.models import CleanRule, ScanFileItem, ScanRuleResult, ScanSummary, ScanTargetItem
from cleanpilot.core.junction_utils import is_junction
from cleanpilot.core.safety import is_preserved_content_root, normalize_path, validate_clean_path


MessageCallback = Callable[[str], None]
ProgressCallback = Callable[[int], None]
CancelCallback = Callable[[], bool]


class DiskScanner:
    def __init__(
        self,
        message_callback: MessageCallback | None = None,
        progress_callback: ProgressCallback | None = None,
        cancel_callback: CancelCallback | None = None,
    ) -> None:
        self.message_callback = message_callback
        self.progress_callback = progress_callback
        self.cancel_callback = cancel_callback

    def scan_rules(self, rules: list[CleanRule]) -> ScanSummary:
        summary = ScanSummary()
        enabled_rules = [rule for rule in rules if rule.enabled]
        self._message(f"开始扫描，启用规则 {len(enabled_rules)} 条")
        self._progress(0)

        if not enabled_rules:
            self._progress(100)
            return summary

        for index, rule in enumerate(enabled_rules, start=1):
            if self._is_cancelled():
                summary.status = "cancelled"
                self._message("扫描已取消")
                break
            result = self._scan_rule(rule)
            summary.rule_results.append(result)
            summary.total_files += result.file_count
            summary.total_bytes += result.total_bytes
            self._progress(int(index / len(enabled_rules) * 100))

        if summary.status == "cancelled":
            self._message(f"扫描已取消，已发现 {summary.total_files} 个文件")
        else:
            summary.status = "completed"
            self._progress(100)
            self._message(f"扫描完成：{summary.total_files} 个文件")
        return summary

    def _scan_rule(self, rule: CleanRule) -> ScanRuleResult:
        result = ScanRuleResult(
            rule_id=rule.id,
            rule_name=rule.name,
            risk_level=rule.risk_level,
            delete_target=rule.delete_target,
            delete_mode=rule.delete_mode,
            status="empty",
            delete_empty_dirs=rule.delete_empty_dirs,
        )
        self._message(f"扫描规则：{rule.name}")

        for raw_path in rule.paths:
            if self._is_cancelled():
                result.status = "cancelled"
                break
            ok, reason = validate_clean_path(raw_path)
            if not ok:
                logger.warning("跳过路径 {}: {}", raw_path, reason)
                self._message(f"跳过 {raw_path}：{reason}")
                if "危险" in reason:
                    result.status = "skipped_unsafe"
                continue

            root = normalize_path(raw_path)
            result.root_paths.append(str(root))
            scan_rule = rule
            preserve_root = rule.delete_target == "directory" and is_preserved_content_root(root)
            if preserve_root:
                scan_rule = rule.model_copy(update={"delete_target": "contents"})
                result.delete_target = "contents"
                self._message(f"检测到临时目录根，将保留目录本身，仅清理内容：{root}")
            try:
                if scan_rule.delete_target == "directory":
                    self._scan_directory_target(root, scan_rule, result)
                    continue
                if (preserve_root or self._uses_directory_contents_mode(scan_rule)) and root.is_dir():
                    self._scan_directory_contents(root, scan_rule, result)
                    continue
                for file_path in self._iter_files(root, scan_rule.recursive):
                    if self._is_cancelled():
                        result.status = "cancelled"
                        return result
                    item = self._scan_file(file_path, scan_rule)
                    if item is None:
                        continue
                    result.files.append(item)
                    result.file_count += 1
                    result.total_bytes += item.size
            except PermissionError as exc:
                logger.warning("权限不足，无法扫描 {}: {}", root, exc)
                self._message(f"权限不足，无法扫描 {root}")
                result.status = "partial_error"
            except OSError as exc:
                logger.warning("扫描失败 {}: {}", root, exc)
                self._message(f"扫描失败 {root}: {exc}")
                result.status = "partial_error"

        if result.file_count > 0 and result.status not in {"partial_error", "skipped_unsafe", "cancelled"}:
            result.status = "ok"
        elif result.targets and result.status not in {"partial_error", "skipped_unsafe", "cancelled"}:
            result.status = "ok"
        return result

    def _scan_directory_target(self, root: Path, rule: CleanRule, result: ScanRuleResult) -> None:
        if not root.exists():
            result.status = "partial_error"
            self._message(f"路径不存在，跳过目录规则：{root}")
            return
        if not root.is_dir():
            result.status = "partial_error"
            self._message(f"路径不是目录，跳过目录规则：{root}")
            return

        is_link = self._is_link_directory(root)
        file_count, total_size = (0, 0) if is_link else self._measure_directory(root)
        result.targets.append(
            ScanTargetItem(
                rule_id=rule.id,
                rule_name=rule.name,
                risk_level=rule.risk_level,
                path=str(root),
                size=total_size,
                file_count=file_count,
                delete_target=rule.delete_target,
                delete_mode=rule.delete_mode,
                is_link=is_link,
            )
        )
        result.file_count += file_count
        result.total_bytes += total_size
        if is_link:
            self._message(f"检测到链接目录，将仅删除链接本身：{root}")

    def _scan_directory_contents(self, root: Path, rule: CleanRule, result: ScanRuleResult) -> None:
        if self._is_link_directory(root):
            result.targets.append(
                ScanTargetItem(
                    rule_id=rule.id,
                    rule_name=rule.name,
                    risk_level=rule.risk_level,
                    path=str(root),
                    delete_target=rule.delete_target,
                    delete_mode=rule.delete_mode,
                    is_link=True,
                    status="blocked",
                )
            )
            result.status = "partial_error"
            self._message(f"检测到链接目录，拒绝按内容模式递归清理目标目录：{root}")
            return

        for child in root.iterdir():
            if self._is_cancelled():
                result.status = "cancelled"
                return
            if rule.exclude_patterns and self._matches(child, rule.exclude_patterns):
                continue
            try:
                is_link = self._is_link_directory(child)
                if child.is_dir():
                    file_count, total_size = (0, 0) if is_link else self._measure_directory(child)
                elif child.is_file():
                    file_count, total_size = 1, child.stat().st_size
                else:
                    continue
            except OSError as exc:
                logger.warning("读取目录内容失败，跳过 {}: {}", child, exc)
                result.status = "partial_error"
                continue
            result.targets.append(
                ScanTargetItem(
                    rule_id=rule.id,
                    rule_name=rule.name,
                    risk_level=rule.risk_level,
                    path=str(child),
                    size=total_size,
                    file_count=file_count,
                    delete_target=rule.delete_target,
                    delete_mode=rule.delete_mode,
                    is_link=is_link,
                )
            )
            result.file_count += file_count
            result.total_bytes += total_size

    def _iter_files(self, root: Path, recursive: bool) -> Iterable[Path]:
        if root.is_file():
            yield root
            return

        if not root.is_dir():
            return

        if is_junction(root):
            logger.info("检测到 Junction，已跳过，避免误删迁移目标: {}", root)
            self._message(f"检测到 Junction，已跳过，避免误删迁移目标：{root}")
            return

        if recursive:
            for current, dirnames, filenames in os.walk(root, onerror=self._walk_error):
                current_path = Path(current)
                safe_dirnames = []
                for dirname in dirnames:
                    child_dir = current_path / dirname
                    if is_junction(child_dir):
                        logger.info("检测到 Junction，已跳过，避免误删迁移目标: {}", child_dir)
                        self._message(f"检测到 Junction，已跳过，避免误删迁移目标：{child_dir}")
                        continue
                    safe_dirnames.append(dirname)
                dirnames[:] = safe_dirnames
                readable_names = list(filenames)
                for filename in readable_names:
                    yield current_path / filename
        else:
            for child in root.iterdir():
                if child.is_file():
                    yield child

    def _scan_file(self, file_path: Path, rule: CleanRule) -> ScanFileItem | None:
        try:
            if rule.patterns and not self._matches(file_path, rule.patterns):
                return None
            if rule.exclude_patterns and self._matches(file_path, rule.exclude_patterns):
                return None
            stat = file_path.stat()
            if rule.older_than_days > 0:
                threshold = datetime.now() - timedelta(days=rule.older_than_days)
                if datetime.fromtimestamp(stat.st_mtime) >= threshold:
                    return None
            return ScanFileItem(
                rule_id=rule.id,
                rule_name=rule.name,
                risk_level=rule.risk_level,
                path=str(file_path),
                size=stat.st_size,
                modified_at=datetime.fromtimestamp(stat.st_mtime),
                status="pending",
            )
        except PermissionError as exc:
            logger.warning("权限不足，跳过文件 {}: {}", file_path, exc)
            return None
        except OSError as exc:
            logger.warning("读取文件失败，跳过 {}: {}", file_path, exc)
            return None

    @staticmethod
    def _matches(file_path: Path, patterns: list[str]) -> bool:
        if not patterns:
            return False
        name = file_path.name
        full_path = str(file_path)
        return any(
            fnmatch.fnmatch(name, pattern)
            or fnmatch.fnmatch(full_path, pattern)
            or any(fnmatch.fnmatch(part, pattern) for part in file_path.parts)
            for pattern in patterns
        )

    def _walk_error(self, error: OSError) -> None:
        logger.warning("遍历目录失败: {}", error)
        self._message(f"遍历目录失败：{error}")

    @staticmethod
    def _uses_directory_contents_mode(rule: CleanRule) -> bool:
        return rule.source == "user" and rule.delete_target == "contents" and (not rule.patterns or rule.patterns == ["*"])

    @staticmethod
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

    @staticmethod
    def _is_link_directory(path: Path) -> bool:
        try:
            return path.is_symlink() or is_junction(path)
        except OSError:
            return False

    def _message(self, message: str) -> None:
        logger.info(message)
        if self.message_callback:
            self.message_callback(message)

    def _progress(self, value: int) -> None:
        if self.progress_callback:
            self.progress_callback(max(0, min(100, value)))

    def _is_cancelled(self) -> bool:
        return bool(self.cancel_callback and self.cancel_callback())
