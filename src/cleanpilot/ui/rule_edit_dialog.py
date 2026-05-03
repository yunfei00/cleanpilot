from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from cleanpilot.core.models import CleanRule
from cleanpilot.core.rule_utils import current_timestamp, generate_custom_rule_id
from cleanpilot.core.safety import validate_clean_path


DEFAULT_DESCRIPTION = "用户自定义清理目录，请确认该目录中的文件可以安全删除。"
DEFAULT_IMPACT = "删除后可能无法恢复，建议先扫描确认文件列表后再清理。"
DEFAULT_RECOMMENDATION = "建议仅添加缓存、日志、临时文件、构建产物等可再生成目录。"


class RuleEditDialog(QDialog):
    def __init__(
        self,
        rule: CleanRule | None = None,
        existing_ids: set[str] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.original_rule = rule
        self.existing_ids = existing_ids or set()
        self.result_rule: CleanRule | None = None

        self.setWindowTitle("编辑自定义规则" if rule else "新增自定义规则")
        self.resize(620, 720)
        self.setMinimumSize(560, 520)

        self.name_edit = QLineEdit(rule.name if rule else "")
        self.category_edit = QLineEdit(rule.category if rule else "自定义规则")

        self.risk_combo = QComboBox()
        self.risk_combo.addItems(["low", "medium", "high", "danger"])
        self.risk_combo.setCurrentText(rule.risk_level if rule else "medium")

        self.paths_edit = QPlainTextEdit()
        self.paths_edit.setPlainText("\n".join(rule.paths) if rule else "")
        self.paths_edit.setPlaceholderText("%TEMP%\n%LOCALAPPDATA%\\pip\\Cache\nD:\\code_2026")

        self.enabled_check = QCheckBox("启用")
        self.enabled_check.setChecked(rule.enabled if rule else True)
        self.recursive_check = QCheckBox("递归扫描")
        self.recursive_check.setChecked(rule.recursive if rule else True)

        self.patterns_edit = QPlainTextEdit()
        self.patterns_edit.setPlainText("\n".join(rule.patterns) if rule else "*")
        self.exclude_patterns_edit = QPlainTextEdit()
        self.exclude_patterns_edit.setPlainText("\n".join(rule.exclude_patterns) if rule else "*.lock")

        self.older_than_spin = QSpinBox()
        self.older_than_spin.setRange(0, 3650)
        self.older_than_spin.setValue(rule.older_than_days if rule else 0)
        self.older_than_spin.setSuffix(" 天")

        self.delete_empty_dirs_check = QCheckBox("删除空目录")
        self.delete_empty_dirs_check.setChecked(rule.delete_empty_dirs if rule else True)

        self.delete_target_combo = QComboBox()
        self.delete_target_combo.addItem("删除目录内容", "contents")
        self.delete_target_combo.addItem("删除整个目录", "directory")
        target_index = self.delete_target_combo.findData(rule.delete_target if rule else "contents")
        self.delete_target_combo.setCurrentIndex(target_index if target_index >= 0 else 0)

        self.delete_mode_combo = QComboBox()
        self.delete_mode_combo.addItem("移至回收站", "recycle_bin")
        self.delete_mode_combo.addItem("永久删除", "permanent")
        mode_index = self.delete_mode_combo.findData(rule.delete_mode if rule else "recycle_bin")
        self.delete_mode_combo.setCurrentIndex(mode_index if mode_index >= 0 else 0)

        self.require_admin_check = QCheckBox("需要管理员权限")
        self.require_admin_check.setChecked(rule.require_admin if rule else False)

        self.description_edit = QPlainTextEdit()
        self.description_edit.setPlainText(rule.description if rule else DEFAULT_DESCRIPTION)
        self.impact_edit = QPlainTextEdit()
        self.impact_edit.setPlainText(rule.impact if rule else DEFAULT_IMPACT)
        self.recommendation_edit = QPlainTextEdit()
        self.recommendation_edit.setPlainText(rule.recommendation if rule else DEFAULT_RECOMMENDATION)

        self._set_text_edit_heights()

        form = QFormLayout()
        form.addRow("规则名称", self.name_edit)
        form.addRow("分类", self.category_edit)
        form.addRow("风险等级", self.risk_combo)
        form.addRow("清理路径", self.paths_edit)
        form.addRow("是否启用", self.enabled_check)
        form.addRow("是否递归", self.recursive_check)
        form.addRow("匹配规则", self.patterns_edit)
        form.addRow("排除规则", self.exclude_patterns_edit)
        form.addRow("只清理多少天以前", self.older_than_spin)
        form.addRow("删除空目录", self.delete_empty_dirs_check)
        form.addRow("删除目标", self.delete_target_combo)
        form.addRow("删除方式", self.delete_mode_combo)
        form.addRow("管理员权限", self.require_admin_check)
        form.addRow("描述", self.description_edit)
        form.addRow("影响", self.impact_edit)
        form.addRow("建议", self.recommendation_edit)

        self.button_box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)

        form_container = QWidget()
        form_container.setLayout(form)

        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll_area.setWidget(form_container)

        layout = QVBoxLayout(self)
        layout.addWidget(scroll_area, 1)
        layout.addWidget(self.button_box)

    def _set_text_edit_heights(self) -> None:
        for widget, height in [
            (self.paths_edit, 76),
            (self.patterns_edit, 76),
            (self.exclude_patterns_edit, 58),
            (self.description_edit, 62),
            (self.impact_edit, 62),
            (self.recommendation_edit, 62),
        ]:
            widget.setMinimumHeight(height)
            widget.setMaximumHeight(height + 30)

    def accept(self) -> None:
        try:
            rule = self._build_rule()
        except ValueError as exc:
            QMessageBox.warning(self, "输入不完整", str(exc))
            return

        missing_paths: list[str] = []
        for path in rule.paths:
            ok, reason = validate_clean_path(path)
            if ok:
                continue
            if "不存在" in reason:
                missing_paths.append(path)
                continue
            QMessageBox.warning(self, "路径不安全", f"{path}\n{reason}")
            return

        if missing_paths:
            answer = QMessageBox.question(
                self,
                "路径当前不存在",
                "以下路径当前不存在，扫描时会自动跳过，是否继续？\n\n" + "\n".join(missing_paths),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return

        self.result_rule = rule
        super().accept()

    def _build_rule(self) -> CleanRule:
        name = self.name_edit.text().strip()
        if not name:
            raise ValueError("规则名称不能为空。")

        category = self.category_edit.text().strip() or "自定义规则"
        risk_level = self.risk_combo.currentText().strip()
        if not risk_level:
            raise ValueError("风险等级不能为空。")

        paths = self._split_lines(self.paths_edit.toPlainText())
        if not paths:
            raise ValueError("清理路径不能为空。")

        patterns = self._split_lines(self.patterns_edit.toPlainText()) or ["*"]
        exclude_patterns = self._split_lines(self.exclude_patterns_edit.toPlainText()) or ["*.lock"]
        delete_target = self.delete_target_combo.currentData() or "contents"
        delete_mode = self.delete_mode_combo.currentData() or "recycle_bin"
        if delete_target in {"contents", "directory"}:
            patterns = ["*"]

        rule_id = self.original_rule.id if self.original_rule else generate_custom_rule_id(self.existing_ids)
        return CleanRule(
            id=rule_id,
            name=name,
            category=category,
            enabled=self.enabled_check.isChecked(),
            risk_level=risk_level,  # type: ignore[arg-type]
            paths=paths,
            recursive=self.recursive_check.isChecked(),
            patterns=patterns,
            exclude_patterns=exclude_patterns,
            older_than_days=self.older_than_spin.value(),
            delete_empty_dirs=self.delete_empty_dirs_check.isChecked(),
            delete_target=delete_target,  # type: ignore[arg-type]
            delete_mode=delete_mode,  # type: ignore[arg-type]
            require_admin=self.require_admin_check.isChecked(),
            description=self.description_edit.toPlainText().strip() or DEFAULT_DESCRIPTION,
            impact=self.impact_edit.toPlainText().strip() or DEFAULT_IMPACT,
            recommendation=self.recommendation_edit.toPlainText().strip() or DEFAULT_RECOMMENDATION,
            source="user",
            updated_at=current_timestamp(),
        )

    @staticmethod
    def _split_lines(text: str) -> list[str]:
        return [line.strip() for line in text.splitlines() if line.strip()]
