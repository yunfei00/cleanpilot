from __future__ import annotations

from collections import Counter
from typing import Iterable

from PySide6.QtCore import QObject, Signal

from cleanpilot.core.models import (
    CleanSummary,
    DeleteMode,
    ScanFileItem,
    ScanRuleResult,
    ScanSummary,
    ScanTargetItem,
)

ScanItem = ScanFileItem | ScanTargetItem


class ScanResultStore(QObject):
    changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.summary: ScanSummary | None = None
        self.task_state = "未扫描"
        self.current_rule_name = "—"
        self.current_item_path = ""
        self.progress = 0
        self.clean_processed = 0
        self.clean_total = 0
        self.selected_rule_ids: set[str] = set()
        self.selected_item_keys: set[tuple[str, str]] = set()
        self.removed_item_keys: set[tuple[str, str]] = set()

    def set_task_state(
        self,
        state: str,
        *,
        progress: int | None = None,
        current_rule_name: str | None = None,
        current_item_path: str | None = None,
        clean_processed: int | None = None,
        clean_total: int | None = None,
    ) -> None:
        self.task_state = state
        if progress is not None:
            self.progress = max(0, min(100, progress))
        if current_rule_name is not None:
            self.current_rule_name = current_rule_name or "—"
        if current_item_path is not None:
            self.current_item_path = current_item_path
        if clean_processed is not None:
            self.clean_processed = clean_processed
        if clean_total is not None:
            self.clean_total = clean_total
        self.changed.emit()

    def set_summary(self, summary: ScanSummary) -> None:
        self.summary = summary.model_copy(deep=True)
        self.selected_rule_ids.clear()
        self.selected_item_keys.clear()
        self.removed_item_keys.clear()
        if self.summary is not None:
            for result in self.summary.rule_results:
                active_items = list(self.iter_visible_items(result))
                if active_items:
                    self.selected_rule_ids.add(result.rule_id)
                    self.selected_item_keys.update(self.item_key(item) for item in active_items)
        self.task_state = "扫描完成" if summary.status != "cancelled" else "未扫描"
        self.progress = 100 if summary.status != "cancelled" else self.progress
        self.clean_processed = 0
        self.clean_total = 0
        self.current_item_path = ""
        self.changed.emit()

    def clear(self) -> None:
        self.summary = None
        self.task_state = "未扫描"
        self.current_rule_name = "—"
        self.current_item_path = ""
        self.progress = 0
        self.clean_processed = 0
        self.clean_total = 0
        self.selected_rule_ids.clear()
        self.selected_item_keys.clear()
        self.removed_item_keys.clear()
        self.changed.emit()

    def set_current_rule(self, rule_name: str) -> None:
        self.current_rule_name = rule_name or "—"
        self.changed.emit()

    def set_rule_selected(self, rule_id: str, selected: bool) -> None:
        if self.summary is None:
            return
        result = self.find_rule(rule_id)
        if result is None:
            return
        keys = {self.item_key(item) for item in self.iter_visible_items(result) if item.status != "deleted"}
        if selected:
            self.selected_rule_ids.add(rule_id)
            self.selected_item_keys.update(keys)
        else:
            self.selected_rule_ids.discard(rule_id)
            self.selected_item_keys.difference_update(keys)
        self.changed.emit()

    def set_item_selected(self, rule_id: str, path: str, selected: bool) -> None:
        key = (rule_id, path)
        if key in self.removed_item_keys:
            return
        if selected:
            self.selected_item_keys.add(key)
            self.selected_rule_ids.add(rule_id)
        else:
            self.selected_item_keys.discard(key)
            if not self._has_selected_item_for_rule(rule_id):
                self.selected_rule_ids.discard(rule_id)
        self.changed.emit()

    def remove_item(self, rule_id: str, path: str) -> None:
        key = (rule_id, path)
        self.removed_item_keys.add(key)
        self.selected_item_keys.discard(key)
        if not self._has_selected_item_for_rule(rule_id):
            self.selected_rule_ids.discard(rule_id)
        self.changed.emit()

    def selected_summary(self, *, delete_mode: DeleteMode | None = None) -> ScanSummary | None:
        if self.summary is None:
            return None

        selected_results: list[ScanRuleResult] = []
        total_files = 0
        total_bytes = 0
        for result in self.summary.rule_results:
            if result.rule_id not in self.selected_rule_ids:
                continue
            files = [
                item.model_copy(deep=True)
                for item in result.files
                if self._is_selected_clean_item(item)
            ]
            targets = [
                item.model_copy(deep=True)
                for item in result.targets
                if self._is_selected_clean_item(item)
            ]
            if delete_mode is not None:
                targets = [target.model_copy(update={"delete_mode": delete_mode}) for target in targets]
            file_count = len(files) + sum(max(target.file_count, 1) for target in targets)
            total_size = sum(item.size for item in files) + sum(target.size for target in targets)
            if file_count == 0:
                continue
            selected_results.append(
                result.model_copy(
                    update={
                        "delete_mode": delete_mode or result.delete_mode,
                        "files": files,
                        "targets": targets,
                        "file_count": file_count,
                        "total_bytes": total_size,
                    },
                    deep=True,
                )
            )
            total_files += file_count
            total_bytes += total_size

        return self.summary.model_copy(
            update={
                "rule_results": selected_results,
                "total_files": total_files,
                "total_bytes": total_bytes,
            },
            deep=True,
        )

    def apply_clean_summary(self, clean_summary: CleanSummary) -> None:
        if self.summary is None:
            return

        results_by_key = {
            (result.rule_id, result.path): result
            for result in clean_summary.file_results
        }
        for result in self.summary.rule_results:
            for item in self.iter_all_items(result):
                clean_result = results_by_key.get(self.item_key(item))
                if clean_result is None:
                    continue
                item.status = "deleted" if clean_result.status == "deleted" else "failed"
                item.error_message = clean_result.error_message
                if item.status == "deleted":
                    self.selected_item_keys.discard(self.item_key(item))
            visible_items = list(self.iter_visible_items(result))
            if visible_items and all(item.status == "deleted" for item in visible_items):
                result.status = "cleaned"
                self.selected_rule_ids.discard(result.rule_id)
            elif any(item.status == "failed" for item in visible_items):
                result.status = "failed" if not any(item.status == "deleted" for item in visible_items) else "partial_failed"
            elif any(item.status == "deleted" for item in visible_items):
                result.status = "partial_cleaned"

        self.task_state = "清理完成"
        self.progress = 100
        self.clean_processed = clean_summary.deleted_files + clean_summary.failed_files
        self.clean_total = clean_summary.total_files
        self.changed.emit()

    def pending_totals(self) -> tuple[int, int]:
        summary = self.selected_summary()
        if summary is None:
            return 0, 0
        return summary.total_files, summary.total_bytes

    def selected_rule_count(self) -> int:
        summary = self.selected_summary()
        return len(summary.rule_results) if summary is not None else 0

    def risk_counts(self, summary: ScanSummary | None = None) -> Counter[str]:
        source = summary or self.selected_summary()
        if source is None:
            return Counter()
        return Counter(result.risk_level for result in source.rule_results if result.file_count > 0)

    def delete_modes(self, summary: ScanSummary | None = None) -> set[str]:
        source = summary or self.selected_summary()
        if source is None:
            return set()
        return {result.delete_mode for result in source.rule_results if result.file_count > 0}

    def find_rule(self, rule_id: str) -> ScanRuleResult | None:
        if self.summary is None:
            return None
        return next((result for result in self.summary.rule_results if result.rule_id == rule_id), None)

    def iter_visible_items(self, result: ScanRuleResult) -> Iterable[ScanItem]:
        return (
            item
            for item in self.iter_all_items(result)
            if self.item_key(item) not in self.removed_item_keys
        )

    @staticmethod
    def iter_all_items(result: ScanRuleResult) -> Iterable[ScanItem]:
        yield from result.files
        yield from result.targets

    @staticmethod
    def item_key(item: ScanItem) -> tuple[str, str]:
        return item.rule_id, item.path

    def _is_selected_clean_item(self, item: ScanItem) -> bool:
        key = self.item_key(item)
        return (
            key in self.selected_item_keys
            and key not in self.removed_item_keys
            and item.status != "deleted"
        )

    def _has_selected_item_for_rule(self, rule_id: str) -> bool:
        return any(key_rule == rule_id for key_rule, _path in self.selected_item_keys)
