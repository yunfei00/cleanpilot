from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path
from typing import Callable

from loguru import logger

from cleanpilot.core.junction_utils import create_junction, is_junction, remove_junction
from cleanpilot.core.migration_models import MigrationPlan, MigrationResult, MigrationRule
from cleanpilot.core.migration_safety import validate_migration_paths
from cleanpilot.core.path_utils import expand_env_vars
from cleanpilot.core.size_utils import format_bytes


class CacheMigrator:
    def build_plan(self, rule: MigrationRule) -> MigrationPlan:
        source = Path(expand_env_vars(rule.source_path)).expanduser().resolve(strict=False)
        target = (Path(expand_env_vars(rule.target_base_dir)).expanduser() / rule.target_subdir).resolve(strict=False)
        source_exists = source.exists()
        target_exists = target.exists()
        source_is_junction = is_junction(source)
        warnings: list[str] = []
        errors: list[str] = []
        file_count = 0
        total_size = 0

        is_valid, safety_warnings, safety_errors = validate_migration_paths(str(source), str(target))
        warnings.extend(safety_warnings)
        errors.extend(safety_errors)

        if not source_exists:
            warnings.append("源路径当前不存在，无法迁移。")
        elif source_is_junction:
            warnings.append("源路径已经是 Junction，可能已经迁移过。")
        elif source.is_dir():
            file_count, total_size = self._measure_directory(source)
        else:
            errors.append("源路径必须是目录，第一版不迁移单个文件。")

        can_migrate = bool(is_valid and source_exists and not source_is_junction and not errors)
        return MigrationPlan(
            rule_id=rule.id,
            rule_name=rule.name,
            source_path=rule.source_path,
            source_resolved=str(source),
            target_path=str(target),
            target_resolved=str(target),
            source_exists=source_exists,
            target_exists=target_exists,
            source_size_bytes=total_size,
            file_count=file_count,
            is_source_junction=source_is_junction,
            can_migrate=can_migrate,
            warnings=warnings,
            errors=errors,
        )

    def migrate(
        self,
        rule: MigrationRule,
        cancel_checker: Callable[[], bool] | None = None,
    ) -> MigrationResult:
        started_at = self._now()
        plan = self.build_plan(rule)
        if not plan.can_migrate:
            status = "blocked" if plan.errors or plan.is_source_junction else "failed"
            return self._result(plan, status, "迁移条件不满足。", started_at, plan.errors)

        source = Path(plan.source_resolved)
        target = Path(plan.target_resolved)
        moved_files = plan.file_count
        moved_bytes = plan.source_size_bytes

        try:
            if cancel_checker and cancel_checker():
                return self._result(plan, "failed", "迁移已取消。", started_at, ["迁移已取消"])
            if target.exists() and any(target.iterdir()):
                return self._result(
                    plan,
                    "failed",
                    "目标路径已存在且非空，请更换目标路径或手动处理。",
                    started_at,
                    ["目标路径已存在且非空"],
                )
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                target.rmdir()

            shutil.move(str(source), str(target))
            try:
                create_junction(source, target)
            except Exception as exc:
                rollback_ok = self._rollback_after_junction_failure(source, target)
                status = "rolled_back" if rollback_ok else "failed"
                message = f"创建 Junction 失败：{exc}。"
                message += " 已回滚到原路径。" if rollback_ok else " 自动回滚失败，请手动检查源路径和目标路径。"
                return self._result(plan, status, message, started_at, [str(exc)])

            return self._result(
                plan,
                "success",
                f"迁移成功，已移动 {moved_files} 个文件，约 {format_bytes(moved_bytes)}。",
                started_at,
                [],
                moved_files,
                moved_bytes,
            )
        except Exception as exc:
            logger.exception("缓存迁移失败")
            return self._result(plan, "failed", f"迁移失败：{exc}", started_at, [str(exc)])

    def rollback(self, plan: MigrationPlan) -> MigrationResult:
        started_at = self._now()
        source = Path(plan.source_resolved)
        target = Path(plan.target_resolved)
        try:
            if not is_junction(source):
                return self._result(plan, "failed", "源路径不是 Junction，无法恢复。", started_at, ["源路径不是 Junction"])
            if not target.exists():
                return self._result(plan, "failed", "目标路径不存在，无法恢复。", started_at, ["目标路径不存在"])
            remove_junction(source)
            shutil.move(str(target), str(source))
            file_count, total_size = self._measure_directory(source) if source.exists() else (0, 0)
            return self._result(plan, "success", "恢复成功，缓存已移回原路径。", started_at, [], file_count, total_size)
        except Exception as exc:
            logger.exception("缓存迁移恢复失败")
            return self._result(plan, "failed", f"恢复失败：{exc}", started_at, [str(exc)])

    def _rollback_after_junction_failure(self, source: Path, target: Path) -> bool:
        try:
            if source.exists():
                return False
            if not target.exists():
                return False
            shutil.move(str(target), str(source))
            return True
        except Exception:
            logger.exception("创建 Junction 失败后的自动回滚失败")
            return False

    @staticmethod
    def _measure_directory(path: Path) -> tuple[int, int]:
        file_count = 0
        total_size = 0
        for file_path in path.rglob("*"):
            try:
                if file_path.is_file():
                    file_count += 1
                    total_size += file_path.stat().st_size
            except OSError:
                continue
        return file_count, total_size

    @staticmethod
    def _now() -> str:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def _result(
        self,
        plan: MigrationPlan,
        status: str,
        message: str,
        started_at: str,
        errors: list[str],
        moved_files: int = 0,
        moved_bytes: int = 0,
    ) -> MigrationResult:
        return MigrationResult(
            rule_id=plan.rule_id,
            rule_name=plan.rule_name,
            source_path=plan.source_resolved,
            target_path=plan.target_resolved,
            status=status,
            message=message,
            moved_files=moved_files,
            moved_bytes=moved_bytes,
            started_at=started_at,
            finished_at=self._now(),
            errors=errors,
        )
