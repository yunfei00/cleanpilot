from __future__ import annotations

from pathlib import Path, PureWindowsPath

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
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
from cleanpilot.ui.scan_result_store import ScanItem, ScanResultStore
from cleanpilot.ui.widgets.risk_badge import risk_label

PATH_ROLE = Qt.ItemDataRole.UserRole + 1
RULE_ROLE = Qt.ItemDataRole.UserRole + 2


def middle_elide_path(path: str, max_chars: int = 88) -> str:
    if len(path) <= max_chars:
        return path
    normalized = path.replace("/", "\\")
    parts = normalized.split("\\")
    if len(parts) >= 6:
        candidate = "\\".join(parts[:3] + ["..."] + parts[-2:])
        if len(candidate) <= max_chars + 12:
            return candidate
    keep = max(12, (max_chars - 3) // 2)
    return f"{path[:keep]}...{path[-keep:]}"


class ScanResultPage(QWidget):
    def __init__(self, store: ScanResultStore | None = None, parent=None) -> None:
        super().__init__(parent)
        self.store = store or ScanResultStore(self)
        self.filtered_rules: list[ScanRuleResult] = []
        self.filtered_files: list[ScanItem] = []
        self.current_rule_id = ""
        self._rendering = False

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索规则名称、文件路径或状态")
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
        filter_layout.addWidget(QLabel("风险"))
        filter_layout.addWidget(self.risk_filter, 1)
        filter_layout.addWidget(QLabel("状态"))
        filter_layout.addWidget(self.status_filter, 1)
        filter_layout.addWidget(self.export_button)

        self.rule_table = QTableWidget(0, 6)
        self.rule_table.setHorizontalHeaderLabels(["", "规则名称", "文件数量", "总大小", "风险等级", "状态"])
        self.rule_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.rule_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.rule_table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._configure_rule_table_columns()

        self.file_table = QTableWidget(0, 6)
        self.file_table.setHorizontalHeaderLabels(["", "文件路径", "文件大小", "修改时间", "所属规则", "状态"])
        self.file_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.file_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.file_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.file_table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._configure_file_table_columns()

        splitter = QSplitter()
        splitter.setOrientation(Qt.Orientation.Horizontal)
        splitter.addWidget(self.rule_table)
        splitter.addWidget(self.file_table)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([430, 820])

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        layout.addLayout(filter_layout)
        layout.addWidget(splitter, 1)

        self.search_edit.textChanged.connect(self.apply_filters)
        self.risk_filter.currentIndexChanged.connect(self.apply_filters)
        self.status_filter.currentIndexChanged.connect(self.apply_filters)
        self.export_button.clicked.connect(self.export_csv)
        self.store.changed.connect(self._on_store_changed)
        self.rule_table.currentCellChanged.connect(self._on_rule_current_changed)
        self.rule_table.itemChanged.connect(self._on_rule_item_changed)
        self.file_table.itemChanged.connect(self._on_file_item_changed)
        self.file_table.cellDoubleClicked.connect(self._on_file_double_clicked)
        self.file_table.customContextMenuRequested.connect(self._show_file_context_menu)

        self._refresh_filter_values()
        self.apply_filters()

    @property
    def summary(self) -> ScanSummary | None:
        return self.store.summary

    def set_scan_summary(self, summary: ScanSummary) -> None:
        self.store.set_summary(summary)

    def apply_filters(self) -> None:
        if self.store.summary is None:
            self.filtered_rules = []
            self.filtered_files = []
            self._render_tables()
            return

        keyword = self.search_edit.text().strip().casefold()
        risk = self.risk_filter.currentData() or ""
        status = self.status_filter.currentData() or ""
        self.filtered_rules = []
        for result in self.store.summary.rule_results:
            if not self._rule_matches(result, keyword=keyword, risk=risk, status=status):
                continue
            visible_items = list(self.store.iter_visible_items(result))
            self.filtered_rules.append(
                result.model_copy(
                    update={
                        "file_count": self._items_file_count(visible_items),
                        "total_bytes": sum(item.size for item in visible_items),
                    }
                )
            )
        if self.current_rule_id and all(result.rule_id != self.current_rule_id for result in self.filtered_rules):
            self.current_rule_id = ""
        if not self.current_rule_id and self.filtered_rules:
            self.current_rule_id = self.filtered_rules[0].rule_id

        current_rule = self.store.find_rule(self.current_rule_id) if self.current_rule_id else None
        self.filtered_files = [
            item
            for item in (self.store.iter_visible_items(current_rule) if current_rule is not None else [])
            if self._item_matches(item, keyword=keyword, risk=risk, status=status)
        ]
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

    def _on_store_changed(self) -> None:
        self._refresh_filter_values()
        self.apply_filters()

    def _refresh_filter_values(self) -> None:
        current_status = self.status_filter.currentData() if self.status_filter.count() else ""
        statuses = sorted(
            {
                item.status
                for result in (self.store.summary.rule_results if self.store.summary else [])
                for item in self.store.iter_visible_items(result)
            }
            | ({result.status for result in self.store.summary.rule_results} if self.store.summary else set())
        )
        self.status_filter.blockSignals(True)
        self.status_filter.clear()
        self.status_filter.addItem("全部状态", "")
        for item_status in statuses:
            self.status_filter.addItem(item_status, item_status)
        index = self.status_filter.findData(current_status)
        self.status_filter.setCurrentIndex(index if index >= 0 else 0)
        self.status_filter.blockSignals(False)

    def _render_tables(self) -> None:
        self._rendering = True
        try:
            self.rule_table.setRowCount(len(self.filtered_rules))
            self.file_table.setRowCount(len(self.filtered_files))

            for row, result in enumerate(self.filtered_rules):
                checkbox = self._checkbox_item(result.rule_id in self.store.selected_rule_ids)
                checkbox.setData(RULE_ROLE, result.rule_id)
                self.rule_table.setItem(row, 0, checkbox)
                self.rule_table.setItem(row, 1, self._plain_item(result.rule_name, result.rule_name))
                self.rule_table.setItem(row, 2, self._plain_item(str(result.file_count), str(result.file_count), center=True))
                self.rule_table.setItem(row, 3, self._plain_item(format_bytes(result.total_bytes), str(result.total_bytes), center=True))
                self.rule_table.setItem(row, 4, self._plain_item(risk_label(result.risk_level), result.risk_level, center=True))
                self.rule_table.setItem(row, 5, self._plain_item(result.status, result.status, center=True))
                if result.rule_id == self.current_rule_id:
                    self.rule_table.selectRow(row)

            for row, item in enumerate(self.filtered_files):
                key = self.store.item_key(item)
                checkbox = self._checkbox_item(key in self.store.selected_item_keys and item.status != "deleted")
                checkbox.setData(RULE_ROLE, item.rule_id)
                checkbox.setData(PATH_ROLE, item.path)
                self.file_table.setItem(row, 0, checkbox)
                path_item = self._plain_item(middle_elide_path(item.path), item.path)
                path_item.setData(RULE_ROLE, item.rule_id)
                path_item.setData(PATH_ROLE, item.path)
                self.file_table.setItem(row, 1, path_item)
                self.file_table.setItem(row, 2, self._plain_item(format_bytes(item.size), str(item.size), center=True))
                modified_at = getattr(item, "modified_at", None)
                modified_text = modified_at.strftime("%Y-%m-%d %H:%M:%S") if modified_at is not None else "—"
                self.file_table.setItem(row, 3, self._plain_item(modified_text, modified_text, center=True))
                self.file_table.setItem(row, 4, self._plain_item(item.rule_name, item.rule_name, center=True))
                status_tip = item.error_message or item.status
                self.file_table.setItem(row, 5, self._plain_item(item.status, status_tip, center=True))
        finally:
            self._rendering = False

    @staticmethod
    def _checkbox_item(checked: bool) -> QTableWidgetItem:
        item = QTableWidgetItem()
        item.setFlags(
            Qt.ItemFlag.ItemIsEnabled
            | Qt.ItemFlag.ItemIsUserCheckable
            | Qt.ItemFlag.ItemIsSelectable
        )
        item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        return item

    @staticmethod
    def _plain_item(text: str, tooltip: str = "", *, center: bool = False) -> QTableWidgetItem:
        item = QTableWidgetItem(text)
        if tooltip:
            item.setToolTip(tooltip)
        if center:
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        return item

    def _on_rule_current_changed(self, current_row: int, _current_column: int, _prev_row: int, _prev_column: int) -> None:
        if self._rendering or current_row < 0 or current_row >= len(self.filtered_rules):
            return
        result = self.filtered_rules[current_row]
        if self.current_rule_id == result.rule_id:
            return
        self.current_rule_id = result.rule_id
        self.store.set_current_rule(result.rule_name)
        self.apply_filters()

    def _on_rule_item_changed(self, item: QTableWidgetItem) -> None:
        if self._rendering or item.column() != 0:
            return
        rule_id = item.data(RULE_ROLE)
        if rule_id:
            self.store.set_rule_selected(str(rule_id), item.checkState() == Qt.CheckState.Checked)

    def _on_file_item_changed(self, item: QTableWidgetItem) -> None:
        if self._rendering or item.column() != 0:
            return
        rule_id = item.data(RULE_ROLE)
        path = item.data(PATH_ROLE)
        if rule_id and path:
            self.store.set_item_selected(str(rule_id), str(path), item.checkState() == Qt.CheckState.Checked)

    def _on_file_double_clicked(self, row: int, column: int) -> None:
        if column != 1:
            return
        path = self._path_for_row(row)
        if path:
            self._open_in_folder(path)

    def _show_file_context_menu(self, position) -> None:
        row = self.file_table.rowAt(position.y())
        path = self._path_for_row(row)
        rule_id = self._rule_for_row(row)
        if not path or not rule_id:
            return

        menu = QMenu(self)
        open_action = QAction("打开所在文件夹", self)
        copy_action = QAction("复制完整路径", self)
        remove_action = QAction("从清理列表移除", self)
        menu.addAction(open_action)
        menu.addAction(copy_action)
        menu.addAction(remove_action)

        open_action.triggered.connect(lambda: self._open_in_folder(path))
        copy_action.triggered.connect(lambda: QApplication.clipboard().setText(path))
        remove_action.triggered.connect(lambda: self.store.remove_item(rule_id, path))
        menu.exec(self.file_table.viewport().mapToGlobal(position))

    def _path_for_row(self, row: int) -> str:
        if row < 0:
            return ""
        item = self.file_table.item(row, 1)
        return str(item.data(PATH_ROLE)) if item is not None and item.data(PATH_ROLE) else ""

    def _rule_for_row(self, row: int) -> str:
        if row < 0:
            return ""
        item = self.file_table.item(row, 1)
        return str(item.data(RULE_ROLE)) if item is not None and item.data(RULE_ROLE) else ""

    @staticmethod
    def _open_in_folder(path: str) -> None:
        candidate = Path(path)
        folder = candidate if candidate.is_dir() else candidate.parent
        if not folder.exists():
            folder = Path(PureWindowsPath(path).parent)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    @staticmethod
    def _rule_matches(result: ScanRuleResult, keyword: str, risk: str, status: str) -> bool:
        if risk and result.risk_level != risk:
            return False
        if status and result.status != status:
            return False
        if not keyword:
            return True
        paths = " ".join(item.path for item in [*result.files, *result.targets])
        return keyword in " ".join([result.rule_name, result.rule_id, result.status, paths]).casefold()

    @staticmethod
    def _item_matches(item: ScanFileItem | ScanTargetItem, keyword: str, risk: str, status: str) -> bool:
        if risk and item.risk_level != risk:
            return False
        if status and item.status != status:
            return False
        if not keyword:
            return True
        return keyword in " ".join([item.path, item.rule_name, item.rule_id, item.status]).casefold()

    @staticmethod
    def _items_file_count(items: list[ScanItem]) -> int:
        total = 0
        for item in items:
            if isinstance(item, ScanTargetItem):
                total += max(item.file_count, 1)
            else:
                total += 1
        return total

    def _configure_rule_table_columns(self) -> None:
        header = self.rule_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.rule_table.setColumnWidth(0, 40)
        self.rule_table.setColumnWidth(1, 180)
        self.rule_table.setColumnWidth(2, 86)
        self.rule_table.setColumnWidth(3, 100)
        self.rule_table.setColumnWidth(4, 90)
        self.rule_table.setColumnWidth(5, 90)

    def _configure_file_table_columns(self) -> None:
        header = self.file_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(False)
        self.file_table.setColumnWidth(0, 40)
        self.file_table.setColumnWidth(1, 760)
        self.file_table.setColumnWidth(2, 110)
        self.file_table.setColumnWidth(3, 160)
        self.file_table.setColumnWidth(4, 140)
        self.file_table.setColumnWidth(5, 100)
