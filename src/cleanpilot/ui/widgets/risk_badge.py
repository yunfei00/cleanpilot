from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel


RISK_LABELS = {
    "low": "低风险",
    "medium": "中风险",
    "high": "高风险",
    "danger": "危险",
    "低风险": "低风险",
    "中风险": "中风险",
    "高风险": "高风险",
    "危险": "危险",
}

RISK_COLORS = {
    "low": "#2e7d32",
    "medium": "#b8860b",
    "high": "#ef6c00",
    "danger": "#c62828",
    "低风险": "#2e7d32",
    "中风险": "#b8860b",
    "高风险": "#ef6c00",
    "危险": "#c62828",
}


def risk_label(level: str) -> str:
    return RISK_LABELS.get(level, level)


def risk_color(level: str) -> str:
    if level in RISK_COLORS:
        return RISK_COLORS[level]
    key = str(level).lower()
    return RISK_COLORS.get(key, "#6b7280")


class RiskBadge(QLabel):
    def __init__(self, level: str, parent=None) -> None:
        super().__init__(risk_label(level), parent)
        self.setAlignment(Qt.AlignCenter)
        self.setProperty("riskLevel", level)
        self.setStyleSheet(
            f"""
            QLabel {{
                background: {risk_color(level)};
                color: white;
                border-radius: 4px;
                padding: 2px 8px;
                font-weight: 600;
            }}
            """
        )

