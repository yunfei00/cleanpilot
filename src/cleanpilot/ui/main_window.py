from __future__ import annotations

from loguru import logger
from PySide6.QtCore import QThread
from PySide6.QtWidgets import (
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QWidget,
)

from cleanpilot.core.models import CleanSummary, ScanRuleResult, ScanSummary, delete_mode_label
from cleanpilot.core.rule_loader import load_all_rules
from cleanpilot.core.size_utils import format_bytes
from cleanpilot.storage.history_repository import HistoryRepository
from cleanpilot.storage.migration_history_repository import MigrationHistoryRepository
from cleanpilot.ui.cache_migration_page import CacheMigrationPage
from cleanpilot.ui.custom_rule_page import CustomRulePage
from cleanpilot.ui.dashboard_page import DashboardPage
from cleanpilot.ui.history_page import HistoryPage
from cleanpilot.ui.rules_page import RulesPage
from cleanpilot.ui.scan_result_page import ScanResultPage
from cleanpilot.workers.clean_worker import CleanWorker
from cleanpilot.workers.scan_worker import ScanWorker


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("CleanPilot - Windows 磁盘清理助手")
        self.resize(1280, 800)

        self.rules = load_all_rules()
        self.repository = HistoryRepository()
        self.migration_repository = MigrationHistoryRepository()
        self.last_scan_summary: ScanSummary | None = None
        self._thread: QThread | None = None
        self._worker = None

        self.nav = QListWidget()
        self.nav.setObjectName("Navigation")
        self.nav.setFixedWidth(180)
        for title in ["首页概览", "清理规则", "扫描结果", "自定义规则", "缓存迁移", "清理历史"]:
            self.nav.addItem(QListWidgetItem(title))

        self.stack = QStackedWidget()
        self.dashboard_page = DashboardPage()
        self.rules_page = RulesPage(self.rules)
        self.scan_result_page = ScanResultPage()
        self.custom_rule_page = CustomRulePage(self.rules)
        self.cache_migration_page = CacheMigrationPage(self.migration_repository)
        self.history_page = HistoryPage(self.repository)

        self.stack.addWidget(self.dashboard_page)
        self.stack.addWidget(self.rules_page)
        self.stack.addWidget(self.scan_result_page)
        self.stack.addWidget(self.custom_rule_page)
        self.stack.addWidget(self.cache_migration_page)
        self.stack.addWidget(self.history_page)

        central = QWidget()
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.nav)
        layout.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow(0)

        self.dashboard_page.scan_requested.connect(self.start_scan)
        self.dashboard_page.clean_requested.connect(self.start_clean)
        self.dashboard_page.scan_cancel_requested.connect(self.cancel_scan)
        self.dashboard_page.migration_requested.connect(lambda: self.nav.setCurrentRow(4))
        self.rules_page.rules_changed.connect(self._on_rules_changed)
        self.rules_page.user_rules_saved.connect(self.refresh_all_rule_views)
        self.custom_rule_page.rules_saved.connect(self.reload_rules)
        self.custom_rule_page.reload_requested.connect(self.reload_rules)

        self.refresh_all_rule_views()
        self.statusBar().showMessage("就绪")

    def reload_rules(self) -> None:
        try:
            self.rules = load_all_rules()
        except Exception as exc:
            logger.exception("重新加载规则失败")
            QMessageBox.critical(self, "规则加载失败", f"重新加载规则失败：{exc}")
            return
        self.refresh_all_rule_views()
        self.dashboard_page.append_log("规则配置已重新加载")

    def refresh_all_rule_views(self) -> None:
        self.rules_page.set_rules(self.rules)
        self.custom_rule_page.set_rules(self.rules)
        self.dashboard_page.update_rules(self.rules)

    def _on_rules_changed(self) -> None:
        self.dashboard_page.update_rules(self.rules)
        self.custom_rule_page.reload()
        self.dashboard_page.append_log("规则启用状态已更新")

    def start_scan(self) -> None:
        if self._thread is not None:
            return
        self.statusBar().showMessage("正在扫描")
        self.dashboard_page.reset_scan_stats()
        self.dashboard_page.set_running(True, allow_cancel=True)
        self.dashboard_page.append_log("准备开始扫描")
        self._thread = QThread()
        self._worker = ScanWorker(self.rules)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progress_changed.connect(self.dashboard_page.set_scan_progress)
        self._worker.message_changed.connect(self.dashboard_page.append_log)
        self._worker.finished.connect(self._on_scan_finished)
        self._worker.failed.connect(self._on_worker_failed)
        self._worker.finished.connect(self._thread.quit)
        self._worker.failed.connect(self._thread.quit)
        self._thread.finished.connect(self._cleanup_thread)
        self._thread.start()

    def cancel_scan(self) -> None:
        if isinstance(self._worker, ScanWorker):
            self.dashboard_page.append_log("已请求取消扫描")
            self.statusBar().showMessage("正在取消扫描")
            self.dashboard_page.cancel_scan_button.setEnabled(False)
            self._worker.cancel()

    def _on_scan_finished(self, summary: ScanSummary) -> None:
        self.last_scan_summary = summary
        self.dashboard_page.update_scan_summary(summary)
        self.scan_result_page.set_scan_summary(summary)
        if summary.status == "cancelled":
            self.dashboard_page.append_log(f"扫描已取消：已发现 {summary.total_files} 个文件")
            self.statusBar().showMessage("扫描已取消")
        else:
            self.dashboard_page.append_log(f"扫描完成：{summary.total_files} 个文件")
            self.statusBar().showMessage("扫描完成")
        self.stack.setCurrentWidget(self.scan_result_page)
        self.nav.setCurrentRow(2)

    def start_clean(self) -> None:
        if self._thread is not None:
            return
        if self.last_scan_summary is None:
            QMessageBox.information(self, "需要先扫描", "请先执行扫描并确认扫描结果。")
            return
        if self.last_scan_summary.total_files == 0:
            QMessageBox.information(self, "没有可清理文件", "最近一次扫描没有发现可清理文件。")
            return

        risky_rules = [
            result
            for result in self.last_scan_summary.rule_results
            if result.file_count > 0 and result.risk_level in {"medium", "high", "danger"}
        ]
        if risky_rules:
            names = "、".join(result.rule_name for result in risky_rules)
            answer = QMessageBox.warning(
                self,
                "确认清理风险规则",
                f"本次扫描包含中风险或更高风险规则：{names}\n将只删除到回收站，是否继续？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return

        if not self._confirm_directory_deletions(self.last_scan_summary):
            return

        self.statusBar().showMessage("正在清理")
        self.dashboard_page.set_scan_progress(0)
        self.dashboard_page.progress_bar.setFormat("清理进度：%p%")
        self.dashboard_page.set_running(True, allow_cancel=False)
        self.dashboard_page.append_log("准备开始清理")
        self._thread = QThread()
        self._worker = CleanWorker(self.last_scan_summary)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progress_changed.connect(self.dashboard_page.set_scan_progress)
        self._worker.message_changed.connect(self.dashboard_page.append_log)
        self._worker.finished.connect(self._on_clean_finished)
        self._worker.failed.connect(self._on_worker_failed)
        self._worker.finished.connect(self._thread.quit)
        self._worker.failed.connect(self._thread.quit)
        self._thread.finished.connect(self._cleanup_thread)
        self._thread.start()

    def _on_clean_finished(self, summary: CleanSummary) -> None:
        self.repository.save_clean_summary(summary)
        self.history_page.refresh()
        self.dashboard_page.update_clean_summary(summary)
        self.dashboard_page.append_log(
            f"清理完成：成功 {summary.deleted_files}，失败 {summary.failed_files}"
        )
        self.statusBar().showMessage("清理完成")
        self.dashboard_page.progress_bar.setFormat("扫描进度：%p%")
        self.last_scan_summary = None
        self.stack.setCurrentWidget(self.history_page)
        self.nav.setCurrentRow(5)

    def _on_worker_failed(self, message: str) -> None:
        self.dashboard_page.append_log(f"任务失败：{message}")
        self.statusBar().showMessage("任务失败")
        self.dashboard_page.progress_bar.setFormat("扫描进度：%p%")
        QMessageBox.critical(self, "任务失败", message)

    def _confirm_directory_deletions(self, summary: ScanSummary) -> bool:
        directory_rules = [result for result in summary.rule_results if result.delete_target == "directory"]
        if not directory_rules:
            return True

        lines = ["以下规则将删除整个目录："]
        has_permanent = False
        for result in directory_rules:
            has_permanent = has_permanent or result.delete_mode == "permanent"
            targets = result.targets or self._fallback_targets_for_confirmation(result)
            for target in targets:
                path = getattr(target, "path", None) or target["path"]
                size = getattr(target, "size", None)
                if size is None:
                    size = target["size"]
                file_count = getattr(target, "file_count", None)
                if file_count is None:
                    file_count = target["file_count"]
                lines.extend(
                    [
                        "",
                        f"规则：{result.rule_name}",
                        f"路径：{path}",
                        f"大小：{format_bytes(int(size))}",
                        f"文件数量：{file_count}",
                        f"是否进入回收站：{'否' if result.delete_mode == 'permanent' else '是'}（{delete_mode_label(result.delete_mode)}）",
                    ]
                )

        if has_permanent:
            lines.extend(["", "永久删除不会进入回收站，删除后不可直接恢复。"])
        lines.append("")
        lines.append("确认继续清理吗？")

        answer = QMessageBox.warning(
            self,
            "确认目录级清理",
            "\n".join(lines),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        return answer == QMessageBox.Yes

    @staticmethod
    def _fallback_targets_for_confirmation(result: ScanRuleResult) -> list[dict[str, object]]:
        return [
            {
                "path": path,
                "size": result.total_bytes,
                "file_count": result.file_count,
            }
            for path in result.root_paths
        ]

    def _cleanup_thread(self) -> None:
        self.dashboard_page.set_running(False)
        if self._worker is not None:
            self._worker.deleteLater()
        if self._thread is not None:
            self._thread.deleteLater()
        self._worker = None
        self._thread = None
