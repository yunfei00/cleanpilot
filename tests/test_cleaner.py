from __future__ import annotations

from datetime import datetime
from pathlib import Path

from cleanpilot.core.cleaner import DiskCleaner
from cleanpilot.core.models import ScanFileItem, ScanRuleResult, ScanSummary


def test_cleaner_deletes_empty_subdirectories(monkeypatch, tmp_path) -> None:
    root = tmp_path / "root"
    subdir = root / "sub"
    subdir.mkdir(parents=True)
    file_path = subdir / "cache.tmp"
    file_path.write_bytes(b"cache")

    def fake_send2trash(path: str) -> None:
        target = Path(path)
        if target.is_dir():
            target.rmdir()
        else:
            target.unlink()

    monkeypatch.setattr("cleanpilot.core.cleaner.send2trash", fake_send2trash)

    item = ScanFileItem(
        rule_id="custom",
        rule_name="自定义规则",
        risk_level="low",
        path=str(file_path),
        size=5,
        modified_at=datetime.now(),
        status="pending",
    )
    summary = ScanSummary(
        total_files=1,
        total_bytes=5,
        rule_results=[
            ScanRuleResult(
                rule_id="custom",
                rule_name="自定义规则",
                risk_level="low",
                file_count=1,
                total_bytes=5,
                status="ok",
                files=[item],
                root_paths=[str(root)],
                delete_empty_dirs=True,
            )
        ],
    )

    clean_summary = DiskCleaner().clean_scan_summary(summary)

    assert clean_summary.deleted_files == 1
    assert not file_path.exists()
    assert not subdir.exists()
    assert root.exists()
