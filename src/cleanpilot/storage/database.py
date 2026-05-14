from __future__ import annotations

import sqlite3
from pathlib import Path

import yaml
from loguru import logger

from cleanpilot.core.path_utils import expand_env_vars, packaged_config_dir, user_config_dir


def get_default_db_path() -> Path:
    configured = r"%LOCALAPPDATA%\CleanPilot\cleanpilot.sqlite3"
    for config_path in (user_config_dir() / "app_config.yaml", packaged_config_dir() / "app_config.yaml"):
        if not config_path.exists():
            continue
        try:
            data = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
            configured = data.get("database", {}).get("path", configured)
            break
        except yaml.YAMLError as exc:
            logger.warning("Failed to read database config, using default path: {}", exc)
    return Path(expand_env_vars(configured)).expanduser().resolve(strict=False)


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or get_default_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    return connection


def initialize_database(db_path: Path | None = None) -> Path:
    path = db_path or get_default_db_path()
    with connect(path) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS clean_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at TEXT,
                finished_at TEXT,
                total_files INTEGER,
                deleted_files INTEGER,
                failed_files INTEGER,
                total_bytes INTEGER,
                deleted_bytes INTEGER,
                status TEXT
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS clean_history_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                history_id INTEGER,
                rule_id TEXT,
                rule_name TEXT,
                file_path TEXT,
                file_size INTEGER,
                status TEXT,
                error_message TEXT,
                FOREIGN KEY(history_id) REFERENCES clean_history(id)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS migration_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                rule_id TEXT,
                rule_name TEXT,
                source_path TEXT,
                target_path TEXT,
                status TEXT,
                message TEXT,
                moved_files INTEGER,
                moved_bytes INTEGER,
                started_at TEXT,
                finished_at TEXT
            )
            """
        )
        connection.commit()
    return path
