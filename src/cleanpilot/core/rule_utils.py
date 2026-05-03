from __future__ import annotations

import secrets
from datetime import datetime
from typing import Iterable


def current_timestamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def generate_custom_rule_id(existing_ids: Iterable[str] | None = None) -> str:
    existing = set(existing_ids or [])
    while True:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        suffix = secrets.token_hex(2)
        rule_id = f"custom_{timestamp}_{suffix}"
        if rule_id not in existing:
            return rule_id
