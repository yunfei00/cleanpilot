from __future__ import annotations

import json
from pathlib import Path
from threading import Lock
from typing import Any

from loguru import logger

from cleanpilot.core.migration_models import CacheMigrationRecord
from cleanpilot.core.path_utils import project_root


class MigrationRecordsRepository:
    """读写 data/migration_records.json（缓存迁移成功记录）。"""

    def __init__(self, records_path: Path | None = None) -> None:
        root = project_root()
        self.records_path = records_path or (root / "data" / "migration_records.json")
        self._lock = Lock()

    def _ensure_file(self) -> None:
        self.records_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.records_path.exists():
            self.records_path.write_text('{"records": []}', encoding="utf-8")

    def load_all(self) -> list[CacheMigrationRecord]:
        self._ensure_file()
        try:
            raw = json.loads(self.records_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.error("读取迁移记录失败 {}: {}", self.records_path, exc)
            return []
        items = raw.get("records", []) if isinstance(raw, dict) else []
        if not isinstance(items, list):
            return []
        out: list[CacheMigrationRecord] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                out.append(CacheMigrationRecord.model_validate(item))
            except Exception as exc:
                logger.warning("跳过无效迁移记录: {} {}", item, exc)
        return out

    def save_all(self, records: list[CacheMigrationRecord]) -> None:
        self.records_path.parent.mkdir(parents=True, exist_ok=True)
        payload: dict[str, Any] = {"records": [r.model_dump(mode="json") for r in records]}
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        self.records_path.write_text(text, encoding="utf-8")

    def append_record(self, record: CacheMigrationRecord) -> None:
        with self._lock:
            records = self.load_all()
            records = [r for r in records if not (r.rule_id == record.rule_id and r.status == "active")]
            records.append(record)
            self.save_all(records)

    def find_active(self, rule_id: str) -> CacheMigrationRecord | None:
        for record in self.load_all():
            if record.rule_id == rule_id and record.status == "active":
                return record
        return None

    def mark_restored(self, rule_id: str) -> bool:
        with self._lock:
            records = self.load_all()
            changed = False
            for record in records:
                if record.rule_id == rule_id and record.status == "active":
                    record.status = "restored"
                    changed = True
            if changed:
                self.save_all(records)
            return changed

    def update_record_backup_path(self, rule_id: str, backup_path: str | None) -> None:
        with self._lock:
            records = self.load_all()
            for record in records:
                if record.rule_id == rule_id and record.status == "active":
                    record.backup_path = backup_path
            self.save_all(records)
