from __future__ import annotations

import fnmatch
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Iterable

from loguru import logger

from cleanpilot.core.models import CleanRule, ScanFileItem, ScanRuleResult, ScanSummary
from cleanpilot.core.junction_utils import is_junction
from cleanpilot.core.safety import normalize_path, validate_clean_path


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
            try:
                for file_path in self._iter_files(root, rule.recursive):
                    if self._is_cancelled():
                        result.status = "cancelled"
                        return result
                    item = self._scan_file(file_path, rule)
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
        return result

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

    def _message(self, message: str) -> None:
        logger.info(message)
        if self.message_callback:
            self.message_callback(message)

    def _progress(self, value: int) -> None:
        if self.progress_callback:
            self.progress_callback(max(0, min(100, value)))

    def _is_cancelled(self) -> bool:
        return bool(self.cancel_callback and self.cancel_callback())
