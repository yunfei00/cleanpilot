from __future__ import annotations

from cleanpilot.core.migration_models import MigrationResult
from cleanpilot.storage.migration_history_repository import MigrationHistoryRepository


def test_save_and_list_migration_history(tmp_path) -> None:
    repository = MigrationHistoryRepository(db_path=tmp_path / "history.sqlite3")
    result = MigrationResult(
        rule_id="migrate_test",
        rule_name="测试迁移",
        source_path=r"C:\cache",
        target_path=r"D:\cache",
        status="success",
        message="ok",
        moved_files=2,
        moved_bytes=8,
        started_at="2026-05-03 15:30:12",
        finished_at="2026-05-03 15:30:13",
        errors=[],
    )

    repository.save_migration_result(result)
    rows = repository.list_migration_history()

    assert len(rows) == 1
    assert rows[0]["rule_id"] == "migrate_test"
    assert rows[0]["moved_bytes"] == 8
