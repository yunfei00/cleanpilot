from __future__ import annotations

from PySide6.QtCore import QObject, Signal, Slot

from cleanpilot.core.cache_migrator import CacheMigrator
from cleanpilot.core.migration_models import MigrationPlan, MigrationRule


class MigrationWorker(QObject):
    message_changed = Signal(str)
    progress_changed = Signal(int)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        task_type: str,
        rules: list[MigrationRule] | None = None,
        rule: MigrationRule | None = None,
        plan: MigrationPlan | None = None,
    ) -> None:
        super().__init__()
        self.task_type = task_type
        self.rules = rules or []
        self.rule = rule
        self.plan = plan
        self._cancel_requested = False

    @Slot()
    def run(self) -> None:
        try:
            self.progress_changed.emit(0)
            migrator = CacheMigrator()
            if self.task_type == "check_one":
                if self.rule is None:
                    raise ValueError("缺少迁移规则")
                self.message_changed.emit(f"检查迁移规则：{self.rule.name}")
                self.finished.emit(migrator.build_plan(self.rule))
            elif self.task_type == "check_all":
                plans: list[MigrationPlan] = []
                total = max(len(self.rules), 1)
                for index, rule in enumerate(self.rules, start=1):
                    self.message_changed.emit(f"检查迁移规则：{rule.name}")
                    plans.append(migrator.build_plan(rule))
                    self.progress_changed.emit(int(index / total * 100))
                self.finished.emit(plans)
            elif self.task_type == "migrate_one":
                if self.rule is None:
                    raise ValueError("缺少迁移规则")
                self.message_changed.emit(f"开始迁移：{self.rule.name}")
                result = migrator.migrate(self.rule, cancel_checker=lambda: self._cancel_requested)
                self.finished.emit(result)
            elif self.task_type == "rollback_one":
                if self.plan is None:
                    raise ValueError("缺少迁移计划")
                self.message_changed.emit(f"开始恢复：{self.plan.rule_name}")
                result = migrator.rollback(self.plan)
                self.finished.emit(result)
            else:
                raise ValueError(f"未知迁移任务类型: {self.task_type}")
            self.progress_changed.emit(100)
        except Exception as exc:
            self.failed.emit(str(exc))

    @Slot()
    def cancel(self) -> None:
        self._cancel_requested = True
        self.message_changed.emit("正在取消迁移任务...")
