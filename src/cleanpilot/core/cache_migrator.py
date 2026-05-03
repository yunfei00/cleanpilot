from __future__ import annotations

from typing import Callable

from cleanpilot.core.migration_models import CacheMigrationRule, MigrationPlan, MigrationResult
from cleanpilot.services.cache_migration_service import CacheMigrationService


class CacheMigrator:
    """兼容层：委托给 CacheMigrationService。"""

    def __init__(self) -> None:
        self._service = CacheMigrationService()

    def build_plan(self, rule: CacheMigrationRule, target_root: str | None = None) -> MigrationPlan:
        root = (target_root or "").strip() or (rule.target_base_dir or "")
        return self._service.check_rule_as_plan(rule, root)

    def migrate(
        self,
        rule: CacheMigrationRule,
        cancel_checker: Callable[[], bool] | None = None,
        target_root: str | None = None,
    ) -> MigrationResult:
        _ = cancel_checker
        root = (target_root or "").strip() or (rule.target_base_dir or "")
        return self._service.migrate_rule(rule, root)
