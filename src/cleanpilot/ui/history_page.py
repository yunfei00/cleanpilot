from __future__ import annotations

from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from cleanpilot.core.size_utils import format_bytes
from cleanpilot.storage.history_repository import HistoryRepository


class HistoryPage(QWidget):
    def __init__(self, repository: HistoryRepository, parent=None) -> None:
        super().__init__(parent)
        self.repository = repository
        self.refresh_button = QPushButton("刷新历史")
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["清理时间", "删除文件数量", "失败文件数量", "释放空间", "清理状态"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.addWidget(self.refresh_button)
        layout.addWidget(self.table, 1)

        self.refresh_button.clicked.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        rows = self.repository.list_history()
        self.table.setRowCount(len(rows))
        for row, item in enumerate(rows):
            self.table.setItem(row, 0, QTableWidgetItem(item.get("finished_at") or item.get("started_at") or ""))
            self.table.setItem(row, 1, QTableWidgetItem(str(item.get("deleted_files", 0))))
            self.table.setItem(row, 2, QTableWidgetItem(str(item.get("failed_files", 0))))
            self.table.setItem(row, 3, QTableWidgetItem(format_bytes(int(item.get("deleted_bytes", 0)))))
            self.table.setItem(row, 4, QTableWidgetItem(str(item.get("status", ""))))

