from __future__ import annotations

from datetime import datetime
import os
from pathlib import Path
import shutil
from typing import Callable

from loguru import logger
from send2trash import send2trash

from cleanpilot.core.junction_utils import JunctionError, is_junction, remove_junction
from cleanpilot.core.models import (
    CleanFileResult,
    CleanSummary,
    ScanRuleResult,
    ScanSummary,
    ScanTargetItem,
    delete_mode_label,
)
from cleanpilot.core.safety import validate_delete_directory_path
from cleanpilot.core.size_utils import format_bytes


MessageCallback = Callable[[str], None]
CleanProgressCallback = Callable[[int, int, int, str], None]


class DiskCleaner:
    def __init__(
        self,
        message_callback: MessageCallback | None = None,
        progress_callback: CleanProgressCallback | None = None,
    ) -> None:
        self.message_callback = message_callback
        self.progress_callback = progress_callback

    def clean_scan_summary(self, summary: ScanSummary) -> CleanSummary:
        clean_summary = CleanSummary(
            total_files=summary.total_files,
            total_bytes=summary.total_bytes,
            started_at=datetime.now(),
            status="running",
        )
        self._message(f"开始清理 {summary.total_files} 个文件")
        processed_files = 0
        total_files = max(summary.total_files, 0)
        self._emit_progress(processed_files, total_files, "")

        def apply_result(result: CleanFileResult) -> None:
            nonlocal processed_files
            self._apply_result(clean_summary, result)
            processed_files += max(result.file_count, 1)
            self._emit_progress(processed_files, total_files, result.path)

        for rule_result in summary.rule_results:
            if rule_result.targets:
                for result in self._clean_targets(rule_result):
                    apply_result(result)
                continue

            if rule_result.delete_target == "directory":
                for result in self._clean_directory_roots(rule_result):
                    apply_result(result)
                continue

            for item in rule_result.files:
                result = self._clean_file(
                    item.rule_id,
                    item.rule_name,
                    item.risk_level,
                    item.path,
                    item.size,
                    rule_result.delete_mode,
                )
                apply_result(result)
            if rule_result.delete_empty_dirs and rule_result.delete_target == "contents":
                self._clean_empty_dirs(rule_result.root_paths)

        clean_summary.finished_at = datetime.now()
        if clean_summary.deleted_files > 0 and clean_summary.failed_files == 0:
            clean_summary.status = "completed"
        elif clean_summary.total_files == 0:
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

    def _apply_result(self, clean_summary: CleanSummary, result: CleanFileResult) -> None:
        clean_summary.file_results.append(result)
        affected = max(result.file_count, 1)
        if result.status == "deleted":
            clean_summary.deleted_files += affected
            clean_summary.deleted_bytes += result.size
        elif result.status == "failed":
            clean_summary.failed_files += affected

    def _emit_progress(self, processed: int, total: int, path: str) -> None:
        if self.progress_callback is None:
            return
        percent = 100 if total <= 0 else int(min(processed, total) / total * 100)
        self.progress_callback(percent, min(processed, total), total, path)

    def _clean_targets(self, rule_result: ScanRuleResult) -> list[CleanFileResult]:
        if rule_result.delete_target == "directory":
            return [self._clean_directory_target(target) for target in rule_result.targets]
        return self._clean_content_targets(rule_result)

    def _clean_directory_roots(self, rule_result: ScanRuleResult) -> list[CleanFileResult]:
        results: list[CleanFileResult] = []
        for raw_root in rule_result.root_paths:
            results.append(
                self._clean_directory_target(
                    ScanTargetItem(
                        rule_id=rule_result.rule_id,
                        rule_name=rule_result.rule_name,
                        risk_level=rule_result.risk_level,
                        path=raw_root,
                        size=rule_result.total_bytes,
                        file_count=rule_result.file_count,
                        delete_target=rule_result.delete_target,
                        delete_mode=rule_result.delete_mode,
                    )
                )
            )
        return results

    def _clean_directory_target(self, target: ScanTargetItem) -> CleanFileResult:
        path = Path(target.path)
        is_link = self._is_link_directory(path)
        if is_link:
            if not path.exists():
                return self._target_result(target, "failed", "路径不存在")
            if not path.is_dir():
                return self._target_result(target, "failed", "路径不是目录")
        else:
            ok, reason = validate_delete_directory_path(str(path))
            if not ok:
                self._message(f"拒绝删除目录：{path}，{reason}")
                return self._target_result(target, "failed", reason)

        if is_link:
            self._message(f"检测到链接目录：{path}，将只删除链接本身，不递归删除目标目录。")

        self._message(
            "开始删除整个目录："
            f"{path}，大小 {format_bytes(target.size)}，文件 {target.file_count} 个，"
            f"方式：{delete_mode_label(target.delete_mode)}"
        )
        try:
            self._delete_path(path, target.delete_mode, is_link=is_link)
        except Exception as exc:
            message = f"{type(exc).__name__}: {exc}"
            logger.warning("目录删除失败 {}: {}", path, message)
            self._message(f"删除失败：{path}，{message}")
            return self._target_result(target, "failed", message)

        self._message(f"删除完成：{path}")
        return self._target_result(target, "deleted", None)

    def _clean_content_targets(self, rule_result: ScanRuleResult) -> list[CleanFileResult]:
        results: list[CleanFileResult] = []
        blocked_roots = self._blocked_content_roots(rule_result)
        if blocked_roots:
            return blocked_roots

        self._message(
            f"开始删除目录内容：{'; '.join(rule_result.root_paths)}，"
            f"大小 {format_bytes(rule_result.total_bytes)}，文件 {rule_result.file_count} 个，"
            f"方式：{delete_mode_label(rule_result.delete_mode)}"
        )
        for target in rule_result.targets:
            path = Path(target.path)
            try:
                is_link = target.is_link or self._is_link_directory(path)
                if is_link:
                    self._message(f"检测到链接目录：{path}，将只删除链接本身，不递归删除目标目录。")
                if path.is_dir() and not is_link:
                    ok, reason = validate_delete_directory_path(str(path))
                    if not ok:
                        self._message(f"拒绝删除目录内容项：{path}，{reason}")
                        results.append(self._target_result(target, "failed", reason))
                        continue
                self._delete_path(path, target.delete_mode, is_link=is_link)
                results.append(self._target_result(target, "deleted", None))
            except Exception as exc:
                message = f"{type(exc).__name__}: {exc}"
                logger.warning("目录内容删除失败 {}: {}", path, message)
                self._message(f"删除失败：{path}，{message}")
                results.append(self._target_result(target, "failed", message))
        self._message(f"删除目录内容完成：{'; '.join(rule_result.root_paths)}")
        return results

    def _blocked_content_roots(self, rule_result: ScanRuleResult) -> list[CleanFileResult]:
        blocked: list[CleanFileResult] = []
        for raw_root in rule_result.root_paths:
            if self._is_link_directory(Path(raw_root)):
                reason = "链接目录不允许按内容模式清理，避免递归影响目标目录"
            else:
                ok, reason = validate_delete_directory_path(raw_root, allow_preserved_content_root=True)
                if ok:
                    continue
            self._message(f"拒绝删除目录内容：{raw_root}，{reason}")
            blocked.append(
                CleanFileResult(
                    rule_id=rule_result.rule_id,
                    rule_name=rule_result.rule_name,
                    risk_level=rule_result.risk_level,
                    path=raw_root,
                    size=rule_result.total_bytes,
                    file_count=rule_result.file_count,
                    status="failed",
                    error_message=reason,
                )
            )
        return blocked

    def _clean_file(
        self,
        rule_id: str,
        rule_name: str,
        risk_level: str,
        path: str,
        size: int,
        delete_mode: str = "recycle_bin",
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
            self._delete_path(file_path, delete_mode)
            action = "已永久删除" if delete_mode == "permanent" else "已移至回收站"
            self._message(f"{action}：{file_path}")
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

    def _target_result(self, target: ScanTargetItem, status: str, error: str | None) -> CleanFileResult:
        return CleanFileResult(
            rule_id=target.rule_id,
            rule_name=target.rule_name,
            risk_level=target.risk_level,
            path=target.path,
            size=target.size,
            file_count=target.file_count,
            status=status,
            error_message=error,
        )

    def _delete_path(self, path: Path, delete_mode: str, is_link: bool = False) -> None:
        if delete_mode == "recycle_bin":
            send2trash(str(path))
            return

        if is_link:
            self._delete_link(path)
            return

        if path.is_dir():
            shutil.rmtree(str(path))
            return

        path.unlink()

    @staticmethod
    def _is_link_directory(path: Path) -> bool:
        try:
            return path.is_symlink() or is_junction(path)
        except OSError:
            return False

    @staticmethod
    def _delete_link(path: Path) -> None:
        try:
            if path.is_symlink():
                path.unlink()
                return
            if is_junction(path):
                remove_junction(path)
                return
            path.rmdir()
        except JunctionError:
            raise
        except FileNotFoundError:
            raise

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
