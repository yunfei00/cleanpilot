from __future__ import annotations

from datetime import datetime
import os
from pathlib import Path
from typing import Callable

from loguru import logger
from send2trash import send2trash

from cleanpilot.core.models import CleanFileResult, CleanSummary, ScanSummary


MessageCallback = Callable[[str], None]


class DiskCleaner:
    def __init__(self, message_callback: MessageCallback | None = None) -> None:
        self.message_callback = message_callback

    def clean_scan_summary(self, summary: ScanSummary) -> CleanSummary:
        clean_summary = CleanSummary(
            total_files=summary.total_files,
            total_bytes=summary.total_bytes,
            started_at=datetime.now(),
            status="running",
        )
        self._message(f"开始清理 {summary.total_files} 个文件")

        for rule_result in summary.rule_results:
            for item in rule_result.files:
                result = self._clean_file(item.rule_id, item.rule_name, item.risk_level, item.path, item.size)
                clean_summary.file_results.append(result)
                if result.status == "deleted":
                    clean_summary.deleted_files += 1
                    clean_summary.deleted_bytes += result.size
                elif result.status == "failed":
                    clean_summary.failed_files += 1
            if rule_result.delete_empty_dirs:
                self._clean_empty_dirs(rule_result.root_paths)

        clean_summary.finished_at = datetime.now()
        if clean_summary.total_files == 0:
            clean_summary.status = "empty"
        elif clean_summary.failed_files == 0:
            clean_summary.status = "completed"
        elif clean_summary.deleted_files == 0:
            clean_summary.status = "failed"
        else:
            clean_summary.status = "partial_failed"

        self._message(
            f"清理完成：成功 {clean_summary.deleted_files}，失败 {clean_summary.failed_files}"
        )
        return clean_summary

    def _clean_file(
        self,
        rule_id: str,
        rule_name: str,
        risk_level: str,
        path: str,
        size: int,
    ) -> CleanFileResult:
        file_path = Path(path)
        if not file_path.exists():
            message = "文件不存在，已按失败记录"
            logger.warning("{}: {}", message, path)
            return CleanFileResult(
                rule_id=rule_id,
                rule_name=rule_name,
                risk_level=risk_level,  # type: ignore[arg-type]
                path=path,
                size=size,
                status="failed",
                error_message=message,
            )

        try:
            send2trash(str(file_path))
            self._message(f"已移至回收站：{file_path}")
            return CleanFileResult(
                rule_id=rule_id,
                rule_name=rule_name,
                risk_level=risk_level,  # type: ignore[arg-type]
                path=path,
                size=size,
                status="deleted",
            )
        except Exception as exc:  # send2trash can raise platform-specific exceptions
            logger.warning("删除失败 {}: {}", path, exc)
            return CleanFileResult(
                rule_id=rule_id,
                rule_name=rule_name,
                risk_level=risk_level,  # type: ignore[arg-type]
                path=path,
                size=size,
                status="failed",
                error_message=str(exc),
            )

    def _clean_empty_dirs(self, root_paths: list[str]) -> None:
        for raw_root in root_paths:
            root = Path(raw_root)
            if not root.exists() or not root.is_dir():
                continue
            try:
                for current, dirnames, _filenames in os.walk(root, topdown=False):
                    current_path = Path(current)
                    if current_path == root:
                        continue
                    if not current_path.exists() or not current_path.is_dir():
                        continue
                    try:
                        if any(current_path.iterdir()):
                            continue
                        send2trash(str(current_path))
                        self._message(f"已移至回收站空目录：{current_path}")
                    except Exception as exc:
                        logger.warning("删除空目录失败 {}: {}", current_path, exc)
                        self._message(f"删除空目录失败：{current_path}，{exc}")
                    dirnames[:] = list(dirnames)
            except PermissionError as exc:
                logger.warning("遍历空目录失败 {}: {}", root, exc)
                self._message(f"遍历空目录失败：{root}，权限不足")
            except OSError as exc:
                logger.warning("遍历空目录失败 {}: {}", root, exc)
                self._message(f"遍历空目录失败：{root}，{exc}")

    def _message(self, message: str) -> None:
        logger.info(message)
        if self.message_callback:
            self.message_callback(message)
