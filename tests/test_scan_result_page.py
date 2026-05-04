from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from cleanpilot.core.models import ScanRuleResult, ScanSummary, ScanTargetItem
from cleanpilot.core.size_utils import format_bytes
from cleanpilot.ui.scan_result_page import ScanResultPage


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_scan_result_page_counts_directory_targets() -> None:
    app = _app()
    page = ScanResultPage()
    target = ScanTargetItem(
        rule_id="user_temp",
        rule_name="用户临时文件",
        risk_level="low",
        path=r"C:\Users\demo\AppData\Local\Temp",
        size=8,
        file_count=2,
        delete_target="directory",
        delete_mode="recycle_bin",
    )
    summary = ScanSummary(
        total_files=2,
        total_bytes=8,
        rule_results=[
            ScanRuleResult(
                rule_id="user_temp",
                rule_name="用户临时文件",
                risk_level="low",
                delete_target="directory",
                delete_mode="recycle_bin",
                file_count=2,
                total_bytes=8,
                status="ok",
                targets=[target],
                root_paths=[target.path],
            )
        ],
    )

    page.set_scan_summary(summary)
    app.processEvents()

    assert page.rule_table.item(0, 2).text() == "2"
    assert page.rule_table.item(0, 3).text() == format_bytes(8)
    assert page.file_table.rowCount() == 1
    assert page.file_table.item(0, 1).text() == target.path
    assert page.file_table.item(0, 1).toolTip() == target.path
    assert page.file_table.item(0, 2).text() == format_bytes(8)

    page.deleteLater()
