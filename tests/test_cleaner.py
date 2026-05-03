from __future__ import annotations

from datetime import datetime
from pathlib import Path
import shutil

from cleanpilot.core.cleaner import DiskCleaner
from cleanpilot.core.models import CleanRule, ScanFileItem, ScanRuleResult, ScanSummary, ScanTargetItem
from cleanpilot.core.scanner import DiskScanner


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


def test_cleaner_permanently_deletes_whole_directory_without_send2trash(monkeypatch, tmp_path) -> None:
    root = tmp_path / "old-cache"
    nested = root / "nested"
    nested.mkdir(parents=True)
    (nested / "a.bin").write_bytes(b"abc")
    (root / "b.bin").write_bytes(b"12345")
    monkeypatch.setattr("cleanpilot.core.cleaner.send2trash", lambda path: (_ for _ in ()).throw(AssertionError(path)))

    summary = ScanSummary(
        total_files=2,
        total_bytes=8,
        rule_results=[
            ScanRuleResult(
                rule_id="custom_dir",
                rule_name="目录规则",
                risk_level="medium",
                delete_target="directory",
                delete_mode="permanent",
                file_count=2,
                total_bytes=8,
                status="ok",
                root_paths=[str(root)],
                targets=[
                    ScanTargetItem(
                        rule_id="custom_dir",
                        rule_name="目录规则",
                        risk_level="medium",
                        path=str(root),
                        size=8,
                        file_count=2,
                        delete_target="directory",
                        delete_mode="permanent",
                    )
                ],
            )
        ],
    )

    clean_summary = DiskCleaner().clean_scan_summary(summary)

    assert clean_summary.status == "completed"
    assert clean_summary.deleted_files == 2
    assert not root.exists()


def test_cleaner_sends_whole_directory_to_recycle_bin_once(monkeypatch, tmp_path) -> None:
    root = tmp_path / "old-cache"
    nested = root / "nested"
    nested.mkdir(parents=True)
    (nested / "a.bin").write_bytes(b"abc")
    calls: list[str] = []

    def fake_send2trash(path: str) -> None:
        calls.append(path)
        shutil.rmtree(path)

    monkeypatch.setattr("cleanpilot.core.cleaner.send2trash", fake_send2trash)
    summary = ScanSummary(
        total_files=1,
        total_bytes=3,
        rule_results=[
            ScanRuleResult(
                rule_id="custom_dir",
                rule_name="目录规则",
                risk_level="medium",
                delete_target="directory",
                delete_mode="recycle_bin",
                file_count=1,
                total_bytes=3,
                status="ok",
                root_paths=[str(root)],
                targets=[
                    ScanTargetItem(
                        rule_id="custom_dir",
                        rule_name="目录规则",
                        risk_level="medium",
                        path=str(root),
                        size=3,
                        file_count=1,
                        delete_target="directory",
                        delete_mode="recycle_bin",
                    )
                ],
            )
        ],
    )

    clean_summary = DiskCleaner().clean_scan_summary(summary)

    assert clean_summary.status == "completed"
    assert calls == [str(root)]
    assert not root.exists()


def test_cleaner_permanently_deletes_directory_contents_and_keeps_root(tmp_path) -> None:
    root = tmp_path / "cache"
    child_dir = root / "child"
    child_dir.mkdir(parents=True)
    (child_dir / "a.bin").write_bytes(b"abc")
    (root / "b.bin").write_bytes(b"12345")
    rule = CleanRule(
        id="custom_contents",
        name="内容规则",
        category="自定义规则",
        enabled=True,
        risk_level="medium",
        paths=[str(root)],
        recursive=True,
        patterns=["*"],
        exclude_patterns=[],
        older_than_days=0,
        delete_empty_dirs=False,
        delete_target="contents",
        delete_mode="permanent",
        require_admin=False,
        description="测试描述",
        impact="测试影响",
        recommendation="测试建议",
        source="user",
    )

    summary = DiskScanner().scan_rules([rule])
    clean_summary = DiskCleaner().clean_scan_summary(summary)

    assert clean_summary.status == "completed"
    assert root.exists()
    assert not child_dir.exists()
    assert not (root / "b.bin").exists()


def test_cleaner_blocks_forbidden_directory(monkeypatch) -> None:
    monkeypatch.setattr("cleanpilot.core.cleaner.send2trash", lambda path: (_ for _ in ()).throw(AssertionError(path)))
    summary = ScanSummary(
        total_files=1,
        total_bytes=1,
        rule_results=[
            ScanRuleResult(
                rule_id="danger",
                rule_name="危险目录",
                risk_level="danger",
                delete_target="directory",
                delete_mode="permanent",
                file_count=1,
                total_bytes=1,
                status="ok",
                root_paths=[r"C:\\"],
                targets=[
                    ScanTargetItem(
                        rule_id="danger",
                        rule_name="危险目录",
                        risk_level="danger",
                        path=r"C:\\",
                        size=1,
                        file_count=1,
                        delete_target="directory",
                        delete_mode="permanent",
                    )
                ],
            )
        ],
    )

    clean_summary = DiskCleaner().clean_scan_summary(summary)

    assert clean_summary.status == "failed"
    assert clean_summary.failed_files == 1
    assert "危险" in (clean_summary.file_results[0].error_message or "")


def test_cleaner_deletes_junction_itself_not_target(monkeypatch, tmp_path) -> None:
    link = tmp_path / "link"
    link.mkdir()
    target = tmp_path / "target"
    target.mkdir()
    (target / "keep.bin").write_bytes(b"target")

    monkeypatch.setattr("cleanpilot.core.cleaner.is_junction", lambda path: Path(path) == link)

    def fake_remove_junction(path: str | Path) -> None:
        Path(path).rmdir()

    monkeypatch.setattr("cleanpilot.core.cleaner.remove_junction", fake_remove_junction)
    summary = ScanSummary(
        total_files=0,
        total_bytes=0,
        rule_results=[
            ScanRuleResult(
                rule_id="junction_rule",
                rule_name="Junction 规则",
                risk_level="medium",
                delete_target="directory",
                delete_mode="permanent",
                file_count=0,
                total_bytes=0,
                status="ok",
                root_paths=[str(link)],
                targets=[
                    ScanTargetItem(
                        rule_id="junction_rule",
                        rule_name="Junction 规则",
                        risk_level="medium",
                        path=str(link),
                        size=0,
                        file_count=0,
                        delete_target="directory",
                        delete_mode="permanent",
                        is_link=True,
                    )
                ],
            )
        ],
    )

    clean_summary = DiskCleaner().clean_scan_summary(summary)

    assert clean_summary.status == "completed"
    assert not link.exists()
    assert (target / "keep.bin").exists()
