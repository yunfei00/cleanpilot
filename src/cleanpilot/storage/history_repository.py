from __future__ import annotations

from pathlib import Path
from typing import Any

from cleanpilot.core.models import CleanSummary
from cleanpilot.storage.database import connect, initialize_database


class HistoryRepository:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = initialize_database(db_path)

    def save_clean_summary(self, summary: CleanSummary) -> int:
        with connect(self.db_path) as connection:
            cursor = connection.execute(
                """
                INSERT INTO clean_history (
                    started_at, finished_at, total_files, deleted_files,
                    failed_files, total_bytes, deleted_bytes, status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    summary.started_at.isoformat(),
                    summary.finished_at.isoformat() if summary.finished_at else None,
                    summary.total_files,
                    summary.deleted_files,
                    summary.failed_files,
                    summary.total_bytes,
                    summary.deleted_bytes,
                    summary.status,
                ),
            )
            history_id = int(cursor.lastrowid)
            for item in summary.file_results:
                connection.execute(
                    """
                    INSERT INTO clean_history_items (
                        history_id, rule_id, rule_name, file_path,
                        file_size, status, error_message
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        history_id,
                        item.rule_id,
                        item.rule_name,
                        item.path,
                        item.size,
                        item.status,
                        item.error_message,
                    ),
                )
            connection.commit()
        return history_id

    def list_history(self, limit: int = 100) -> list[dict[str, Any]]:
        with connect(self.db_path) as connection:
            rows = connection.execute(
                """
                SELECT id, started_at, finished_at, total_files, deleted_files,
                       failed_files, total_bytes, deleted_bytes, status
                FROM clean_history
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

