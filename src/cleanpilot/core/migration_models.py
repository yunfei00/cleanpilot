from __future__ import annotations

from typing import Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field


MigrationStatus = Literal[
    "not_checked",
    "ready",
    "source_missing",
    "already_migrated",
    "blocked",
    "migrating",
    "success",
    "failed",
    "rolled_back",
]

RiskLevel = Literal["low", "medium", "high", "danger"]


class CacheMigrationRule(BaseModel):
    """缓存迁移规则（YAML / UI 共用）。"""

    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True)

    rule_id: str = Field(validation_alias=AliasChoices("rule_id", "id"))
    name: str
    category: str
    risk_level: str = "低风险"
    enabled: bool = True
    source_path_template: str = Field(validation_alias=AliasChoices("source_path_template", "source_path"))
    target_relative_path: str = Field(validation_alias=AliasChoices("target_relative_path", "target_subdir"))
    strategy: Literal["env", "command", "junction", "detect_only"]
    env_name: str | None = None
    config_command: str | None = None
    process_names: list[str] = Field(default_factory=list)
    description: str = ""
    impact: str = ""
    suggestion: str = Field(default="", validation_alias=AliasChoices("suggestion", "recommendation"))
    target_base_dir: str | None = Field(default=None, description="YAML 中的默认目标根目录")
    require_admin: bool = False


class CacheMigrationCheckResult(BaseModel):
    rule_id: str
    rule_name: str
    status: str
    source_resolved: str
    target_resolved: str
    source_exists: bool
    target_exists: bool
    source_is_junction: bool
    source_size_bytes: int = 0
    file_count: int = 0
    target_drive_free_bytes: int = 0
    env_name: str | None = None
    current_env_value: str | None = None
    env_points_to_target: bool = False
    messages: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    can_migrate: bool = False


class CacheMigrationRecord(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    rule_id: str
    rule_name: str
    source_path: str
    target_path: str
    strategy: str
    env_name: str | None = None
    old_env_value: str | None = None
    old_npm_cache: str | None = None
    backup_path: str | None = None
    migrated_at: str
    status: Literal["active", "restored"] = "active"


class MigrationPlan(BaseModel):
    """兼容旧版 CacheMigrator / 数据库字段。"""

    rule_id: str
    rule_name: str
    source_path: str
    source_resolved: str
    target_path: str
    target_resolved: str
    source_exists: bool
    target_exists: bool
    source_size_bytes: int = 0
    file_count: int = 0
    is_source_junction: bool = False
    can_migrate: bool = False
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class MigrationResult(BaseModel):
    rule_id: str
    rule_name: str
    source_path: str
    target_path: str
    status: str
    message: str
    moved_files: int = 0
    moved_bytes: int = 0
    started_at: str
    finished_at: str
    errors: list[str] = Field(default_factory=list)
