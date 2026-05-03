from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QProgressBar,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from cleanpilot.core.models import CleanRule, CleanSummary, ScanSummary
from cleanpilot.core.size_utils import format_bytes
from cleanpilot.ui.widgets.stat_card import StatCard


class DashboardPage(QWidget):
    scan_requested = Signal()
    clean_requested = Signal()
    scan_cancel_requested = Signal()
    migration_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.space_card = StatCard("可清理空间", "0 B")
        self.files_card = StatCard("可清理文件数量", "0")
        self.rules_card = StatCard("启用规则数量", "0")
        self.risk_card = StatCard("风险提醒数量", "0")

        card_layout = QGridLayout()
        card_layout.setSpacing(12)
        card_layout.addWidget(self.space_card, 0, 0)
        card_layout.addWidget(self.files_card, 0, 1)
        card_layout.addWidget(self.rules_card, 0, 2)
        card_layout.addWidget(self.risk_card, 0, 3)

        self.scan_button = QPushButton("开始扫描")
        self.scan_button.setObjectName("PrimaryButton")
        self.cancel_scan_button = QPushButton("取消扫描")
        self.cancel_scan_button.setEnabled(False)
        self.clean_button = QPushButton("开始清理")
        self.clean_button.setObjectName("DangerButton")
        self.migration_button = QPushButton("进入缓存迁移")

        button_layout = QHBoxLayout()
        button_layout.addWidget(self.scan_button)
        button_layout.addWidget(self.cancel_scan_button)
        button_layout.addWidget(self.clean_button)
        button_layout.addWidget(self.migration_button)
        button_layout.addStretch(1)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("扫描进度：%p%")

        self.log_output = QTextEdit()
        self.log_output.setReadOnly(True)
        self.log_output.setMinimumHeight(220)
        self.log_output.setPlaceholderText("实时日志输出")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(16)
        layout.addLayout(card_layout)
        layout.addLayout(button_layout)
        layout.addWidget(self.progress_bar)
        layout.addWidget(self.log_output, 1)

        self.scan_button.clicked.connect(self.scan_requested.emit)
        self.clean_button.clicked.connect(self.clean_requested.emit)
        self.cancel_scan_button.clicked.connect(self.scan_cancel_requested.emit)
        self.migration_button.clicked.connect(self.migration_requested.emit)

    def update_rules(self, rules: list[CleanRule]) -> None:
        enabled = [rule for rule in rules if rule.enabled]
        risk_count = sum(1 for rule in enabled if rule.risk_level in {"medium", "high", "danger"})
        self.rules_card.set_value(str(len(enabled)))
        self.risk_card.set_value(str(risk_count))

    def update_scan_summary(self, summary: ScanSummary) -> None:
        self.space_card.set_value(format_bytes(summary.total_bytes))
        self.files_card.set_value(str(summary.total_files))

    def update_clean_summary(self, summary: CleanSummary) -> None:
        self.space_card.set_value(format_bytes(max(summary.total_bytes - summary.deleted_bytes, 0)))
        self.files_card.set_value(str(max(summary.total_files - summary.deleted_files, 0)))

    def reset_scan_stats(self) -> None:
        self.space_card.set_value("0 B")
        self.files_card.set_value("0")
        self.set_scan_progress(0)

    def append_log(self, message: str) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_output.append(f"[{timestamp}] {message}")

    def set_running(self, running: bool, allow_cancel: bool = False) -> None:
        self.scan_button.setEnabled(not running)
        self.clean_button.setEnabled(not running)
        self.migration_button.setEnabled(not running)
        self.cancel_scan_button.setEnabled(running and allow_cancel)

    def set_scan_progress(self, value: int) -> None:
        self.progress_bar.setValue(max(0, min(100, value)))
