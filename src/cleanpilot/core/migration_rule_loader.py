from __future__ import annotations

from pathlib import Path

import yaml
from loguru import logger
from pydantic import ValidationError

from cleanpilot.core.migration_models import MigrationRule
from cleanpilot.core.path_utils import project_root


DEFAULT_CONFIG_DIR = project_root() / "config"
DEFAULT_RULES_YAML = """rules:
  - id: migrate_pip_cache
    name: pip 缓存迁移
    category: 开发工具缓存
    enabled: true
    source_path: "%LOCALAPPDATA%\\\\pip\\\\Cache"
    target_base_dir: "D:\\\\CleanPilotCache"
    target_subdir: "pip\\\\Cache"
    risk_level: low
    description: "将 Python pip 下载缓存从 C 盘迁移到其他磁盘。"
    impact: "不影响已经安装的 Python 包。后续 pip 下载缓存会写入新磁盘。"
    recommendation: "适合 Python 开发者，推荐迁移。"
    require_admin: false
"""


class MigrationRuleLoader:
    def __init__(self, config_dir: Path | None = None) -> None:
        self.config_dir = config_dir or DEFAULT_CONFIG_DIR
        self.rules_path = self.config_dir / "migration_rules.yaml"

    def load_migration_rules(self) -> list[MigrationRule]:
        self._ensure_rules_file()
        try:
            raw = yaml.safe_load(self.rules_path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as exc:
            logger.error("迁移规则 YAML 解析失败 {}: {}", self.rules_path, exc)
            return []
        except OSError as exc:
            logger.error("读取迁移规则失败 {}: {}", self.rules_path, exc)
            return []

        items = raw.get("rules", []) if isinstance(raw, dict) else []
        if not isinstance(items, list):
            logger.error("迁移规则文件格式错误，rules 必须是列表: {}", self.rules_path)
            return []

        rules: list[MigrationRule] = []
        for item in items:
            if not isinstance(item, dict):
                logger.warning("跳过格式错误的迁移规则项: {}", item)
                continue
            try:
                rules.append(MigrationRule.model_validate(item))
            except ValidationError as exc:
                logger.error("迁移规则校验失败 {}: {}", item.get("id", "<unknown>"), exc)
        return rules

    def save_migration_rules(self, rules: list[MigrationRule]) -> None:
        self.config_dir.mkdir(parents=True, exist_ok=True)
        payload = {"rules": [MigrationRule.model_validate(rule.model_dump()).model_dump(mode="json") for rule in rules]}
        self.rules_path.write_text(
            yaml.safe_dump(payload, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )

    def _ensure_rules_file(self) -> None:
        self.config_dir.mkdir(parents=True, exist_ok=True)
        if not self.rules_path.exists():
            template_path = DEFAULT_CONFIG_DIR / "migration_rules.yaml"
            if template_path.exists() and template_path.resolve(strict=False) != self.rules_path.resolve(strict=False):
                self.rules_path.write_text(template_path.read_text(encoding="utf-8"), encoding="utf-8")
            else:
                self.rules_path.write_text(DEFAULT_RULES_YAML, encoding="utf-8")


def load_migration_rules(config_dir: Path | None = None) -> list[MigrationRule]:
    return MigrationRuleLoader(config_dir).load_migration_rules()


def save_migration_rules(rules: list[MigrationRule], config_dir: Path | None = None) -> None:
    MigrationRuleLoader(config_dir).save_migration_rules(rules)
