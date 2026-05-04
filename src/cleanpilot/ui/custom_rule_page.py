from __future__ import annotations

from loguru import logger
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from cleanpilot.core.models import CleanRule, delete_mode_label, delete_target_label
from cleanpilot.core.rule_loader import RuleLoader, save_user_rules
from cleanpilot.core.rule_utils import current_timestamp, generate_custom_rule_id
from cleanpilot.ui.rule_edit_dialog import RuleEditDialog
from cleanpilot.ui.widgets.risk_badge import risk_label


def create_center_checkbox(checked: bool) -> QWidget:
    wrapper = QWidget()
    layout = QHBoxLayout(wrapper)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

    checkbox = QCheckBox()
    checkbox.setChecked(checked)
    checkbox.setObjectName("tableCheckBox")
    layout.addWidget(checkbox)
    return wrapper


def table_item(text: str, tooltip: str | None = None, align: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignLeft) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setToolTip(tooltip if tooltip is not None else text)
    item.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
    return item


class CustomRulePage(QWidget):
    rules_changed = Signal()
    rules_saved = Signal()
    reload_requested = Signal()

    def __init__(self, rules: list[CleanRule], parent=None) -> None:
        super().__init__(parent)
        self.rules = rules
        self.display_rules: list[CleanRule] = []
        self.builtin_ids = {rule.id for rule in RuleLoader().load_builtin_rules()}

        self.add_button = QPushButton("新增规则")
        self.edit_button = QPushButton("编辑规则")
        self.delete_button = QPushButton("删除规则")
        self.refresh_button = QPushButton("刷新")
        self.save_button = QPushButton("保存")
        self.template_button = QPushButton("添加 Python 项目缓存模板")

        button_layout = QHBoxLayout()
        for button in [
            self.add_button,
            self.edit_button,
            self.delete_button,
            self.refresh_button,
            self.save_button,
            self.template_button,
        ]:
            button_layout.addWidget(button)
        button_layout.addStretch(1)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索规则名称、分类、路径、描述")
        self.category_filter = QComboBox()
        self.risk_filter = QComboBox()
        self.risk_filter.addItem("全部风险", "")
        for level in ["low", "medium", "high", "danger"]:
            self.risk_filter.addItem(risk_label(level), level)

        filter_layout = QHBoxLayout()
        filter_layout.addWidget(QLabel("搜索"))
        filter_layout.addWidget(self.search_edit, 2)
        filter_layout.addWidget(QLabel("分类"))
        filter_layout.addWidget(self.category_filter, 1)
        filter_layout.addWidget(QLabel("风险"))
        filter_layout.addWidget(self.risk_filter, 1)

        self.table = QTableWidget(0, 9)
        self.table.setHorizontalHeaderLabels(
            ["启用", "规则名称", "分类", "风险等级", "删除目标", "删除方式", "路径", "是否递归", "修改时间"]
        )
        self._configure_table()

        self.detail_text = QTextEdit()
        self.detail_text.setReadOnly(True)

        splitter = QSplitter()
        splitter.setOrientation(Qt.Orientation.Vertical)
        splitter.addWidget(self.table)
        splitter.addWidget(self.detail_text)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        layout.addLayout(button_layout)
        layout.addLayout(filter_layout)
        layout.addWidget(splitter, 1)

        self.add_button.clicked.connect(self.add_rule)
        self.edit_button.clicked.connect(self.edit_rule)
        self.delete_button.clicked.connect(self.delete_rule)
        self.refresh_button.clicked.connect(self.reload_requested.emit)
        self.save_button.clicked.connect(lambda: self._save_rules(show_success=True))
        self.template_button.clicked.connect(self.add_python_template)
        self.search_edit.textChanged.connect(self.reload)
        self.category_filter.currentIndexChanged.connect(self.reload)
        self.risk_filter.currentIndexChanged.connect(self.reload)
        self.table.itemSelectionChanged.connect(self._show_selected_rule)

        self._refresh_category_filter()
        self.reload()

    def set_rules(self, rules: list[CleanRule]) -> None:
        self.rules = rules
        self._refresh_category_filter()
        self.reload()

    def reload(self) -> None:
        selected_id = self._selected_rule().id if self._selected_rule() else None
        self.display_rules = [
            rule for rule in self.rules if rule.source == "user" and self._passes_filters(rule)
        ]
        self.table.setRowCount(len(self.display_rules))
        for row, rule in enumerate(self.display_rules):
            checkbox_wrapper = create_center_checkbox(rule.enabled)
            checkbox = checkbox_wrapper.findChild(QCheckBox)
            if checkbox is not None:
                checkbox.toggled.connect(lambda checked, rule_id=rule.id: self._on_enabled_toggled(rule_id, checked))
            self.table.setCellWidget(row, 0, checkbox_wrapper)

            paths = "; ".join(rule.paths)
            self.table.setItem(row, 1, table_item(rule.name))
            self.table.setItem(row, 2, table_item(rule.category))
            self.table.setItem(row, 3, table_item(risk_label(rule.risk_level), align=Qt.AlignmentFlag.AlignCenter))
            self.table.setItem(row, 4, table_item(delete_target_label(rule.delete_target), align=Qt.AlignmentFlag.AlignCenter))
            self.table.setItem(row, 5, table_item(delete_mode_label(rule.delete_mode), align=Qt.AlignmentFlag.AlignCenter))
            self.table.setItem(row, 6, table_item(paths))
            self.table.setItem(row, 7, table_item("是" if rule.recursive else "否", align=Qt.AlignmentFlag.AlignCenter))
            self.table.setItem(row, 8, table_item(rule.updated_at or ""))
        self._apply_column_widths()

        if self.display_rules:
            selected_row = next((index for index, rule in enumerate(self.display_rules) if rule.id == selected_id), 0)
            self.table.selectRow(selected_row)
        else:
            self.detail_text.setPlainText("暂无符合筛选条件的自定义规则。")

    def add_rule(self) -> None:
        dialog = RuleEditDialog(existing_ids={rule.id for rule in self.rules}, parent=self)
        if dialog.exec() != RuleEditDialog.Accepted or dialog.result_rule is None:
            return
        new_rules = self.rules + [dialog.result_rule]
        if self._save_ruleset(new_rules):
            self.rules = new_rules
            self.reload()
            self.rules_saved.emit()

    def edit_rule(self) -> None:
        rule = self._selected_rule()
        if rule is None:
            QMessageBox.information(self, "需要选择规则", "请先选择一条自定义规则。")
            return

        dialog = RuleEditDialog(rule=rule, existing_ids={item.id for item in self.rules}, parent=self)
        if dialog.exec() != RuleEditDialog.Accepted or dialog.result_rule is None:
            return

        updated_rule = dialog.result_rule
        new_rules = [updated_rule if item.id == rule.id else item for item in self.rules]
        if self._save_ruleset(new_rules):
            self.rules = new_rules
            self.reload()
            self.rules_saved.emit()

    def delete_rule(self) -> None:
        rule = self._selected_rule()
        if rule is None:
            QMessageBox.information(self, "需要选择规则", "请先选择一条自定义规则。")
            return

        answer = QMessageBox.question(
            self,
            "确认删除",
            "确定删除该自定义规则吗？这不会删除磁盘文件，只会删除清理规则配置。",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return

        if rule.id in self.builtin_ids:
            tombstone = rule.model_copy(update={"enabled": False, "source": "deleted", "updated_at": current_timestamp()})
            new_rules = [item for item in self.rules if item.id != rule.id] + [tombstone]
        else:
            new_rules = [item for item in self.rules if item.id != rule.id]
        if self._save_ruleset(new_rules):
            self.rules = [item for item in new_rules if item.source != "deleted"]
            self.reload()
            self.rules_saved.emit()

    def add_python_template(self) -> None:
        rule = CleanRule(
            id=generate_custom_rule_id({item.id for item in self.rules}),
            name="Python 项目缓存",
            category="开发项目缓存",
            enabled=True,
            risk_level="low",
            paths=[r"D:\code_2026"],
            recursive=True,
            patterns=["__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", "build", "dist", "*.egg-info"],
            exclude_patterns=["*.lock"],
            older_than_days=0,
            delete_empty_dirs=True,
            delete_target="contents",
            delete_mode="recycle_bin",
            require_admin=False,
            description="清理 Python 项目中的缓存、测试缓存、类型检查缓存和打包产物。",
            impact="不会影响源码，但下次运行、测试或打包时会重新生成。",
            recommendation="适合 Python 开发者定期清理。",
            source="user",
            updated_at=current_timestamp(),
        )
        new_rules = self.rules + [rule]
        if self._save_ruleset(new_rules):
            self.rules = new_rules
            self.reload()
            self.rules_saved.emit()

    def _configure_table(self) -> None:
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.verticalHeader().setVisible(False)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self._apply_column_widths()

    def _apply_column_widths(self) -> None:
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(0, 60)
        self.table.setColumnWidth(1, 220)
        self.table.setColumnWidth(2, 130)
        self.table.setColumnWidth(3, 80)
        self.table.setColumnWidth(4, 88)
        self.table.setColumnWidth(5, 88)
        self.table.setColumnWidth(7, 80)
        self.table.setColumnWidth(8, 150)
        header.setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)

    def _on_enabled_toggled(self, rule_id: str, checked: bool) -> None:
        rule = next((item for item in self.rules if item.id == rule_id), None)
        if rule is None:
            return
        previous_enabled = rule.enabled
        if previous_enabled == checked:
            return

        updated = rule.model_copy(update={"enabled": checked, "updated_at": current_timestamp()})
        new_rules = [updated if item_rule.id == rule_id else item_rule for item_rule in self.rules]
        if self._save_ruleset(new_rules):
            self.rules = new_rules
            self.reload()
            self.rules_saved.emit()
        else:
            self._set_checkbox_checked(rule_id, previous_enabled)

    def _save_rules(self, show_success: bool = False) -> None:
        if self._save_ruleset(self.rules):
            if show_success:
                QMessageBox.information(self, "保存成功", "自定义规则已保存。")
            self.rules_saved.emit()

    def _save_ruleset(self, rules: list[CleanRule]) -> bool:
        try:
            save_user_rules(rules)
        except Exception as exc:
            logger.exception("保存自定义规则失败")
            QMessageBox.critical(self, "保存失败", f"自定义规则保存失败：{exc}")
            return False
        return True

    def _selected_rule(self) -> CleanRule | None:
        if not hasattr(self, "table"):
            return None
        selected = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not selected:
            return None
        row = selected[0].row()
        if not 0 <= row < len(self.display_rules):
            return None
        return self.display_rules[row]

    def _set_checkbox_checked(self, rule_id: str, checked: bool) -> None:
        row = next((index for index, rule in enumerate(self.display_rules) if rule.id == rule_id), -1)
        if row < 0:
            return
        widget = self.table.cellWidget(row, 0)
        checkbox = widget.findChild(QCheckBox) if widget is not None else None
        if checkbox is not None:
            checkbox.blockSignals(True)
            checkbox.setChecked(checked)
            checkbox.blockSignals(False)

    def _refresh_category_filter(self) -> None:
        current = self.category_filter.currentData()
        categories = sorted({rule.category for rule in self.rules if rule.source == "user" and rule.category})
        self.category_filter.blockSignals(True)
        self.category_filter.clear()
        self.category_filter.addItem("全部分类", "")
        for category in categories:
            self.category_filter.addItem(category, category)
        index = self.category_filter.findData(current)
        self.category_filter.setCurrentIndex(index if index >= 0 else 0)
        self.category_filter.blockSignals(False)

    def _passes_filters(self, rule: CleanRule) -> bool:
        keyword = self.search_edit.text().strip().casefold()
        category = self.category_filter.currentData() or ""
        risk = self.risk_filter.currentData() or ""
        if category and rule.category != category:
            return False
        if risk and rule.risk_level != risk:
            return False
        if not keyword:
            return True
        haystack = " ".join(
            [
                rule.id,
                rule.name,
                rule.category,
                rule.risk_level,
                rule.delete_target,
                rule.delete_mode,
                " ".join(rule.paths),
                rule.description,
                rule.impact,
                rule.recommendation,
            ]
        ).casefold()
        return keyword in haystack

    def _show_selected_rule(self) -> None:
        rule = self._selected_rule()
        if rule is None:
            self.detail_text.clear()
            return
        self.detail_text.setPlainText(
            "\n".join(
                self._detail_lines(rule)
            )
        )

    def _detail_lines(self, rule: CleanRule) -> list[str]:
        lines = [
                    f"规则 ID：{rule.id}",
                    f"规则名称：{rule.name}",
                    f"分类：{rule.category}",
                    f"风险等级：{risk_label(rule.risk_level)}",
                    f"路径：{'; '.join(rule.paths)}",
                    f"删除目标：{delete_target_label(rule.delete_target)}",
                    f"删除方式：{delete_mode_label(rule.delete_mode)}",
                    f"匹配规则：{'; '.join(rule.patterns)}",
                    f"排除规则：{'; '.join(rule.exclude_patterns)}",
                    f"多少天以前：{rule.older_than_days}",
                    f"来源：{rule.source}",
                    f"修改时间：{rule.updated_at or ''}",
                    "",
                    f"描述：{rule.description}",
                    "",
                    f"影响：{rule.impact}",
                    "",
                    f"建议：{rule.recommendation}",
        ]
        if rule.delete_target == "directory":
            lines.extend(
                [
                    "",
                    "本规则将删除整个目录：",
                    *[f"- {path}" for path in rule.paths],
                    "删除后该目录本身也会消失。",
                ]
            )
        if rule.delete_mode == "permanent":
            lines.extend(["", "永久删除不会进入回收站，删除后不可直接恢复。"])
        return lines
