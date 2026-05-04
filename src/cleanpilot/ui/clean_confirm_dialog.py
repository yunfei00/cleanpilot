from __future__ import annotations

from collections import Counter

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QTextEdit,
    QVBoxLayout,
)

from cleanpilot.core.models import DeleteMode, ScanSummary
from cleanpilot.core.size_utils import format_bytes
from cleanpilot.ui.widgets.risk_badge import risk_label


class CleanConfirmDialog(QDialog):
    def __init__(self, summary: ScanSummary, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("确认清理选中项")
        self.resize(620, 460)
        self.summary = summary

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("移动到回收站", "recycle_bin")
        self.mode_combo.addItem("直接删除", "permanent")

        self.warning_label = QLabel("默认会移动到回收站。选择直接删除后，文件不会进入回收站。")
        self.warning_label.setWordWrap(True)

        form = QFormLayout()
        form.addRow("选中规则数量", QLabel(str(len(summary.rule_results))))
        form.addRow("文件数量", QLabel(str(summary.total_files)))
        form.addRow("总大小", QLabel(format_bytes(summary.total_bytes)))
        form.addRow("风险等级", QLabel(self._risk_summary_text(summary)))
        form.addRow("删除方式", self.mode_combo)

        self.directory_text = QTextEdit()
        self.directory_text.setReadOnly(True)
        self.directory_text.setMinimumHeight(140)
        self.directory_text.setPlainText(self._directory_targets_text(summary))

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("确认清理")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.warning_label)
        layout.addWidget(QLabel("目录级删除目标"))
        layout.addWidget(self.directory_text)
        layout.addWidget(buttons)

    def delete_mode(self) -> DeleteMode:
        return self.mode_combo.currentData() or "recycle_bin"

    @staticmethod
    def _risk_summary_text(summary: ScanSummary) -> str:
        counts = Counter(result.risk_level for result in summary.rule_results)
        if not counts:
            return "无"
        levels = ["low", "medium", "high", "danger"]
        return "，".join(f"{risk_label(level)} {counts[level]}" for level in levels if counts[level])

    @staticmethod
    def _directory_targets_text(summary: ScanSummary) -> str:
        lines: list[str] = []
        for result in summary.rule_results:
            if result.delete_target != "directory":
                continue
            targets = result.targets or []
            for target in targets:
                lines.append(f"{result.rule_name}：{target.path}")
            if not targets:
                lines.extend(f"{result.rule_name}：{path}" for path in result.root_paths)
        if not lines:
            return "本次没有目录级删除规则。"
        return "\n".join(lines)
