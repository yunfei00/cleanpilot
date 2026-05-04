from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from cleanpilot.core.exporter import export_scan_items_csv
from cleanpilot.core.models import ScanFileItem, ScanRuleResult, ScanSummary, ScanTargetItem
from cleanpilot.core.size_utils import format_bytes
from cleanpilot.ui.widgets.risk_badge import risk_label


class ScanResultPage(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.summary: ScanSummary | None = None
        self.filtered_rules: list[ScanRuleResult] = []
        self.filtered_files: list[ScanFileItem | ScanTargetItem] = []

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索文件路径或规则名称")
        self.rule_filter = QComboBox()
        self.risk_filter = QComboBox()
        self.risk_filter.addItem("全部风险", "")
        for level in ["low", "medium", "high", "danger"]:
            self.risk_filter.addItem(risk_label(level), level)
        self.status_filter = QComboBox()
        self.status_filter.addItem("全部状态", "")
        self.export_button = QPushButton("导出 CSV")

        filter_layout = QHBoxLayout()
        filter_layout.addWidget(QLabel("搜索"))
        filter_layout.addWidget(self.search_edit, 2)
        filter_layout.addWidget(QLabel("规则"))
        filter_layout.addWidget(self.rule_filter, 1)
        filter_layout.addWidget(QLabel("风险"))
        filter_layout.addWidget(self.risk_filter, 1)
        filter_layout.addWidget(QLabel("状态"))
        filter_layout.addWidget(self.status_filter, 1)
        filter_layout.addWidget(self.export_button)

        self.rule_table = QTableWidget(0, 5)
        self.rule_table.setHorizontalHeaderLabels(["规则名称", "文件数量", "总大小", "风险等级", "状态"])
        self.rule_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.rule_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.rule_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)

        self.file_table = QTableWidget(0, 5)
        self.file_table.setHorizontalHeaderLabels(["文件路径", "文件大小", "修改时间", "所属规则", "状态"])
        self.file_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.file_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.file_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)

        splitter = QSplitter()
        splitter.setOrientation(Qt.Vertical)
        splitter.addWidget(self.rule_table)
        splitter.addWidget(self.file_table)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        layout.addLayout(filter_layout)
        layout.addWidget(splitter, 1)

        self.search_edit.textChanged.connect(self.apply_filters)
        self.rule_filter.currentIndexChanged.connect(self.apply_filters)
        self.risk_filter.currentIndexChanged.connect(self.apply_filters)
        self.status_filter.currentIndexChanged.connect(self.apply_filters)
        self.export_button.clicked.connect(self.export_csv)

        self._refresh_filter_values()

    def set_scan_summary(self, summary: ScanSummary) -> None:
        self.summary = summary
        self._refresh_filter_values()
        self.apply_filters()

    def apply_filters(self) -> None:
        if self.summary is None:
            self.filtered_rules = []
            self.filtered_files = []
            self._render_tables()
            return

        keyword = self.search_edit.text().strip().casefold()
        rule_id = self.rule_filter.currentData() or ""
        risk = self.risk_filter.currentData() or ""
        status = self.status_filter.currentData() or ""

        filtered_rules: list[ScanRuleResult] = []
        filtered_files: list[ScanFileItem | ScanTargetItem] = []

        for result in self.summary.rule_results:
            files = [
                item
                for item in result.files
                if self._file_matches(item, keyword=keyword, rule_id=rule_id, risk=risk, status=status)
            ]
            targets = [
                item
                for item in result.targets
                if self._target_matches(item, keyword=keyword, rule_id=rule_id, risk=risk, status=status)
            ]
            rule_matches = self._rule_matches(result, keyword=keyword, rule_id=rule_id, risk=risk, status=status)
            if rule_matches or files or targets:
                file_count = len(files) + sum(item.file_count for item in targets)
                total_bytes = sum(item.size for item in files) + sum(item.size for item in targets)
                filtered_rules.append(
                    result.model_copy(
                        update={
                            "files": files,
                            "targets": targets,
                            "file_count": file_count,
                            "total_bytes": total_bytes,
                        }
                    )
                )
                filtered_files.extend(files)
                filtered_files.extend(targets)

        self.filtered_rules = filtered_rules
        self.filtered_files = filtered_files
        self._render_tables()

    def export_csv(self) -> None:
        if not self.filtered_files:
            QMessageBox.information(self, "没有可导出数据", "当前筛选条件下没有文件明细可导出。")
            return
        path, _ = QFileDialog.getSaveFileName(self, "导出扫描结果", "cleanpilot_scan_results.csv", "CSV 文件 (*.csv)")
        if not path:
            return
        try:
            self.export_filtered_csv(path)
        except OSError as exc:
            QMessageBox.critical(self, "导出失败", f"扫描结果导出失败：{exc}")
            return
        QMessageBox.information(self, "导出完成", f"已导出 {len(self.filtered_files)} 条文件记录。")

    def export_filtered_csv(self, path: str | Path) -> None:
        export_scan_items_csv(self.filtered_files, path)

    def _refresh_filter_values(self) -> None:
        current_rule = self.rule_filter.currentData() if self.rule_filter.count() else ""
        current_status = self.status_filter.currentData() if self.status_filter.count() else ""

        self.rule_filter.blockSignals(True)
        self.rule_filter.clear()
        self.rule_filter.addItem("全部规则", "")
        if self.summary is not None:
            for result in self.summary.rule_results:
                self.rule_filter.addItem(result.rule_name, result.rule_id)
        index = self.rule_filter.findData(current_rule)
        self.rule_filter.setCurrentIndex(index if index >= 0 else 0)
        self.rule_filter.blockSignals(False)

        statuses = sorted(
            {
                item.status
                for result in (self.summary.rule_results if self.summary else [])
                for item in result.files
            }
            | {
                item.status
                for result in (self.summary.rule_results if self.summary else [])
                for item in result.targets
            }
            | ({result.status for result in self.summary.rule_results} if self.summary else set())
        )
        self.status_filter.blockSignals(True)
        self.status_filter.clear()
        self.status_filter.addItem("全部状态", "")
        for item_status in statuses:
            self.status_filter.addItem(item_status, item_status)
        index = self.status_filter.findData(current_status)
        self.status_filter.setCurrentIndex(index if index >= 0 else 0)
        self.status_filter.blockSignals(False)

    @staticmethod
    def _rule_matches(result: ScanRuleResult, keyword: str, rule_id: str, risk: str, status: str) -> bool:
        if rule_id and result.rule_id != rule_id:
            return False
        if risk and result.risk_level != risk:
            return False
        if status and result.status != status:
            return False
        if not keyword:
            return True
        return keyword in " ".join([result.rule_name, result.rule_id, result.status]).casefold()

    @staticmethod
    def _file_matches(item: ScanFileItem, keyword: str, rule_id: str, risk: str, status: str) -> bool:
        if rule_id and item.rule_id != rule_id:
            return False
        if risk and item.risk_level != risk:
            return False
        if status and item.status != status:
            return False
        if not keyword:
            return True
        return keyword in " ".join([item.path, item.rule_name, item.rule_id, item.status]).casefold()

    @staticmethod
    def _target_matches(item: ScanTargetItem, keyword: str, rule_id: str, risk: str, status: str) -> bool:
        if rule_id and item.rule_id != rule_id:
            return False
        if risk and item.risk_level != risk:
            return False
        if status and item.status != status:
            return False
        if not keyword:
            return True
        return keyword in " ".join([item.path, item.rule_name, item.rule_id, item.status]).casefold()

    def _render_tables(self) -> None:
        self.rule_table.setRowCount(len(self.filtered_rules))
        self.file_table.setRowCount(len(self.filtered_files))

        for row, result in enumerate(self.filtered_rules):
            self.rule_table.setItem(row, 0, QTableWidgetItem(result.rule_name))
            self.rule_table.setItem(row, 1, QTableWidgetItem(str(result.file_count)))
            self.rule_table.setItem(row, 2, QTableWidgetItem(format_bytes(result.total_bytes)))
            self.rule_table.setItem(row, 3, QTableWidgetItem(risk_label(result.risk_level)))
            self.rule_table.setItem(row, 4, QTableWidgetItem(result.status))

        for row, item in enumerate(self.filtered_files):
            self.file_table.setItem(row, 0, QTableWidgetItem(item.path))
            self.file_table.setItem(row, 1, QTableWidgetItem(format_bytes(item.size)))
            modified_at = getattr(item, "modified_at", None)
            self.file_table.setItem(
                row,
                2,
                QTableWidgetItem(modified_at.strftime("%Y-%m-%d %H:%M:%S") if modified_at is not None else "—"),
            )
            self.file_table.setItem(row, 3, QTableWidgetItem(item.rule_name))
            self.file_table.setItem(row, 4, QTableWidgetItem(item.status))
