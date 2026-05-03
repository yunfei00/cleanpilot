from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


RiskLevel = Literal["low", "medium", "high", "danger"]


class CleanRule(BaseModel):
    model_config = ConfigDict(validate_assignment=True)

    id: str
    name: str
    category: str
    enabled: bool = True
    risk_level: RiskLevel
    paths: list[str] = Field(default_factory=list)
    recursive: bool = True
    patterns: list[str] = Field(default_factory=lambda: ["*"])
    exclude_patterns: list[str] = Field(default_factory=lambda: ["*.lock"])
    older_than_days: int = 0
    delete_empty_dirs: bool = True
    require_admin: bool = False
    description: str
    impact: str
    recommendation: str
    source: str = "builtin"
    updated_at: str | None = None


class ScanFileItem(BaseModel):
    rule_id: str
    rule_name: str
    risk_level: RiskLevel
    path: str
    size: int
    modified_at: datetime
    status: str = "pending"


class ScanRuleResult(BaseModel):
    rule_id: str
    rule_name: str
    risk_level: RiskLevel
    file_count: int = 0
    total_bytes: int = 0
    status: str = "pending"
    files: list[ScanFileItem] = Field(default_factory=list)
    root_paths: list[str] = Field(default_factory=list)
    delete_empty_dirs: bool = False


class ScanSummary(BaseModel):
    total_files: int = 0
    total_bytes: int = 0
    rule_results: list[ScanRuleResult] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=datetime.now)
    status: str = "completed"


class CleanFileResult(BaseModel):
    rule_id: str
    rule_name: str
    risk_level: RiskLevel
    path: str
    size: int
    status: str
    error_message: str | None = None


class CleanSummary(BaseModel):
    total_files: int = 0
    deleted_files: int = 0
    failed_files: int = 0
    total_bytes: int = 0
    deleted_bytes: int = 0
    status: str = "pending"
    started_at: datetime = Field(default_factory=datetime.now)
    finished_at: datetime | None = None
    file_results: list[CleanFileResult] = Field(default_factory=list)
