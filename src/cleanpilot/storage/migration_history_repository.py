from __future__ import annotations

from pathlib import Path
from typing import Any

from cleanpilot.core.migration_models import MigrationResult
from cleanpilot.storage.database import connect, initialize_database


class MigrationHistoryRepository:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = initialize_database(db_path)

    def save_migration_result(self, result: MigrationResult) -> int:
        with connect(self.db_path) as connection:
            cursor = connection.execute(
                """
                INSERT INTO migration_history (
                    rule_id, rule_name, source_path, target_path, status,
                    message, moved_files, moved_bytes, started_at, finished_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    result.rule_id,
                    result.rule_name,
                    result.source_path,
                    result.target_path,
                    result.status,
                    result.message,
                    result.moved_files,
                    result.moved_bytes,
                    result.started_at,
                    result.finished_at,
                ),
            )
            connection.commit()
            return int(cursor.lastrowid)

    def list_migration_history(self, limit: int = 100) -> list[dict[str, Any]]:
        with connect(self.db_path) as connection:
            rows = connection.execute(
                """
                SELECT id, rule_id, rule_name, source_path, target_path, status,
                       message, moved_files, moved_bytes, started_at, finished_at
                FROM migration_history
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]
