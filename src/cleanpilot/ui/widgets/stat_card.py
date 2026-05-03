from __future__ import annotations

from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget


class StatCard(QWidget):
    def __init__(self, title: str, value: str = "0", parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("StatCard")
        self.title_label = QLabel(title)
        self.title_label.setObjectName("StatCardTitle")
        self.value_label = QLabel(value)
        self.value_label.setObjectName("StatCardValue")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)
        layout.addWidget(self.title_label)
        layout.addWidget(self.value_label)

    def set_value(self, value: str) -> None:
        self.value_label.setText(value)

