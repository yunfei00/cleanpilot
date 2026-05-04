from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from cleanpilot.core.size_utils import format_bytes
from cleanpilot.ui.scan_result_store import ScanResultStore


class GlobalTaskStatusBar(QWidget):
    view_details_requested = Signal()
    clean_selected_requested = Signal()
    clear_requested = Signal()

    def __init__(self, store: ScanResultStore, parent=None) -> None:
        super().__init__(parent)
        self.store = store
        self.setObjectName("GlobalTaskStatusBar")
        self.setMinimumHeight(52)
        self.setMaximumHeight(58)

        self.state_label = QLabel()
        self.files_label = QLabel()
        self.size_label = QLabel()
        self.rule_label = QLabel()
        self.progress_label = QLabel()
        self.item_label = QLabel()

        self.view_button = QPushButton("查看详情")
        self.clean_button = QPushButton("清理选中项")
        self.clear_button = QPushButton("清空结果")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 8, 16, 8)
        layout.setSpacing(12)
        layout.addWidget(self.state_label)
        layout.addWidget(self.files_label)
        layout.addWidget(self.size_label)
        layout.addWidget(self.rule_label)
        layout.addWidget(self.progress_label)
        layout.addWidget(self.item_label, 1)
        layout.addWidget(self.view_button)
        layout.addWidget(self.clean_button)
        layout.addWidget(self.clear_button)

        self.view_button.clicked.connect(self.view_details_requested.emit)
        self.clean_button.clicked.connect(self.clean_selected_requested.emit)
        self.clear_button.clicked.connect(self.clear_requested.emit)
        self.store.changed.connect(self.refresh)
        for label in [
            self.state_label,
            self.files_label,
            self.size_label,
            self.rule_label,
            self.progress_label,
            self.item_label,
        ]:
            label.setAlignment(Qt.AlignmentFlag.AlignVCenter)
            label.setMinimumHeight(28)
        for button in [self.view_button, self.clean_button, self.clear_button]:
            button.setMinimumHeight(30)
        self.refresh()

    def refresh(self) -> None:
        files, size = self.store.pending_totals()
        state = self.store.task_state
        busy = state in {"扫描中", "清理中"}
        has_summary = self.store.summary is not None

        self.state_label.setText(f"当前状态：{state}")
        self.files_label.setText(f"待清理文件：{files}")
        self.size_label.setText(f"待清理大小：{format_bytes(size)}")
        self.rule_label.setText(f"当前规则：{self.store.current_rule_name}")

        if state == "清理中":
            self.progress_label.setText(
                f"进度：{self.store.progress}%（{self.store.clean_processed}/{self.store.clean_total}）"
            )
            self.item_label.setText(f"正在处理：{self._short_text(self.store.current_item_path)}")
            self.item_label.setToolTip(self.store.current_item_path)
        elif state == "扫描中":
            self.progress_label.setText(f"进度：{self.store.progress}%")
            self.item_label.setText("")
            self.item_label.setToolTip("")
        else:
            self.progress_label.setText("")
            self.item_label.setText("")
            self.item_label.setToolTip("")

        self.view_button.setVisible(has_summary and not busy)
        self.clean_button.setVisible(has_summary and not busy)
        self.clear_button.setVisible(has_summary and not busy)
        self.clean_button.setEnabled(files > 0)

    @staticmethod
    def _short_text(text: str, limit: int = 72) -> str:
        if len(text) <= limit:
            return text
        keep = max(10, (limit - 3) // 2)
        return f"{text[:keep]}...{text[-keep:]}"
