from __future__ import annotations

from pathlib import Path

from cleanpilot.core import cache_migrator
from cleanpilot.core.cache_migrator import CacheMigrator
from cleanpilot.core.migration_models import MigrationRule


def make_rule(source: Path, target_base: Path, target_subdir: str = "cache") -> MigrationRule:
    return MigrationRule(
        id="migrate_test",
        name="测试迁移",
        category="测试",
        enabled=True,
        source_path=str(source),
        target_base_dir=str(target_base),
        target_subdir=target_subdir,
        risk_level="low",
        description="desc",
        impact="impact",
        recommendation="rec",
    )


def test_build_plan_counts_files_and_size(tmp_path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "a.tmp").write_bytes(b"abc")
    (source / "b.tmp").write_bytes(b"12345")
    rule = make_rule(source, tmp_path / "target")

    plan = CacheMigrator().build_plan(rule)

    assert plan.can_migrate
    assert plan.file_count == 2
    assert plan.source_size_bytes == 8


def test_migrate_refuses_non_empty_target(tmp_path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "a.tmp").write_bytes(b"abc")
    target = tmp_path / "target" / "cache"
    target.mkdir(parents=True)
    (target / "existing.tmp").write_bytes(b"x")
    rule = make_rule(source, tmp_path / "target")

    result = CacheMigrator().migrate(rule)

    assert result.status == "failed"
    assert "目标路径已存在且非空" in result.message
    assert source.exists()


def test_migrate_rolls_back_when_junction_creation_fails(monkeypatch, tmp_path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "a.tmp").write_bytes(b"abc")
    target_base = tmp_path / "target"
    rule = make_rule(source, target_base)

    def fail_create_junction(source_path, target_path) -> None:
        raise RuntimeError("mklink failed")

    monkeypatch.setattr(cache_migrator, "create_junction", fail_create_junction)

    result = CacheMigrator().migrate(rule)

    assert result.status == "rolled_back"
    assert source.exists()
    assert not (target_base / "cache").exists()


def test_build_plan_marks_existing_junction(monkeypatch, tmp_path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    rule = make_rule(source, tmp_path / "target")
    monkeypatch.setattr(cache_migrator, "is_junction", lambda path: True)

    plan = CacheMigrator().build_plan(rule)

    assert plan.is_source_junction
    assert not plan.can_migrate
    assert any("源路径已经是 Junction" in warning for warning in plan.warnings)
