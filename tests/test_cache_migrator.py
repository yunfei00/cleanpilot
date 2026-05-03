from __future__ import annotations

from pathlib import Path

from cleanpilot.core.migration_models import CacheMigrationRule
from cleanpilot.services import cache_migration_service as cms_mod
from cleanpilot.services.cache_migration_service import CacheMigrationService
from cleanpilot.storage.migration_records_repository import MigrationRecordsRepository


def _make_junction_rule(source: Path, target_root: Path, subdir: str = "cache") -> CacheMigrationRule:
    return CacheMigrationRule(
        id="test_rule",
        name="测试迁移",
        category="测试",
        enabled=True,
        source_path_template=str(source),
        target_relative_path=subdir,
        strategy="junction",
        risk_level="低风险",
        description="desc",
        impact="impact",
        suggestion="rec",
    )


def test_check_rule_counts_files_and_size(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "a.tmp").write_bytes(b"abc")
    (source / "b.tmp").write_bytes(b"12345")
    rule = _make_junction_rule(source, tmp_path / "target")
    svc = CacheMigrationService(MigrationRecordsRepository(tmp_path / "mrec.json"))

    result = svc.check_rule(rule, str(tmp_path / "target"))

    assert result.status == "ready"
    assert result.can_migrate
    assert result.file_count == 2
    assert result.source_size_bytes == 8


def test_migrate_refuses_non_empty_target(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "a.tmp").write_bytes(b"abc")
    target = tmp_path / "target" / "cache"
    target.mkdir(parents=True)
    (target / "existing.tmp").write_bytes(b"x")
    rule = _make_junction_rule(source, tmp_path / "target")
    svc = CacheMigrationService(MigrationRecordsRepository(tmp_path / "mrec.json"))

    result = svc.migrate_rule(rule, str(tmp_path / "target"))

    assert result.status == "failed"
    joined = result.message + " ".join(result.errors)
    assert "非空" in joined or "目标" in joined
    assert source.exists()


def test_migrate_rolls_back_when_junction_creation_fails(monkeypatch, tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "a.tmp").write_bytes(b"abc")
    target_base = tmp_path / "target"
    rule = _make_junction_rule(source, target_base)
    svc = CacheMigrationService(MigrationRecordsRepository(tmp_path / "mrec.json"))

    def fail_create_junction(source_path, target_path) -> None:
        raise RuntimeError("mklink failed")

    monkeypatch.setattr(cms_mod, "create_junction", fail_create_junction)

    result = svc.migrate_rule(rule, str(target_base))

    assert result.status == "failed"
    assert source.exists()
    assert not (target_base / "cache").exists()


def test_migrate_detect_only_is_rejected(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "f.txt").write_text("x")
    rule = CacheMigrationRule(
        id="detect_rule",
        name="仅检测",
        category="测试",
        enabled=True,
        source_path_template=str(source),
        target_relative_path="t",
        strategy="detect_only",
        risk_level="高风险",
        description="",
        impact="",
        suggestion="",
    )
    svc = CacheMigrationService(MigrationRecordsRepository(tmp_path / "m.json"))
    result = svc.migrate_rule(rule, str(tmp_path / "root"))
    assert result.status == "failed"
    assert "仅检测" in result.message or "detect_only" in "".join(result.errors)


def test_check_env_rule_marks_existing_env_target_as_migrated(monkeypatch, tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "old.tmp").write_text("x")
    target_root = tmp_path / "target-root"
    target = target_root / "pip" / "Cache"
    target.mkdir(parents=True)
    (target / "cached.tmp").write_text("x")
    rule = CacheMigrationRule(
        id="pip_cache",
        name="pip 缓存迁移",
        category="开发工具缓存",
        enabled=True,
        source_path_template=str(source),
        target_relative_path="pip\\Cache",
        strategy="env",
        env_name="PIP_CACHE_DIR",
        risk_level="低风险",
        description="",
        impact="",
        suggestion="",
    )
    monkeypatch.setattr(cms_mod, "_get_user_env", lambda _name: str(target))
    svc = CacheMigrationService(MigrationRecordsRepository(tmp_path / "mrec.json"))

    result = svc.check_rule(rule, str(target_root))

    assert result.status == "migrated"
    assert result.env_points_to_target
    assert not result.can_migrate
    assert not result.errors


def test_check_rule_requires_target_root(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    rule = _make_junction_rule(source, tmp_path / "unused")
    svc = CacheMigrationService(MigrationRecordsRepository(tmp_path / "mrec.json"))

    result = svc.check_rule(rule, "")

    assert result.status == "failed"
    assert not result.can_migrate
    assert any("目标根目录不能为空" in error for error in result.errors)


def test_check_rule_rejects_target_relative_parent_escape(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    rule = _make_junction_rule(source, tmp_path / "target", "..\\outside")
    svc = CacheMigrationService(MigrationRecordsRepository(tmp_path / "mrec.json"))

    result = svc.check_rule(rule, str(tmp_path / "target"))

    assert result.status == "failed"
    assert not result.can_migrate
    assert any("目标相对路径" in error for error in result.errors)


def test_check_rule_marks_junction_source(monkeypatch, tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    rule = _make_junction_rule(source, tmp_path / "target")
    monkeypatch.setattr(cms_mod, "is_junction", lambda path: True)
    svc = CacheMigrationService(MigrationRecordsRepository(tmp_path / "mrec.json"))

    result = svc.check_rule(rule, str(tmp_path / "target"))

    assert result.source_is_junction
    assert not result.can_migrate
