from __future__ import annotations

from datetime import datetime

from cleanpilot.core.models import CleanFileResult, CleanSummary, ScanFileItem, ScanRuleResult, ScanSummary
from cleanpilot.ui.scan_result_page import middle_elide_path
from cleanpilot.ui.scan_result_store import ScanResultStore


def _summary() -> ScanSummary:
    item = ScanFileItem(
        rule_id="temp",
        rule_name="用户临时文件",
        risk_level="low",
        path=r"C:\Users\demo\AppData\Local\Temp\a.tmp",
        size=8,
        modified_at=datetime(2026, 5, 4, 12, 0, 0),
    )
    return ScanSummary(
        total_files=1,
        total_bytes=8,
        rule_results=[
            ScanRuleResult(
                rule_id="temp",
                rule_name="用户临时文件",
                risk_level="low",
                file_count=1,
                total_bytes=8,
                status="ok",
                files=[item],
                root_paths=[r"C:\Users\demo\AppData\Local\Temp"],
            )
        ],
    )


def test_store_keeps_selected_summary_and_removes_items() -> None:
    store = ScanResultStore()
    store.set_summary(_summary())

    selected = store.selected_summary()
    assert selected is not None
    assert selected.total_files == 1

    store.remove_item("temp", r"C:\Users\demo\AppData\Local\Temp\a.tmp")

    selected = store.selected_summary()
    assert selected is not None
    assert selected.total_files == 0


def test_store_records_clean_failures() -> None:
    store = ScanResultStore()
    store.set_summary(_summary())
    clean_summary = CleanSummary(
        total_files=1,
        failed_files=1,
        total_bytes=8,
        status="failed",
        file_results=[
            CleanFileResult(
                rule_id="temp",
                rule_name="用户临时文件",
                risk_level="low",
                path=r"C:\Users\demo\AppData\Local\Temp\a.tmp",
                size=8,
                status="failed",
                error_message="PermissionError",
            )
        ],
    )

    store.apply_clean_summary(clean_summary)
    item = store.summary.rule_results[0].files[0]  # type: ignore[union-attr]

    assert item.status == "failed"
    assert item.error_message == "PermissionError"
    assert store.summary.rule_results[0].status == "failed"  # type: ignore[union-attr]


def test_middle_elide_path_keeps_readable_ends() -> None:
    assert (
        middle_elide_path(r"C:\Users\yunfei\AppData\Local\Temp\abc.tmp", max_chars=34)
        == r"C:\Users\yunfei\...\Temp\abc.tmp"
    )
