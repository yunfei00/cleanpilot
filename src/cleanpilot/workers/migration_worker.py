from __future__ import annotations

from PySide6.QtCore import QObject, Signal, Slot

from cleanpilot.core.migration_models import CacheMigrationCheckResult, CacheMigrationRule, MigrationResult
from cleanpilot.services.cache_migration_service import CacheMigrationService


class MigrationWorker(QObject):
    message_changed = Signal(str)
    progress_changed = Signal(int)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        task_type: str,
        target_root: str,
        rules: list[CacheMigrationRule] | None = None,
        rule: CacheMigrationRule | None = None,
    ) -> None:
        super().__init__()
        self.task_type = task_type
        self.target_root = target_root
        self.rules = rules or []
        self.rule = rule
        self._cancel_requested = False
        self._service = CacheMigrationService()

    @Slot()
    def run(self) -> None:
        try:
            self.progress_changed.emit(0)
            if self.task_type == "check_one":
                if self.rule is None:
                    raise ValueError("缺少迁移规则")
                self.message_changed.emit(f"检查迁移规则：{self.rule.name}")
                self.finished.emit(self._service.check_rule(self.rule, self.target_root))
            elif self.task_type == "check_all":
                results: list[CacheMigrationCheckResult] = []
                total = max(len(self.rules), 1)
                for index, rule in enumerate(self.rules, start=1):
                    self.message_changed.emit(f"检查迁移规则：{rule.name}")
                    results.append(self._service.check_rule(rule, self.target_root))
                    self.progress_changed.emit(int(index / total * 100))
                self.finished.emit(results)
            elif self.task_type == "migrate_one":
                if self.rule is None:
                    raise ValueError("缺少迁移规则")
                self.message_changed.emit(f"开始迁移：{self.rule.name}")
                if self._cancel_requested:
                    raise RuntimeError("迁移已取消")
                self.finished.emit(self._service.migrate_rule(self.rule, self.target_root))
            elif self.task_type == "restore_one":
                if self.rule is None:
                    raise ValueError("缺少迁移规则")
                self.message_changed.emit(f"开始恢复：{self.rule.name}")
                self.finished.emit(self._service.restore_rule(self.rule, self.target_root))
            else:
                raise ValueError(f"未知迁移任务类型: {self.task_type}")
            self.progress_changed.emit(100)
        except Exception as exc:
            self.failed.emit(str(exc))

    @Slot()
    def cancel(self) -> None:
        self._cancel_requested = True
        self.message_changed.emit("正在取消迁移任务...")
