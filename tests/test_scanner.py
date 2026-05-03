from __future__ import annotations

from cleanpilot.core.models import CleanRule
from cleanpilot.core.rule_loader import RuleLoader, save_user_rules
from cleanpilot.core import scanner as scanner_module
from cleanpilot.core.scanner import DiskScanner


def test_scanner_counts_files_and_size(tmp_path) -> None:
    first = tmp_path / "a.tmp"
    second = tmp_path / "nested" / "b.tmp"
    second.parent.mkdir()
    first.write_bytes(b"abc")
    second.write_bytes(b"12345")

    rule = CleanRule(
        id="test",
        name="测试规则",
        category="测试",
        enabled=True,
        risk_level="low",
        paths=[str(tmp_path)],
        recursive=True,
        patterns=["*.tmp"],
        exclude_patterns=[],
        older_than_days=0,
        delete_empty_dirs=False,
        require_admin=False,
        description="测试描述",
        impact="测试影响",
        recommendation="测试建议",
    )

    summary = DiskScanner().scan_rules([rule])

    assert summary.total_files == 2
    assert summary.total_bytes == 8
    assert summary.rule_results[0].file_count == 2


def test_scanner_exclude_patterns(tmp_path) -> None:
    keep = tmp_path / "keep.tmp"
    ignored = tmp_path / "ignored.lock"
    keep.write_bytes(b"abc")
    ignored.write_bytes(b"ignored")

    rule = CleanRule(
        id="test",
        name="测试规则",
        category="测试",
        enabled=True,
        risk_level="low",
        paths=[str(tmp_path)],
        recursive=True,
        patterns=["*"],
        exclude_patterns=["*.lock"],
        older_than_days=0,
        delete_empty_dirs=False,
        require_admin=False,
        description="测试描述",
        impact="测试影响",
        recommendation="测试建议",
    )

    summary = DiskScanner().scan_rules([rule])

    assert summary.total_files == 1
    assert summary.total_bytes == 3
    assert summary.rule_results[0].files[0].path.endswith("keep.tmp")


def test_scanner_matches_directory_name_patterns(tmp_path) -> None:
    cache_file = tmp_path / "__pycache__" / "module.pyc"
    source_file = tmp_path / "module.py"
    cache_file.parent.mkdir()
    cache_file.write_bytes(b"cache")
    source_file.write_bytes(b"source")

    rule = CleanRule(
        id="test",
        name="测试规则",
        category="测试",
        enabled=True,
        risk_level="low",
        paths=[str(tmp_path)],
        recursive=True,
        patterns=["__pycache__"],
        exclude_patterns=[],
        older_than_days=0,
        delete_empty_dirs=False,
        require_admin=False,
        description="测试描述",
        impact="测试影响",
        recommendation="测试建议",
    )

    summary = DiskScanner().scan_rules([rule])

    assert summary.total_files == 1
    assert summary.rule_results[0].files[0].path.endswith("module.pyc")


def test_scanner_scans_loaded_user_rule(tmp_path) -> None:
    target = tmp_path / "cache"
    target.mkdir()
    file_path = target / "data.tmp"
    file_path.write_bytes(b"custom")
    config_dir = tmp_path / "config"
    rule = CleanRule(
        id="custom_scan",
        name="自定义扫描规则",
        category="自定义规则",
        enabled=True,
        risk_level="low",
        paths=[str(target)],
        recursive=True,
        patterns=["*.tmp"],
        exclude_patterns=[],
        older_than_days=0,
        delete_empty_dirs=True,
        require_admin=False,
        description="测试描述",
        impact="测试影响",
        recommendation="测试建议",
        source="user",
        updated_at="2026-05-03 15:30:12",
    )

    save_user_rules([rule], config_dir=config_dir)
    rules = RuleLoader(config_dir=config_dir).load_all_rules()
    summary = DiskScanner().scan_rules(rules)

    assert [item.id for item in rules] == ["custom_scan"]
    assert summary.total_files == 1
    assert summary.total_bytes == len(b"custom")


def test_scanner_reports_progress(tmp_path) -> None:
    file_path = tmp_path / "a.tmp"
    file_path.write_bytes(b"abc")
    rule = CleanRule(
        id="test",
        name="测试规则",
        category="测试",
        enabled=True,
        risk_level="low",
        paths=[str(tmp_path)],
        recursive=True,
        patterns=["*.tmp"],
        exclude_patterns=[],
        older_than_days=0,
        delete_empty_dirs=False,
        require_admin=False,
        description="测试描述",
        impact="测试影响",
        recommendation="测试建议",
    )
    progress_values: list[int] = []

    summary = DiskScanner(progress_callback=progress_values.append).scan_rules([rule])

    assert summary.status == "completed"
    assert progress_values[0] == 0
    assert progress_values[-1] == 100


def test_scanner_can_cancel_before_work(tmp_path) -> None:
    file_path = tmp_path / "a.tmp"
    file_path.write_bytes(b"abc")
    rule = CleanRule(
        id="test",
        name="测试规则",
        category="测试",
        enabled=True,
        risk_level="low",
        paths=[str(tmp_path)],
        recursive=True,
        patterns=["*.tmp"],
        exclude_patterns=[],
        older_than_days=0,
        delete_empty_dirs=False,
        require_admin=False,
        description="测试描述",
        impact="测试影响",
        recommendation="测试建议",
    )

    summary = DiskScanner(cancel_callback=lambda: True).scan_rules([rule])

    assert summary.status == "cancelled"
    assert summary.total_files == 0


def test_scanner_skips_junction_roots(monkeypatch, tmp_path) -> None:
    file_path = tmp_path / "a.tmp"
    file_path.write_bytes(b"abc")
    monkeypatch.setattr(scanner_module, "is_junction", lambda path: True)
    rule = CleanRule(
        id="test",
        name="测试规则",
        category="测试",
        enabled=True,
        risk_level="low",
        paths=[str(tmp_path)],
        recursive=True,
        patterns=["*.tmp"],
        exclude_patterns=[],
        older_than_days=0,
        delete_empty_dirs=False,
        require_admin=False,
        description="测试描述",
        impact="测试影响",
        recommendation="测试建议",
    )

    summary = DiskScanner().scan_rules([rule])

    assert summary.total_files == 0


def test_scanner_summarizes_directory_delete_rule_without_file_rows(tmp_path) -> None:
    root = tmp_path / "old-cache"
    nested = root / "nested"
    nested.mkdir(parents=True)
    (nested / "a.bin").write_bytes(b"abc")
    (root / "b.bin").write_bytes(b"12345")
    rule = CleanRule(
        id="custom_directory",
        name="目录删除规则",
        category="自定义规则",
        enabled=True,
        risk_level="medium",
        paths=[str(root)],
        recursive=True,
        patterns=["*"],
        exclude_patterns=[],
        older_than_days=0,
        delete_empty_dirs=False,
        delete_target="directory",
        delete_mode="permanent",
        require_admin=False,
        description="测试描述",
        impact="测试影响",
        recommendation="测试建议",
        source="user",
    )

    summary = DiskScanner().scan_rules([rule])

    assert summary.total_files == 2
    assert summary.total_bytes == 8
    assert summary.rule_results[0].files == []
    assert len(summary.rule_results[0].targets) == 1
    assert summary.rule_results[0].targets[0].path == str(root)
