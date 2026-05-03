from __future__ import annotations

from typing import Literal

CacheMigrationStrategy = Literal["env", "command", "junction", "detect_only"]

CacheRuleStatus = Literal[
    "not_checked",
    "source_missing",
    "ready",
    "migrated",
    "target_exists",
    "failed",
    "detect_only",
]

STATUS_LABELS: dict[str, str] = {
    "not_checked": "未检查",
    "source_missing": "源不存在",
    "ready": "可迁移",
    "migrated": "已迁移",
    "target_exists": "目标已存在",
    "failed": "失败",
    "detect_only": "仅检测",
    "blocked": "受阻",
    "already_migrated": "已迁移",
    "rolled_back": "已回滚",
    "success": "成功",
}

STRATEGY_LABELS: dict[str, str] = {
    "env": "环境变量",
    "command": "命令配置",
    "junction": "目录联接",
    "detect_only": "仅检测",
}


def status_display(status: str | None) -> str:
    if not status:
        return STATUS_LABELS["not_checked"]
    return STATUS_LABELS.get(status, status)


def strategy_display(strategy: str) -> str:
    return STRATEGY_LABELS.get(strategy, strategy)
