from __future__ import annotations

from pathlib import Path

import yaml
from loguru import logger
from pydantic import ValidationError

from cleanpilot.core.models import CleanRule
from cleanpilot.core.path_utils import packaged_config_dir, user_config_dir as default_user_config_dir


DEFAULT_CONFIG_DIR = packaged_config_dir()


class RuleLoader:
    def __init__(
        self,
        config_dir: Path | None = None,
        *,
        builtin_config_dir: Path | None = None,
        user_config_dir: Path | None = None,
    ) -> None:
        if config_dir is not None:
            self.builtin_config_dir = config_dir
            self.user_config_dir = config_dir
        else:
            self.builtin_config_dir = builtin_config_dir or DEFAULT_CONFIG_DIR
            self.user_config_dir = user_config_dir or default_user_config_dir()

    @property
    def builtin_rules_path(self) -> Path:
        return self.builtin_config_dir / "builtin_rules.yaml"

    @property
    def user_rules_path(self) -> Path:
        return self.user_config_dir / "user_rules.yaml"

    def load_builtin_rules(self) -> list[CleanRule]:
        return self._load_rule_file(self.builtin_rules_path, source="builtin", strict=True)

    def load_user_rules(self, builtin_ids: set[str] | None = None) -> list[CleanRule]:
        self._ensure_user_rules_file()
        return self._load_rule_file(self.user_rules_path, source="user", strict=False)

    def load_all_rules(self) -> list[CleanRule]:
        builtin_rules = self.load_builtin_rules()
        builtin_ids = {rule.id for rule in builtin_rules}
        user_rules = self.load_user_rules(builtin_ids=builtin_ids)

        deleted_ids = {rule.id for rule in user_rules if rule.source == "deleted"}
        override_rules = {
            rule.id: rule
            for rule in user_rules
            if rule.source == "user" and rule.id in builtin_ids and rule.id not in deleted_ids
        }
        custom_rules = [
            rule
            for rule in user_rules
            if rule.source == "user" and rule.id not in builtin_ids
        ]

        merged_rules: list[CleanRule] = []
        for rule in builtin_rules:
            if rule.id in deleted_ids:
                continue
            merged_rules.append(override_rules.get(rule.id, rule))
        merged_rules.extend(custom_rules)
        return merged_rules

    def load_rules(self) -> list[CleanRule]:
        return self.load_all_rules()

    def save_user_rules(self, rules: list[CleanRule]) -> None:
        self.user_config_dir.mkdir(parents=True, exist_ok=True)
        existing_deleted = {
            rule.id: rule
            for rule in self.load_user_rules()
            if rule.source == "deleted"
        }

        user_rules: list[CleanRule] = []
        explicit_ids: set[str] = set()
        for rule in rules:
            if rule.source not in {"user", "deleted"}:
                continue
            explicit_ids.add(rule.id)
            user_rules.append(CleanRule.model_validate(rule.model_dump()))

        for rule_id, rule in existing_deleted.items():
            if rule_id not in explicit_ids:
                user_rules.append(rule)

        payload = {"rules": [rule.model_dump(mode="json") for rule in user_rules]}
        try:
            self.user_rules_path.write_text(
                yaml.safe_dump(payload, allow_unicode=True, sort_keys=False),
                encoding="utf-8",
            )
        except OSError:
            logger.exception("保存自定义规则失败 {}", self.user_rules_path)
            raise

        reloaded = self.load_user_rules()
        if len(reloaded) != len(user_rules):
            raise ValueError("自定义规则保存后重新加载数量不一致")

    def _ensure_user_rules_file(self) -> None:
        self.user_config_dir.mkdir(parents=True, exist_ok=True)
        if not self.user_rules_path.exists():
            self.user_rules_path.write_text("rules: []\n", encoding="utf-8")

    def _load_rule_file(self, path: Path, source: str, strict: bool) -> list[CleanRule]:
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except FileNotFoundError:
            logger.warning("规则文件不存在 {}", path)
            return []
        except yaml.YAMLError as exc:
            logger.error("规则文件解析失败 {}: {}", path, exc)
            if strict:
                raise
            return []
        except OSError as exc:
            logger.error("读取规则文件失败 {}: {}", path, exc)
            if strict:
                raise
            return []

        if not isinstance(raw, dict):
            logger.error("规则文件格式错误，根节点必须是字典 {}", path)
            return []

        items = raw.get("rules", [])
        if items is None:
            return []
        if not isinstance(items, list):
            logger.error("规则文件格式错误，rules 必须是列表 {}", path)
            return []

        rules: list[CleanRule] = []
        for item in items:
            if not isinstance(item, dict):
                logger.warning("跳过格式错误的规则项: {}", item)
                continue
            try:
                data = {**item, "source": item.get("source") or source}
                rules.append(CleanRule.model_validate(data))
            except ValidationError as exc:
                logger.error("规则校验失败 {}: {}", item.get("id", "<unknown>"), exc)
                if strict:
                    raise
        return rules


def load_builtin_rules(config_dir: Path | None = None) -> list[CleanRule]:
    return RuleLoader(config_dir).load_builtin_rules()


def load_user_rules(config_dir: Path | None = None) -> list[CleanRule]:
    return RuleLoader(config_dir).load_user_rules()


def load_all_rules(config_dir: Path | None = None) -> list[CleanRule]:
    return RuleLoader(config_dir).load_all_rules()


def load_rules(config_dir: Path | None = None) -> list[CleanRule]:
    return load_all_rules(config_dir)


def save_user_rules(rules: list[CleanRule], config_dir: Path | None = None) -> None:
    RuleLoader(config_dir).save_user_rules(rules)
