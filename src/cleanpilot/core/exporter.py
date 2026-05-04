from __future__ import annotations

import csv
from pathlib import Path

from cleanpilot.core.models import ScanFileItem, ScanTargetItem


def export_scan_files_csv(items: list[ScanFileItem], path: str | Path) -> None:
    export_scan_items_csv(items, path)


def export_scan_items_csv(items: list[ScanFileItem | ScanTargetItem], path: str | Path) -> None:
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file)
        writer.writerow(["文件路径", "文件大小", "修改时间", "所属规则", "风险等级", "状态"])
        for item in items:
            modified_at = getattr(item, "modified_at", None)
            writer.writerow(
                [
                    item.path,
                    item.size,
                    modified_at.strftime("%Y-%m-%d %H:%M:%S") if modified_at is not None else "",
                    item.rule_name,
                    item.risk_level,
                    item.status,
                ]
            )
