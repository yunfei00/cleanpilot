from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QGridLayout,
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

from cleanpilot.core.migration_models import MigrationPlan, MigrationResult, MigrationRule
from cleanpilot.core.migration_rule_loader import load_migration_rules, save_migration_rules
from cleanpilot.core.path_utils import expand_env_vars
from cleanpilot.core.size_utils import format_bytes
from cleanpilot.storage.migration_history_repository import MigrationHistoryRepository
from cleanpilot.ui.widgets.risk_badge import risk_label
from cleanpilot.workers.migration_worker import MigrationWorker


class CacheMigrationPage(QWidget):
    navigate_requested = Signal()

    def __init__(self, repository: MigrationHistoryRepository, parent=None) -> None:
        super().__init__(parent)
        self.repository = repository
        self.rules: list[MigrationRule] = load_migration_rules()
        self.plans: dict[str, MigrationPlan] = {}
        self._thread: QThread | None = None
        self._worker: MigrationWorker | None = None

        self.notice_label = QLabel(
            "缓存迁移会将源缓存目录移动到目标磁盘，并在原位置创建 Junction。迁移前请关闭相关软件。"
            "该功能适合迁移缓存目录，不适合迁移系统目录、软件安装目录、用户主目录。"
        )
        self.notice_label.setWordWrap(True)
        self.notice_label.setObjectName("NoticeLabel")

        self.target_root_edit = QLineEdit(r"D:\CleanPilotCache")
        self.choose_button = QPushButton("选择目录")
        target_layout = QHBoxLayout()
        target_layout.addWidget(QLabel("目标根目录"))
        target_layout.addWidget(self.target_root_edit, 1)
        target_layout.addWidget(self.choose_button)

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(["启用", "名称", "分类", "风险等级", "源路径", "目标路径", "状态", "大小"])
        self._configure_table()

        self.check_selected_button = QPushButton("检查选中规则")
        self.check_all_button = QPushButton("检查全部启用规则")
        self.migrate_button = QPushButton("迁移选中规则")
        self.rollback_button = QPushButton("恢复选中规则")
        self.refresh_button = QPushButton("刷新")

        button_layout = QHBoxLayout()
        for button in [
            self.check_selected_button,
            self.check_all_button,
            self.migrate_button,
            self.rollback_button,
            self.refresh_button,
        ]:
            button_layout.addWidget(button)
        button_layout.addStretch(1)

        self.detail_text = QTextEdit()
        self.detail_text.setReadOnly(True)
        self.log_output = QTextEdit()
        self.log_output.setReadOnly(True)
        self.log_output.setMinimumHeight(120)

        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(12, 0, 0, 0)
        right_layout.addWidget(QLabel("迁移详情"))
        right_layout.addWidget(self.detail_text, 2)
        right_layout.addWidget(QLabel("迁移日志"))
        right_layout.addWidget(self.log_output, 1)

        splitter = QSplitter()
        splitter.addWidget(self.table)
        splitter.addWidget(right_panel)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        layout.addWidget(self.notice_label)
        layout.addLayout(target_layout)
        layout.addLayout(button_layout)
        layout.addWidget(splitter, 1)

        self.choose_button.clicked.connect(self.choose_target_root)
        self.target_root_edit.textChanged.connect(self.refresh_table)
        self.check_selected_button.clicked.connect(self.check_selected)
        self.check_all_button.clicked.connect(self.check_all_enabled)
        self.migrate_button.clicked.connect(self.migrate_selected)
        self.rollback_button.clicked.connect(self.rollback_selected)
        self.refresh_button.clicked.connect(self.reload_rules)
        self.table.itemSelectionChanged.connect(self.refresh_detail)

        self.refresh_table()

    def choose_target_root(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择缓存迁移目标根目录", self.target_root_edit.text())
        if path:
            self.target_root_edit.setText(path)

    def reload_rules(self) -> None:
        self.rules = load_migration_rules()
        self.plans.clear()
        self.refresh_table()
        self.append_log("迁移规则已刷新")

    def refresh_table(self) -> None:
        selected_id = self.selected_rule().id if self.selected_rule() else None
        self.table.setRowCount(len(self.rules))
        for row, rule in enumerate(self.rules):
            plan = self.plans.get(rule.id)
            status = self._status_text(rule, plan)
            size = format_bytes(plan.source_size_bytes) if plan else ""
            target_path = str(self._rule_with_target_root(rule).target_base_dir)
            full_target = str(Path(expand_env_vars(target_path)) / rule.target_subdir)

            self.table.setItem(row, 0, self._item("是" if rule.enabled else "否", align_center=True))
            self.table.setItem(row, 1, self._item(rule.name))
            self.table.setItem(row, 2, self._item(rule.category))
            self.table.setItem(row, 3, self._item(risk_label(rule.risk_level), align_center=True))
            self.table.setItem(row, 4, self._item(rule.source_path))
            self.table.setItem(row, 5, self._item(full_target))
            self.table.setItem(row, 6, self._item(status, align_center=True))
            self.table.setItem(row, 7, self._item(size, align_center=True))
        self._apply_column_widths()

        if self.rules:
            selected_row = next((index for index, rule in enumerate(self.rules) if rule.id == selected_id), 0)
            self.table.selectRow(selected_row)
        else:
            self.detail_text.setPlainText("暂无迁移规则。")

    def check_selected(self) -> None:
        rule = self.selected_rule()
        if rule is None:
            QMessageBox.information(self, "需要选择规则", "请先选择一条迁移规则。")
            return
        self._start_worker("check_one", rule=self._rule_with_target_root(rule))

    def check_all_enabled(self) -> None:
        rules = [self._rule_with_target_root(rule) for rule in self.rules if rule.enabled]
        if not rules:
            QMessageBox.information(self, "没有启用规则", "当前没有启用的迁移规则。")
            return
        self._start_worker("check_all", rules=rules)

    def migrate_selected(self) -> None:
        rule = self.selected_rule()
        if rule is None:
            QMessageBox.information(self, "需要选择规则", "请先选择一条迁移规则。")
            return
        rule = self._rule_with_target_root(rule)
        plan = self.plans.get(rule.id)
        if plan is None:
            QMessageBox.information(self, "需要先检查", "请先检查选中规则，确认迁移计划。")
            return
        if plan.errors or not plan.can_migrate:
            QMessageBox.warning(self, "无法迁移", "该规则当前存在错误，不能迁移。\n\n" + "\n".join(plan.errors))
            return
        if rule.risk_level in {"high", "danger"}:
            answer = QMessageBox.warning(
                self,
                "高风险迁移确认",
                "该规则风险等级较高。请确认已经关闭相关软件，且只迁移缓存目录。是否继续？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return
        answer = QMessageBox.question(
            self,
            "确认缓存迁移",
            "请确认已经关闭相关软件，例如浏览器、VS Code、Cursor、终端等。\n"
            "迁移过程会移动缓存目录，并在原位置创建 Junction。\n\n是否继续？",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self._start_worker("migrate_one", rule=rule)

    def rollback_selected(self) -> None:
        rule = self.selected_rule()
        if rule is None:
            QMessageBox.information(self, "需要选择规则", "请先选择一条迁移规则。")
            return
        rule = self._rule_with_target_root(rule)
        plan = self.plans.get(rule.id)
        if plan is None:
            from cleanpilot.core.cache_migrator import CacheMigrator

            plan = CacheMigrator().build_plan(rule)
            self.plans[rule.id] = plan
        answer = QMessageBox.warning(
            self,
            "确认恢复",
            "恢复会删除原路径 Junction，并将目标目录移回原路径。请确认相关软件已关闭。是否继续？",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self._start_worker("rollback_one", plan=plan)

    def _start_worker(
        self,
        task_type: str,
        rules: list[MigrationRule] | None = None,
        rule: MigrationRule | None = None,
        plan: MigrationPlan | None = None,
    ) -> None:
        if self._thread is not None:
            return
        self.set_running(True)
        self._thread = QThread()
        self._worker = MigrationWorker(task_type, rules=rules, rule=rule, plan=plan)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.message_changed.connect(self.append_log)
        self._worker.finished.connect(self._on_worker_finished)
        self._worker.failed.connect(self._on_worker_failed)
        self._worker.finished.connect(self._thread.quit)
        self._worker.failed.connect(self._thread.quit)
        self._thread.finished.connect(self._cleanup_worker)
        self._thread.start()

    def _on_worker_finished(self, payload: object) -> None:
        if isinstance(payload, list):
            for plan in payload:
                if isinstance(plan, MigrationPlan):
                    self.plans[plan.rule_id] = plan
            self.append_log(f"已完成 {len(payload)} 条迁移规则检查")
        elif isinstance(payload, MigrationPlan):
            self.plans[payload.rule_id] = payload
            self.append_log(f"检查完成：{payload.rule_name}")
        elif isinstance(payload, MigrationResult):
            self.repository.save_migration_result(payload)
            self.append_log(f"{payload.rule_name}: {payload.status} - {payload.message}")
            matching_rule = next((rule for rule in self.rules if rule.id == payload.rule_id), None)
            if matching_rule is not None:
                matching_rule.status = payload.status
                save_migration_rules(self.rules)
                from cleanpilot.core.cache_migrator import CacheMigrator

                self.plans[payload.rule_id] = CacheMigrator().build_plan(self._rule_with_target_root(matching_rule))
        self.refresh_table()
        self.refresh_detail()

    def _on_worker_failed(self, message: str) -> None:
        self.append_log(f"迁移任务失败：{message}")
        QMessageBox.critical(self, "迁移任务失败", message)

    def _cleanup_worker(self) -> None:
        self.set_running(False)
        if self._worker is not None:
            self._worker.deleteLater()
        if self._thread is not None:
            self._thread.deleteLater()
        self._worker = None
        self._thread = None

    def set_running(self, running: bool) -> None:
        for button in [
            self.check_selected_button,
            self.check_all_button,
            self.migrate_button,
            self.rollback_button,
            self.refresh_button,
            self.choose_button,
        ]:
            button.setEnabled(not running)

    def selected_rule(self) -> MigrationRule | None:
        selected = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not selected:
            return None
        row = selected[0].row()
        if not 0 <= row < len(self.rules):
            return None
        return self.rules[row]

    def refresh_detail(self) -> None:
        rule = self.selected_rule()
        if rule is None:
            self.detail_text.clear()
            return
        plan = self.plans.get(rule.id)
        target_rule = self._rule_with_target_root(rule)
        target = str(Path(expand_env_vars(target_rule.target_base_dir)) / target_rule.target_subdir)
        lines = [
            f"规则名称：{rule.name}",
            f"源路径：{rule.source_path}",
            f"目标路径：{target}",
            f"风险等级：{risk_label(rule.risk_level)}",
            f"状态：{self._status_text(rule, plan)}",
        ]
        if plan is not None:
            lines.extend(
                [
                    f"文件数量：{plan.file_count}",
                    f"占用空间：{format_bytes(plan.source_size_bytes)}",
                    "",
                    "Warnings:",
                    *(plan.warnings or ["无"]),
                    "",
                    "Errors:",
                    *(plan.errors or ["无"]),
                ]
            )
        lines.extend(
            [
                "",
                f"描述：{rule.description}",
                "",
                f"影响：{rule.impact}",
                "",
                f"建议：{rule.recommendation}",
            ]
        )
        self.detail_text.setPlainText("\n".join(lines))

    def append_log(self, message: str) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_output.append(f"[{timestamp}] {message}")

    def _rule_with_target_root(self, rule: MigrationRule) -> MigrationRule:
        return rule.model_copy(update={"target_base_dir": self.target_root_edit.text().strip() or rule.target_base_dir})

    @staticmethod
    def _status_text(rule: MigrationRule, plan: MigrationPlan | None) -> str:
        if plan is None:
            return rule.status or "not_checked"
        if plan.is_source_junction:
            return "already_migrated"
        if not plan.source_exists:
            return "source_missing"
        if plan.can_migrate:
            return "ready"
        return "blocked"

    @staticmethod
    def _item(text: str, align_center: bool = False) -> QTableWidgetItem:
        item = QTableWidgetItem(text)
        item.setToolTip(text)
        if align_center:
            item.setTextAlignment(Qt.AlignCenter)
        return item

    def _configure_table(self) -> None:
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.verticalHeader().setVisible(False)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self._apply_column_widths()

    def _apply_column_widths(self) -> None:
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(0, 56)
        self.table.setColumnWidth(1, 150)
        self.table.setColumnWidth(2, 110)
        self.table.setColumnWidth(3, 78)
        self.table.setColumnWidth(6, 100)
        self.table.setColumnWidth(7, 90)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
