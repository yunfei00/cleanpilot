from __future__ import annotations

from datetime import datetime

from cleanpilot.core.exporter import export_scan_files_csv
from cleanpilot.core.models import ScanFileItem


def test_export_scan_files_csv_writes_utf8_sig_csv(tmp_path) -> None:
    output = tmp_path / "scan.csv"
    item = ScanFileItem(
        rule_id="custom",
        rule_name="中文规则",
        risk_level="low",
        path=r"D:\缓存\cache.tmp",
        size=12,
        modified_at=datetime(2026, 5, 3, 15, 30, 12),
        status="pending",
    )

    export_scan_files_csv([item], output)

    content = output.read_text(encoding="utf-8-sig")
    assert "文件路径,文件大小,修改时间,所属规则,风险等级,状态" in content
    assert r"D:\缓存\cache.tmp" in content
    assert "中文规则" in content
