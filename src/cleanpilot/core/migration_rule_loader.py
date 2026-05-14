from __future__ import annotations

from pathlib import Path

import yaml
from loguru import logger
from pydantic import ValidationError

from cleanpilot.core.migration_models import CacheMigrationRule
from cleanpilot.core.path_utils import packaged_config_dir, user_config_dir as default_user_config_dir


DEFAULT_CONFIG_DIR = packaged_config_dir()
DEFAULT_RULES_YAML = """rules:
  - id: pip_cache
    name: pip 缓存迁移
    category: 开发工具缓存
    enabled: true
    risk_level: 低风险
    source_path_template: "%LOCALAPPDATA%\\\\pip\\\\Cache"
    target_relative_path: "pip\\\\Cache"
    strategy: env
    env_name: PIP_CACHE_DIR
    process_names: ["python.exe", "pip.exe"]
    description: "将 Python pip 下载缓存从 C 盘迁移到其他磁盘。"
    impact: "不影响已安装 Python 包，后续 pip 下载缓存写入新磁盘。"
    suggestion: "迁移前关闭使用 pip 的终端与 IDE，迁移后重新打开终端使环境变量生效。"

  - id: gradle_user_home
    name: Gradle 缓存迁移
    category: 开发工具缓存
    enabled: true
    risk_level: 中风险
    source_path_template: "%USERPROFILE%\\\\.gradle"
    target_relative_path: "Gradle\\\\.gradle"
    strategy: env
    env_name: GRADLE_USER_HOME
    process_names: ["java.exe", "gradle.exe", "gradlew.bat"]
    description: "将 Gradle 用户缓存目录迁移到其他磁盘。"
    impact: "不影响已完成构建产物，但后续构建缓存和 wrapper 会写入新磁盘。"
    suggestion: "关闭所有 Gradle/Android Studio 相关进程后再迁移。"

  - id: npm_cache
    name: npm 缓存迁移
    category: 开发工具缓存
    enabled: true
    risk_level: 中风险
    source_path_template: "%LOCALAPPDATA%\\\\npm-cache"
    target_relative_path: "npm-cache"
    strategy: command
    config_command: npm config set cache "{target_path}" --global
    process_names: ["node.exe", "npm.exe"]
    description: "将 npm 下载缓存迁移到其他磁盘。"
    impact: "不影响已安装 node_modules，后续 npm 下载缓存写入新磁盘。"
    suggestion: "确保已安装 Node.js 与 npm，并在迁移前关闭相关进程。"

  - id: vscode_cache
    name: VS Code Cache
    category: 编辑器缓存
    enabled: false
    risk_level: 中风险
    source_path_template: "%APPDATA%\\\\Code\\\\Cache"
    target_relative_path: "vscode\\\\Cache"
    strategy: junction
    process_names: ["Code.exe"]
    description: "将 VS Code Cache 目录从 C 盘迁移到其他磁盘。"
    impact: "可能影响首次打开速度，迁移前须关闭 VS Code。"
    suggestion: "默认关闭，确认无其他 Code 实例后再启用。"

  - id: vscode_cached_data
    name: VS Code CachedData
    category: 编辑器缓存
    enabled: false
    risk_level: 中风险
    source_path_template: "%APPDATA%\\\\Code\\\\CachedData"
    target_relative_path: "vscode\\\\CachedData"
    strategy: junction
    process_names: ["Code.exe"]
    description: "将 VS Code CachedData 迁移到其他磁盘。"
    impact: "缓存将在新磁盘生成。"
    suggestion: "迁移前关闭 VS Code。"

  - id: cursor_cache
    name: Cursor Cache
    category: 编辑器缓存
    enabled: false
    risk_level: 中风险
    source_path_template: "%APPDATA%\\\\Cursor\\\\Cache"
    target_relative_path: "cursor\\\\Cache"
    strategy: junction
    process_names: ["Cursor.exe"]
    description: "将 Cursor Cache 目录迁移到其他磁盘。"
    impact: "迁移前须关闭 Cursor。"
    suggestion: "默认关闭，谨慎启用。"

  - id: cursor_cached_data
    name: Cursor CachedData
    category: 编辑器缓存
    enabled: false
    risk_level: 中风险
    source_path_template: "%APPDATA%\\\\Cursor\\\\CachedData"
    target_relative_path: "cursor\\\\CachedData"
    strategy: junction
    process_names: ["Cursor.exe"]
    description: "将 Cursor CachedData 迁移到其他磁盘。"
    impact: "缓存将在新磁盘生成。"
    suggestion: "迁移前关闭 Cursor。"

  - id: chrome_cache
    name: Chrome Cache
    category: 浏览器缓存
    enabled: false
    risk_level: 高风险
    source_path_template: "%LOCALAPPDATA%\\\\Google\\\\Chrome\\\\User Data\\\\Default\\\\Cache"
    target_relative_path: "chrome\\\\Default\\\\Cache"
    strategy: detect_only
    process_names: ["chrome.exe"]
    description: "检测 Chrome 默认配置下缓存目录大小（默认不允许迁移）。"
    impact: "浏览器缓存迁移风险极高，可能导致配置异常。"
    suggestion: "仅用于评估占用；若需迁移请使用浏览器自带机制或专业工具。"

  - id: edge_cache
    name: Edge Cache
    category: 浏览器缓存
    enabled: false
    risk_level: 高风险
    source_path_template: "%LOCALAPPDATA%\\\\Microsoft\\\\Edge\\\\User Data\\\\Default\\\\Cache"
    target_relative_path: "edge\\\\Default\\\\Cache"
    strategy: detect_only
    process_names: ["msedge.exe"]
    description: "检测 Edge 默认配置下缓存目录大小（默认不允许迁移）。"
    impact: "浏览器缓存迁移风险极高。"
    suggestion: "仅用于评估占用。"
"""


_LEGACY_ID_MAP = {
    "migrate_pip_cache": "pip_cache",
    "migrate_npm_cache": "npm_cache",
    "migrate_vscode_cache": "vscode_cache",
    "migrate_vscode_cached_data": "vscode_cached_data",
    "migrate_cursor_cache": "cursor_cache",
    "migrate_cursor_cached_data": "cursor_cached_data",
    "migrate_chrome_cache": "chrome_cache",
    "migrate_edge_cache": "edge_cache",
}

_LEGACY_STRATEGY = {
    "migrate_pip_cache": {"strategy": "env", "env_name": "PIP_CACHE_DIR"},
    "migrate_npm_cache": {
        "strategy": "command",
        "config_command": 'npm config set cache "{target_path}" --global',
    },
    "migrate_gradle": {"strategy": "env", "env_name": "GRADLE_USER_HOME"},
}


def _coerce_legacy_item(item: dict) -> dict:
    """将旧版 migration_rules.yaml 字段映射为新版。"""
    if "strategy" in item:
        return item
    out = dict(item)
    raw_id = str(out.get("id", ""))
    out["source_path_template"] = out.pop("source_path", out.get("source_path_template", ""))
    out["target_relative_path"] = out.pop("target_subdir", out.get("target_relative_path", "cache"))
    if raw_id in _LEGACY_STRATEGY:
        out.update(_LEGACY_STRATEGY[raw_id])
    else:
        out["strategy"] = "junction"
    if raw_id in _LEGACY_ID_MAP:
        out["id"] = _LEGACY_ID_MAP[raw_id]
    if "suggestion" not in out and "recommendation" in out:
        out["suggestion"] = out.pop("recommendation", "")
    risk = str(out.get("risk_level", "low")).lower()
    risk_map = {"low": "低风险", "medium": "中风险", "high": "高风险", "danger": "危险"}
    out["risk_level"] = risk_map.get(risk, out.get("risk_level", "低风险"))
    return out


class MigrationRuleLoader:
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
        self.rules_path = self.user_config_dir / "migration_rules.yaml"

    def load_migration_rules(self) -> list[CacheMigrationRule]:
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

        rules: list[CacheMigrationRule] = []
        for item in items:
            if not isinstance(item, dict):
                logger.warning("跳过格式错误的迁移规则项: {}", item)
                continue
            coerced = _coerce_legacy_item(item)
            if str(coerced.get("id") or coerced.get("rule_id")) == "npm_cache":
                continue
            try:
                rules.append(CacheMigrationRule.model_validate(coerced))
            except ValidationError as exc:
                logger.error("迁移规则校验失败 {}: {}", item.get("id", "<unknown>"), exc)
        return rules

    def save_migration_rules(self, rules: list[CacheMigrationRule]) -> None:
        self.user_config_dir.mkdir(parents=True, exist_ok=True)
        dumped: list[dict] = []
        for rule in rules:
            data = CacheMigrationRule.model_validate(rule.model_dump()).model_dump(mode="json", exclude_none=False)
            data["id"] = data.pop("rule_id")
            dumped.append(data)
        payload = {"rules": dumped}
        self.rules_path.write_text(
            yaml.safe_dump(payload, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )

    def _ensure_rules_file(self) -> None:
        self.user_config_dir.mkdir(parents=True, exist_ok=True)
        if not self.rules_path.exists():
            template_path = self.builtin_config_dir / "migration_rules.yaml"
            if template_path.exists() and template_path.resolve(strict=False) != self.rules_path.resolve(strict=False):
                self.rules_path.write_text(template_path.read_text(encoding="utf-8"), encoding="utf-8")
            else:
                self.rules_path.write_text(DEFAULT_RULES_YAML, encoding="utf-8")


def load_migration_rules(config_dir: Path | None = None) -> list[CacheMigrationRule]:
    return MigrationRuleLoader(config_dir).load_migration_rules()


def save_migration_rules(rules: list[CacheMigrationRule], config_dir: Path | None = None) -> None:
    MigrationRuleLoader(config_dir).save_migration_rules(rules)
