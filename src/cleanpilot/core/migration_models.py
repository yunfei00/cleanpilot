from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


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


class MigrationRule(BaseModel):
    id: str
    name: str
    category: str
    enabled: bool = True
    source_path: str
    target_base_dir: str
    target_subdir: str
    risk_level: RiskLevel
    description: str
    impact: str
    recommendation: str
    require_admin: bool = False
    status: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class MigrationPlan(BaseModel):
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

