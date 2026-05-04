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
from cleanpilot.core.rule_utils import current_timestamp
from cleanpilot.ui.rule_edit_dialog import RuleEditDialog
from cleanpilot.ui.widgets.risk_badge import risk_label


SOURCE_LABELS = {
    "builtin": "内置",
    "user": "自定义",
    "deleted": "已删除",
}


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


def table_item(
    text: str,
    tooltip: str | None = None,
    align: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignLeft,
) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setToolTip(tooltip if tooltip is not None else text)
    item.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
    return item


class RulesPage(QWidget):
    rules_changed = Signal()
    user_rules_saved = Signal()

    def __init__(self, rules: list[CleanRule], parent=None) -> None:
        super().__init__(parent)
        self.rules = rules
        self.display_rules: list[CleanRule] = []
        self.builtin_ids = {rule.id for rule in RuleLoader().load_builtin_rules()}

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

        self.edit_button = QPushButton("编辑规则")
        self.delete_button = QPushButton("删除规则")
        action_layout = QHBoxLayout()
        action_layout.addWidget(self.edit_button)
        action_layout.addWidget(self.delete_button)
        action_layout.addStretch(1)

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(["启用", "名称", "分类", "风险等级", "来源", "删除目标", "删除方式", "路径"])
        self._configure_table()

        self.detail_title = QLabel("规则详情")
        self.detail_title.setObjectName("SectionTitle")
        self.detail_text = QTextEdit()
        self.detail_text.setReadOnly(True)

        detail_container = QWidget()
        detail_layout = QVBoxLayout(detail_container)
        detail_layout.setContentsMargins(12, 0, 0, 0)
        detail_layout.addWidget(self.detail_title)
        detail_layout.addWidget(self.detail_text)

        splitter = QSplitter()
        splitter.addWidget(self.table)
        splitter.addWidget(detail_container)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([760, 360])

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        layout.addLayout(filter_layout)
        layout.addLayout(action_layout)
        layout.addWidget(splitter, 1)

        self.search_edit.textChanged.connect(self.reload)
        self.category_filter.currentIndexChanged.connect(self.reload)
        self.risk_filter.currentIndexChanged.connect(self.reload)
        self.edit_button.clicked.connect(self.edit_rule)
        self.delete_button.clicked.connect(self.delete_rule)
        self.table.itemSelectionChanged.connect(self._show_selected_rule)
        self.table.doubleClicked.connect(lambda _index: self.edit_rule())
        self._refresh_category_filter()
        self.reload()

    def set_rules(self, rules: list[CleanRule]) -> None:
        self.rules = rules
        self._refresh_category_filter()
        self.reload()

    def reload(self) -> None:
        selected_id = self._selected_rule().id if self._selected_rule() else None
        self.display_rules = [rule for rule in self.rules if rule.source != "deleted" and self._passes_filters(rule)]

        self.table.setRowCount(len(self.display_rules))
        for row, rule in enumerate(self.display_rules):
            checkbox_wrapper = create_center_checkbox(rule.enabled)
            checkbox = checkbox_wrapper.findChild(QCheckBox)
            if checkbox is not None:
                checkbox.toggled.connect(lambda checked, rule_id=rule.id: self._on_enabled_toggled(rule_id, checked))
            self.table.setCellWidget(row, 0, checkbox_wrapper)

            source = SOURCE_LABELS.get(rule.source, rule.source)
            paths = "; ".join(rule.paths)
            self.table.setItem(row, 1, table_item(rule.name))
            self.table.setItem(row, 2, table_item(rule.category))
            self.table.setItem(row, 3, table_item(risk_label(rule.risk_level), align=Qt.AlignmentFlag.AlignCenter))
            self.table.setItem(row, 4, table_item(source, align=Qt.AlignmentFlag.AlignCenter))
            self.table.setItem(row, 5, table_item(delete_target_label(rule.delete_target), align=Qt.AlignmentFlag.AlignCenter))
            self.table.setItem(row, 6, table_item(delete_mode_label(rule.delete_mode), align=Qt.AlignmentFlag.AlignCenter))
            self.table.setItem(row, 7, table_item(paths))
        self._apply_column_widths()

        if self.display_rules:
            selected_row = next((index for index, rule in enumerate(self.display_rules) if rule.id == selected_id), 0)
            self.table.selectRow(selected_row)
        else:
            self.detail_title.setText("规则详情")
            self.detail_text.setPlainText("没有符合筛选条件的规则。")

    def edit_rule(self) -> None:
        rule = self._selected_rule()
        if rule is None:
            QMessageBox.information(self, "需要选择规则", "请先选择一条清理规则。")
            return

        dialog = RuleEditDialog(rule=rule, existing_ids={item.id for item in self.rules}, parent=self)
        if dialog.exec() != RuleEditDialog.Accepted or dialog.result_rule is None:
            return

        updated_rule = dialog.result_rule.model_copy(update={"source": "user", "updated_at": current_timestamp()})
        new_rules = [updated_rule if item.id == rule.id else item for item in self.rules]
        if self._save_ruleset(new_rules):
            self.rules[:] = new_rules
            self.reload()
            self.user_rules_saved.emit()
            self.rules_changed.emit()

    def delete_rule(self) -> None:
        rule = self._selected_rule()
        if rule is None:
            QMessageBox.information(self, "需要选择规则", "请先选择一条清理规则。")
            return

        if rule.id in self.builtin_ids:
            message = "确定删除这条默认规则吗？它会从当前规则列表隐藏，不会删除磁盘文件。"
            tombstone = rule.model_copy(update={"enabled": False, "source": "deleted", "updated_at": current_timestamp()})
            new_rules = [item for item in self.rules if item.id != rule.id] + [tombstone]
        else:
            message = "确定删除这条自定义规则吗？这不会删除磁盘文件，只会删除清理规则配置。"
            new_rules = [item for item in self.rules if item.id != rule.id]

        answer = QMessageBox.question(
            self,
            "确认删除规则",
            message,
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return

        if self._save_ruleset(new_rules):
            self.rules[:] = [item for item in new_rules if item.source != "deleted"]
            self.reload()
            self.user_rules_saved.emit()
            self.rules_changed.emit()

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
        self.table.setColumnWidth(0, 56)
        self.table.setColumnWidth(1, 200)
        self.table.setColumnWidth(2, 120)
        self.table.setColumnWidth(3, 76)
        self.table.setColumnWidth(4, 64)
        self.table.setColumnWidth(5, 88)
        self.table.setColumnWidth(6, 88)
        header.setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)

    def _refresh_category_filter(self) -> None:
        current = self.category_filter.currentData()
        categories = sorted({rule.category for rule in self.rules if rule.source != "deleted" and rule.category})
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
                rule.source,
                rule.delete_target,
                rule.delete_mode,
                " ".join(rule.paths),
                rule.description,
                rule.impact,
                rule.recommendation,
            ]
        ).casefold()
        return keyword in haystack

    def _on_enabled_toggled(self, rule_id: str, checked: bool) -> None:
        rule = next((item for item in self.rules if item.id == rule_id), None)
        if rule is None:
            return

        previous_enabled = rule.enabled
        if previous_enabled == checked:
            return

        updated = rule.model_copy(update={"enabled": checked, "source": "user", "updated_at": current_timestamp()})
        new_rules = [updated if item.id == rule_id else item for item in self.rules]
        if self._save_ruleset(new_rules):
            self.rules[:] = new_rules
            self.reload()
            self.user_rules_saved.emit()
            self.rules_changed.emit()
        else:
            rule.enabled = previous_enabled
            self._set_checkbox_checked(rule_id, previous_enabled)

    def _save_ruleset(self, rules: list[CleanRule]) -> bool:
        try:
            save_user_rules(rules)
        except Exception as exc:
            logger.exception("保存清理规则失败")
            QMessageBox.critical(self, "保存失败", f"清理规则保存失败：{exc}")
            return False
        return True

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

    def _show_selected_rule(self) -> None:
        rule = self._selected_rule()
        if rule is None:
            self.detail_text.clear()
            return
        self.detail_title.setText(rule.name)
        self.detail_text.setPlainText(
            "\n".join(
                [
                    f"规则 ID：{rule.id}",
                    f"规则名称：{rule.name}",
                    f"来源：{SOURCE_LABELS.get(rule.source, rule.source)}",
                    f"分类：{rule.category}",
                    f"路径：{'; '.join(rule.paths)}",
                    f"风险等级：{risk_label(rule.risk_level)}",
                    f"删除目标：{delete_target_label(rule.delete_target)}",
                    f"删除方式：{delete_mode_label(rule.delete_mode)}",
                    f"匹配规则：{'; '.join(rule.patterns)}",
                    f"排除规则：{'; '.join(rule.exclude_patterns)}",
                    f"多少天以前：{rule.older_than_days}",
                    f"修改时间：{rule.updated_at or ''}",
                    "",
                    f"描述：{rule.description}",
                    "",
                    f"影响：{rule.impact}",
                    "",
                    f"建议：{rule.recommendation}",
                ]
            )
        )
        if rule.delete_target == "directory":
            self.detail_text.append(
                "\n本规则将删除整个目录：\n"
                + "\n".join(f"- {path}" for path in rule.paths)
                + "\n删除后该目录本身也会消失。"
            )
        if rule.delete_mode == "permanent":
            self.detail_text.append("\n永久删除不会进入回收站，删除后不可直接恢复。")
