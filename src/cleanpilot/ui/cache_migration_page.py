from __future__ import annotations

from pathlib import Path
from datetime import datetime

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from cleanpilot.core.cache_migration_types import status_display, strategy_display
from cleanpilot.core.migration_models import CacheMigrationCheckResult, CacheMigrationRule, MigrationResult
from cleanpilot.core.migration_rule_loader import load_migration_rules, save_migration_rules
from cleanpilot.core.path_utils import expand_env_vars
from cleanpilot.core.size_utils import format_bytes
from cleanpilot.services.cache_migration_service import CacheMigrationService
from cleanpilot.storage.migration_history_repository import MigrationHistoryRepository
from cleanpilot.storage.migration_records_repository import MigrationRecordsRepository
from cleanpilot.ui.widgets.risk_badge import risk_label
from cleanpilot.workers.migration_worker import MigrationWorker, NpmCacheWorker


class CacheMigrationPage(QWidget):
    navigate_requested = Signal()

    def __init__(self, repository: MigrationHistoryRepository, parent=None) -> None:
        super().__init__(parent)
        self.repository = repository
        self.records_repo = MigrationRecordsRepository()
        self._service = CacheMigrationService(self.records_repo)
        self.rules: list[CacheMigrationRule] = load_migration_rules()
        self._check_results: dict[str, CacheMigrationCheckResult] = {}
        self._last_ops: dict[str, str] = {}
        self._populating_table = False
        self._thread: QThread | None = None
        self._worker: MigrationWorker | None = None
        self._npm_thread: QThread | None = None
        self._npm_worker: NpmCacheWorker | None = None
        self._npm_available = False

        self.notice_label = QLabel(
            "缓存迁移支持环境变量、命令配置与目录联接等方式。迁移前请关闭相关软件。"
            "不会默认删除源目录；Junction 模式会先备份再联接。浏览器缓存规则默认仅检测。"
        )
        self.notice_label.setWordWrap(True)
        self.notice_label.setObjectName("NoticeLabel")

        self.npm_group = self._build_npm_group()

        self.target_root_edit = QLineEdit(r"D:\CleanPilotCache")
        self.choose_button = QPushButton("选择目录")
        target_layout = QHBoxLayout()
        target_layout.addWidget(QLabel("目标根目录"))
        target_layout.addWidget(self.target_root_edit, 1)
        target_layout.addWidget(self.choose_button)

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            ["启用", "名称", "分类", "风险", "源大小", "状态", "迁移方式", "上次操作"]
        )
        self._configure_table()

        self.check_selected_button = QPushButton("检查选中规则")
        self.check_enabled_button = QPushButton("检查已启用规则")
        self.migrate_button = QPushButton("迁移选中规则")
        self.restore_button = QPushButton("恢复选中规则")
        self.refresh_button = QPushButton("刷新")

        button_layout = QHBoxLayout()
        for button in [
            self.check_selected_button,
            self.check_enabled_button,
            self.migrate_button,
            self.restore_button,
            self.refresh_button,
        ]:
            button_layout.addWidget(button)
        button_layout.addStretch(1)

        self.detail_name = QLabel("—")
        self.detail_strategy = QLabel("—")
        self.detail_source = QLabel("—")
        self.detail_target = QLabel("—")
        self.detail_size = QLabel("—")
        self.detail_status = QLabel("—")
        self.detail_risk = QLabel("—")
        self.detail_description = QLabel("—")
        self.detail_impact = QLabel("—")
        self.detail_suggestion = QLabel("—")
        self.detail_check_result = QLabel("—")
        for lab in (
            self.detail_description,
            self.detail_impact,
            self.detail_suggestion,
            self.detail_check_result,
            self.detail_source,
            self.detail_target,
        ):
            lab.setWordWrap(True)
            lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        form = QFormLayout()
        form.addRow("规则名称：", self.detail_name)
        form.addRow("推荐方式：", self.detail_strategy)
        form.addRow("源路径：", self.detail_source)
        form.addRow("目标路径：", self.detail_target)
        form.addRow("当前大小：", self.detail_size)
        form.addRow("状态：", self.detail_status)
        form.addRow("风险等级：", self.detail_risk)
        form.addRow("描述：", self.detail_description)
        form.addRow("影响：", self.detail_impact)
        form.addRow("建议：", self.detail_suggestion)
        form.addRow("执行前检查结果：", self.detail_check_result)

        detail_inner = QWidget()
        detail_inner.setLayout(form)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(detail_inner)

        self.open_source_btn = QPushButton("打开源目录")
        self.open_target_btn = QPushButton("打开目标目录")
        self.view_records_btn = QPushButton("查看迁移记录")
        self.delete_backup_btn = QPushButton("删除迁移备份")
        detail_buttons = QHBoxLayout()
        for b in (self.open_source_btn, self.open_target_btn, self.view_records_btn, self.delete_backup_btn):
            detail_buttons.addWidget(b)
        detail_buttons.addStretch(1)

        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(12, 0, 0, 0)
        detail_group = QGroupBox("规则详情")
        dg_layout = QVBoxLayout(detail_group)
        dg_layout.addWidget(scroll)
        dg_layout.addLayout(detail_buttons)
        right_layout.addWidget(detail_group, 2)

        self.log_output = QTextEdit()
        self.log_output.setReadOnly(True)
        self.log_output.setMinimumHeight(140)
        log_group = QGroupBox("迁移日志")
        lg_layout = QVBoxLayout(log_group)
        lg_layout.addWidget(self.log_output)
        right_layout.addWidget(log_group, 1)

        splitter = QSplitter()
        splitter.addWidget(self.table)
        splitter.addWidget(right_panel)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        layout.addWidget(self.npm_group)
        layout.addWidget(self.notice_label)
        layout.addLayout(target_layout)
        layout.addLayout(button_layout)
        layout.addWidget(splitter, 1)

        self.choose_button.clicked.connect(self.choose_target_root)
        self.target_root_edit.textChanged.connect(self._on_target_root_changed)
        self.check_selected_button.clicked.connect(self.check_selected)
        self.check_enabled_button.clicked.connect(self.check_enabled_rules)
        self.migrate_button.clicked.connect(self.migrate_selected)
        self.restore_button.clicked.connect(self.restore_selected)
        self.refresh_button.clicked.connect(self.reload_rules)
        self.table.itemSelectionChanged.connect(self.refresh_detail)
        self.open_source_btn.clicked.connect(self.open_source_dir)
        self.open_target_btn.clicked.connect(self.open_target_dir)
        self.view_records_btn.clicked.connect(self.view_rule_records)
        self.delete_backup_btn.clicked.connect(self.delete_migration_backup_clicked)

        self.refresh_table()
        QTimer.singleShot(0, self.detect_npm_cache)

    def _build_npm_group(self) -> QGroupBox:
        group = QGroupBox("npm 缓存路径")
        layout = QVBoxLayout(group)

        desc = QLabel(
            "npm 缓存用于保存 npm install / npx 下载过的包文件。删除后不会影响 Node.js、npm 或项目源码，"
            "但下次安装依赖会重新下载。建议将缓存路径配置到非 C 盘。"
        )
        desc.setWordWrap(True)
        layout.addWidget(desc)

        self.npm_current_label = QLabel("—")
        self.npm_current_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.npm_target_edit = QLineEdit(r"D:\DevCache\npm-cache")
        self.npm_status_label = QLabel("尚未检测")
        self.npm_status_label.setWordWrap(True)
        self.npm_old_dirs_text = QTextEdit()
        self.npm_old_dirs_text.setReadOnly(True)
        self.npm_old_dirs_text.setMaximumHeight(84)
        self.npm_old_dirs_text.setPlaceholderText("旧 npm-cache 目录列表")

        form = QFormLayout()
        form.addRow("当前 npm 缓存路径：", self.npm_current_label)
        form.addRow("推荐新路径：", QLabel(r"D:\DevCache\npm-cache"))
        form.addRow("目标路径：", self.npm_target_edit)
        form.addRow("状态信息：", self.npm_status_label)
        form.addRow("旧缓存目录：", self.npm_old_dirs_text)
        layout.addLayout(form)

        self.npm_detect_btn = QPushButton("检测当前配置")
        self.npm_choose_btn = QPushButton("选择目标路径")
        self.npm_apply_btn = QPushButton("应用配置")
        self.npm_verify_btn = QPushButton("验证配置")
        self.npm_clean_old_btn = QPushButton("清理旧缓存")
        self.npm_open_target_btn = QPushButton("打开目标目录")

        buttons = QHBoxLayout()
        for btn in (
            self.npm_detect_btn,
            self.npm_choose_btn,
            self.npm_apply_btn,
            self.npm_verify_btn,
            self.npm_clean_old_btn,
            self.npm_open_target_btn,
        ):
            buttons.addWidget(btn)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        self.npm_detect_btn.clicked.connect(self.detect_npm_cache)
        self.npm_choose_btn.clicked.connect(self.choose_npm_target)
        self.npm_apply_btn.clicked.connect(self.apply_npm_config)
        self.npm_verify_btn.clicked.connect(self.verify_npm_config)
        self.npm_clean_old_btn.clicked.connect(self.clean_old_npm_cache)
        self.npm_open_target_btn.clicked.connect(self.open_npm_target)
        return group

    def npm_target_path(self) -> str:
        return self.npm_target_edit.text().strip()

    def detect_npm_cache(self) -> None:
        self._start_npm_worker("npm_detect")

    def choose_npm_target(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择 npm cache 目标目录", self.npm_target_path())
        if path:
            self.npm_target_edit.setText(path)

    def apply_npm_config(self) -> None:
        target = self.npm_target_path()
        if not target:
            QMessageBox.information(self, "目标路径为空", "请先填写 npm cache 目标路径。")
            return
        if Path(target).drive.casefold() == "c:":
            answer = QMessageBox.warning(
                self,
                "目标仍在 C 盘",
                "不建议继续放在 C 盘。是否仍要应用该路径？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return
        self._start_npm_worker("npm_apply", target)

    def verify_npm_config(self) -> None:
        target = self.npm_target_path()
        if not target:
            QMessageBox.information(self, "目标路径为空", "请先填写 npm cache 目标路径。")
            return
        self._start_npm_worker("npm_verify", target)

    def clean_old_npm_cache(self) -> None:
        existing = [p for p in self._service.get_default_old_npm_cache_paths() if p.exists()]
        if not existing:
            QMessageBox.information(self, "无需清理", "旧缓存目录不存在，无需清理。")
            self._set_npm_status("旧缓存目录不存在，无需清理。", ok=True)
            return
        answer = QMessageBox.warning(
            self,
            "确认清理旧 npm-cache",
            "将清理以下存在的旧 npm-cache 目录（当前 npm cache 或目标路径会自动跳过）：\n\n"
            + "\n".join(str(p) for p in existing)
            + "\n\n不会删除 nodejs 安装目录、npm 全局命令目录或项目 node_modules。是否继续？",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self._start_npm_worker("npm_clean_old", self.npm_target_path())

    def open_npm_target(self) -> None:
        target = self.npm_target_path()
        if not target:
            return
        ok, err = self._service.open_target_path(target)
        if not ok:
            QMessageBox.warning(self, "无法打开", err or "打开失败。")

    def _start_npm_worker(self, task_type: str, target_path: str = "") -> None:
        if self._npm_thread is not None:
            return
        self._set_npm_running(True)
        self._npm_thread = QThread()
        self._npm_worker = NpmCacheWorker(task_type, target_path)
        self._npm_worker.moveToThread(self._npm_thread)
        self._npm_thread.started.connect(self._npm_worker.run)
        self._npm_worker.message_changed.connect(self.append_log)
        self._npm_worker.finished.connect(self._on_npm_worker_finished)
        self._npm_worker.failed.connect(self._on_npm_worker_failed)
        self._npm_worker.finished.connect(self._npm_thread.quit)
        self._npm_worker.failed.connect(self._npm_thread.quit)
        self._npm_thread.finished.connect(self._cleanup_npm_worker)
        self._npm_thread.start()

    def _on_npm_worker_finished(self, payload: object) -> None:
        if not isinstance(payload, dict):
            return
        task = str(payload.get("task", ""))
        if task == "npm_detect":
            self._npm_available = bool(payload.get("npm_available"))
            current = str(payload.get("current_path") or "未设置")
            self.npm_current_label.setText(current)
            self._render_old_npm_paths(payload.get("old_paths", []))
            if self._npm_available:
                self._set_npm_status(f"检测完成：当前 npm cache 为 {current}", ok=True)
            else:
                self._set_npm_status("未检测到 npm，可使用 .npmrc 备用配置方式。", ok=False)
        elif task == "npm_apply":
            ok = bool(payload.get("ok"))
            msg = str(payload.get("message") or "")
            self._set_npm_status(msg, ok=ok)
            if ok:
                target_text = str(payload.get("target_path") or self.npm_target_path())
                if payload.get("npmrc_fallback"):
                    self.npm_current_label.setText(f".npmrc 配置：{target_text}")
                else:
                    self.npm_current_label.setText(target_text)
        elif task == "npm_verify":
            ok = bool(payload.get("ok"))
            msg = str(payload.get("message") or "")
            self._set_npm_status(msg, ok=ok)
            if payload.get("current_path"):
                self.npm_current_label.setText(str(payload["current_path"]))
        elif task == "npm_clean_old":
            ok = bool(payload.get("ok"))
            msg = str(payload.get("message") or "")
            self._set_npm_status(msg, ok=ok)
            self._render_old_npm_paths(payload.get("old_paths", []))
        if payload.get("message"):
            self.append_log(str(payload["message"]))

    def _on_npm_worker_failed(self, message: str) -> None:
        self._set_npm_status(f"任务异常：{message}", ok=False)
        QMessageBox.critical(self, "npm 缓存任务失败", message)

    def _cleanup_npm_worker(self) -> None:
        self._set_npm_running(False)
        if self._npm_worker is not None:
            self._npm_worker.deleteLater()
        if self._npm_thread is not None:
            self._npm_thread.deleteLater()
        self._npm_worker = None
        self._npm_thread = None

    def _set_npm_running(self, running: bool) -> None:
        for button in (
            self.npm_detect_btn,
            self.npm_choose_btn,
            self.npm_apply_btn,
            self.npm_verify_btn,
            self.npm_clean_old_btn,
            self.npm_open_target_btn,
        ):
            button.setEnabled(not running)

    def _set_npm_status(self, text: str, ok: bool | None = None) -> None:
        self.npm_status_label.setText(text)
        if ok is True:
            self.npm_status_label.setStyleSheet("color: #2e7d32; font-weight: 600;")
        elif ok is False:
            self.npm_status_label.setStyleSheet("color: #c62828; font-weight: 600;")
        else:
            self.npm_status_label.setStyleSheet("")

    def _render_old_npm_paths(self, raw_items: object) -> None:
        lines: list[str] = []
        if isinstance(raw_items, list):
            for item in raw_items:
                if isinstance(item, dict):
                    path = item.get("path", "")
                    exists = "存在" if item.get("exists") else "不存在"
                    lines.append(f"{path} - {exists}")
        if not lines:
            lines = [f"{p} - {'存在' if p.exists() else '不存在'}" for p in self._service.get_default_old_npm_cache_paths()]
        self.npm_old_dirs_text.setPlainText("\n".join(lines))

    def _on_target_root_changed(self, _text: str) -> None:
        self._check_results.clear()
        self.refresh_table()

    def choose_target_root(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择缓存迁移目标根目录", self.target_root_edit.text())
        if path:
            self.target_root_edit.setText(path)

    def target_root(self) -> str:
        return self.target_root_edit.text().strip()

    def reload_rules(self) -> None:
        self.rules = load_migration_rules()
        self._check_results.clear()
        self.refresh_table()
        self.append_log("迁移规则与记录已刷新")

    def refresh_table(self) -> None:
        selected_id = self.selected_rule().rule_id if self.selected_rule() else None
        self._populating_table = True
        self.table.setRowCount(len(self.rules))
        for row, rule in enumerate(self.rules):
            chk = QCheckBox()
            chk.setChecked(rule.enabled)
            chk.stateChanged.connect(lambda _s, r=row: self._on_enabled_toggled(r))
            chk.clicked.connect(lambda _c=False, r=row: self.table.selectRow(r))
            self.table.setCellWidget(row, 0, chk)

            self.table.setItem(row, 1, self._item(rule.name))
            self.table.setItem(row, 2, self._item(rule.category))
            self.table.setItem(row, 3, self._item(risk_label(rule.risk_level), align_center=True))

            cr = self._check_results.get(rule.rule_id)
            if cr is not None and cr.source_exists:
                size_text = format_bytes(cr.source_size_bytes)
            else:
                size_text = "—"

            self.table.setItem(row, 4, self._item(size_text, align_center=True))
            self.table.setItem(row, 5, self._item(self._table_status_text(rule, cr), align_center=True))
            self.table.setItem(row, 6, self._item(strategy_display(rule.strategy), align_center=True))
            self.table.setItem(row, 7, self._item(self._last_ops.get(rule.rule_id, ""), align_center=True))

        self._populating_table = False
        self._apply_column_widths()

        if self.rules:
            idx = next((i for i, r in enumerate(self.rules) if r.rule_id == selected_id), 0)
            self.table.selectRow(idx)
        else:
            self._clear_detail()

    def _on_enabled_toggled(self, row: int) -> None:
        if self._populating_table:
            return
        w = self.table.cellWidget(row, 0)
        if not isinstance(w, QCheckBox) or row < 0 or row >= len(self.rules):
            return
        self.rules[row].enabled = w.isChecked()
        save_migration_rules(self.rules)
        self.append_log(f"已{'启用' if self.rules[row].enabled else '禁用'}规则：{self.rules[row].name}")

    def _table_status_text(self, rule: CacheMigrationRule, cr: CacheMigrationCheckResult | None) -> str:
        if self.records_repo.find_active(rule.rule_id):
            return status_display("migrated")
        if cr is not None:
            return status_display(cr.status)
        return status_display("not_checked")

    def check_selected(self) -> None:
        rule = self.selected_rule()
        if rule is None:
            QMessageBox.information(self, "需要选择规则", "请先选择一条迁移规则。")
            return
        self._start_worker("check_one", rule=rule)

    def check_enabled_rules(self) -> None:
        rules = [r for r in self.rules if r.enabled]
        if not rules:
            QMessageBox.information(self, "没有启用规则", "当前没有启用的迁移规则。")
            return
        self._start_worker("check_all", rules=rules)

    def migrate_selected(self) -> None:
        rule = self.selected_rule()
        if rule is None:
            QMessageBox.information(self, "需要选择规则", "请先选择一条迁移规则。")
            return
        cr = self._check_results.get(rule.rule_id)
        if cr is None:
            QMessageBox.information(self, "需要先检查", "请先执行「检查选中规则」或「检查已启用规则」。")
            return
        if rule.strategy == "detect_only":
            QMessageBox.information(self, "不可迁移", "该规则为「仅检测」策略，不允许迁移。")
            return
        if not cr.can_migrate:
            QMessageBox.warning(
                self,
                "无法迁移",
                "该规则当前检查结果不允许迁移。\n\n" + "\n".join(cr.errors + cr.warnings),
            )
            return
        if rule.risk_level in {"高风险", "危险", "high", "danger"}:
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
            "请确认已经关闭相关软件。\n迁移将复制数据到目标并按策略完成配置。\n\n是否继续？",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self._start_worker("migrate_one", rule=rule)

    def restore_selected(self) -> None:
        rule = self.selected_rule()
        if rule is None:
            QMessageBox.information(self, "需要选择规则", "请先选择一条迁移规则。")
            return
        answer = QMessageBox.warning(
            self,
            "确认恢复",
            "恢复将撤销迁移配置（环境变量 / 命令 / Junction），必要时从备份还原目录。\n请确认相关软件已关闭。是否继续？",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self._start_worker("restore_one", rule=rule)

    def open_source_dir(self) -> None:
        rule = self.selected_rule()
        if rule is None:
            return
        path = Path(expand_env_vars(rule.source_path_template)).expanduser()
        ok, err = self._service.open_source_path(str(path))
        if not ok:
            QMessageBox.warning(self, "无法打开", err or "路径不存在。")

    def open_target_dir(self) -> None:
        rule = self.selected_rule()
        if rule is None:
            return
        _, target = self._service.resolve_paths(rule, self.target_root())
        ok, err = self._service.open_target_path(str(target))
        if not ok:
            QMessageBox.warning(self, "无法打开", err or "打开失败。")

    def view_rule_records(self) -> None:
        rule = self.selected_rule()
        if rule is None:
            return
        text = self._service.list_records_for_rule(rule.rule_id)
        box = QMessageBox(self)
        box.setWindowTitle(f"迁移记录 - {rule.name}")
        box.setText(text)
        box.setIcon(QMessageBox.Information)
        box.exec()

    def delete_migration_backup_clicked(self) -> None:
        rule = self.selected_rule()
        if rule is None:
            return
        rec = self.records_repo.find_active(rule.rule_id)
        if not rec or not rec.backup_path:
            QMessageBox.information(self, "无备份", "当前规则没有 Junction 备份可删除。")
            return
        a = QMessageBox.question(
            self,
            "确认删除备份",
            f"将永久删除备份目录：\n{rec.backup_path}\n\n此操作不可撤销。是否继续？",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if a != QMessageBox.Yes:
            return
        b = QMessageBox.warning(
            self,
            "再次确认",
            "请再次确认：备份删除后无法通过本工具从该备份自动恢复。\n是否删除？",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if b != QMessageBox.Yes:
            return
        ok, msg = self._service.delete_migration_backup(rule)
        self.append_log(msg)
        if ok:
            QMessageBox.information(self, "完成", msg)
        else:
            QMessageBox.warning(self, "失败", msg)
        self.refresh_table()
        self.refresh_detail()

    def _start_worker(
        self,
        task_type: str,
        rules: list[CacheMigrationRule] | None = None,
        rule: CacheMigrationRule | None = None,
    ) -> None:
        if self._thread is not None:
            return
        self.set_running(True)
        self._thread = QThread()
        self._worker = MigrationWorker(task_type, self.target_root(), rules=rules, rule=rule)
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
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if isinstance(payload, list):
            for item in payload:
                if isinstance(item, CacheMigrationCheckResult):
                    self._check_results[item.rule_id] = item
                    self._last_ops[item.rule_id] = ts
            self.append_log(f"已完成 {len(payload)} 条规则检查")
        elif isinstance(payload, CacheMigrationCheckResult):
            self._check_results[payload.rule_id] = payload
            self._last_ops[payload.rule_id] = ts
            self.append_log(f"检查完成：{payload.rule_name}")
        elif isinstance(payload, MigrationResult):
            self.repository.save_migration_result(payload)
            self.append_log(f"{payload.rule_name}: {status_display(payload.status)} - {payload.message}")
            if payload.status == "success":
                rule = next((r for r in self.rules if r.rule_id == payload.rule_id), None)
                if rule is not None:
                    self._check_results[payload.rule_id] = self._service.check_rule(rule, self.target_root())
            else:
                self.append_log(f"错误详情：{'；'.join(payload.errors)}" if payload.errors else "")
        self.refresh_table()
        self.refresh_detail()

    def _on_worker_failed(self, message: str) -> None:
        self.append_log(f"任务异常：{message}")
        QMessageBox.critical(self, "任务失败", message)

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
            self.check_enabled_button,
            self.migrate_button,
            self.restore_button,
            self.refresh_button,
            self.choose_button,
        ]:
            button.setEnabled(not running)

    def selected_rule(self) -> CacheMigrationRule | None:
        selected = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not selected:
            return None
        row = selected[0].row()
        if not 0 <= row < len(self.rules):
            return None
        return self.rules[row]

    def _clear_detail(self) -> None:
        for lab in (
            self.detail_name,
            self.detail_strategy,
            self.detail_source,
            self.detail_target,
            self.detail_size,
            self.detail_status,
            self.detail_risk,
            self.detail_description,
            self.detail_impact,
            self.detail_suggestion,
            self.detail_check_result,
        ):
            lab.setText("—")

    def refresh_detail(self) -> None:
        rule = self.selected_rule()
        if rule is None:
            self._clear_detail()
            return
        cr = self._check_results.get(rule.rule_id)
        _, target = self._service.resolve_paths(rule, self.target_root())
        source = Path(expand_env_vars(rule.source_path_template)).expanduser()

        self.detail_name.setText(rule.name)
        self.detail_strategy.setText(strategy_display(rule.strategy))
        self.detail_source.setText(str(source))
        self.detail_target.setText(str(target))
        self.detail_risk.setText(risk_label(rule.risk_level))

        if cr:
            self.detail_size.setText(format_bytes(cr.source_size_bytes) if cr.source_exists else "—")
            self.detail_status.setText(self._table_status_text(rule, cr))
            lines: list[str] = []
            lines.extend(cr.messages)
            if cr.warnings:
                lines.append("提示：")
                lines.extend(f"· {w}" for w in cr.warnings)
            if cr.errors:
                lines.append("问题：")
                lines.extend(f"· {e}" for e in cr.errors)
            self.detail_check_result.setText("\n".join(lines) if lines else "（暂无）")
        else:
            self.detail_size.setText("—")
            self.detail_status.setText(self._table_status_text(rule, None))
            self.detail_check_result.setText("（请先执行检查）")

        self.detail_description.setText(rule.description or "—")
        self.detail_impact.setText(rule.impact or "—")
        self.detail_suggestion.setText(rule.suggestion or "—")

    def append_log(self, message: str) -> None:
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.log_output.append(f"[{timestamp}] {message}")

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
        self.table.setColumnWidth(0, 52)
        self.table.setColumnWidth(1, 140)
        self.table.setColumnWidth(2, 100)
        self.table.setColumnWidth(3, 72)
        self.table.setColumnWidth(4, 88)
        self.table.setColumnWidth(5, 88)
        self.table.setColumnWidth(6, 88)
        header.setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)
