from __future__ import annotations

from cleanpilot.core.migration_models import CacheMigrationRule
from cleanpilot.services.cache_migration_service import CacheMigrationService
from cleanpilot.core.migration_safety import validate_migration_paths


def test_source_c_root_is_forbidden(tmp_path) -> None:
    ok, _warnings, errors = validate_migration_paths(r"C:\\", str(tmp_path / "target"))

    assert not ok
    assert errors


def test_source_localappdata_root_is_forbidden(monkeypatch, tmp_path) -> None:
    local_app_data = tmp_path / "AppData" / "Local"
    local_app_data.mkdir(parents=True)
    monkeypatch.setenv("LOCALAPPDATA", str(local_app_data))

    ok, _warnings, errors = validate_migration_paths(r"%LOCALAPPDATA%", str(tmp_path / "target"))

    assert not ok
    assert errors


def test_source_localappdata_pip_cache_is_allowed(monkeypatch, tmp_path) -> None:
    local_app_data = tmp_path / "AppData" / "Local"
    cache_dir = local_app_data / "pip" / "Cache"
    cache_dir.mkdir(parents=True)
    monkeypatch.setenv("LOCALAPPDATA", str(local_app_data))

    ok, _warnings, errors = validate_migration_paths(r"%LOCALAPPDATA%\pip\Cache", str(tmp_path / "target"))

    assert ok, errors


def test_target_inside_source_is_forbidden(tmp_path) -> None:
    source = tmp_path / "source"
    target = source / "target"

    ok, _warnings, errors = validate_migration_paths(str(source), str(target))

    assert not ok
    assert any("目标路径不能位于源路径内部" in error for error in errors)


def test_source_inside_target_is_forbidden(tmp_path) -> None:
    target = tmp_path / "target"
    source = target / "source"

    ok, _warnings, errors = validate_migration_paths(str(source), str(target))

    assert not ok
    assert any("源路径不能位于目标路径内部" in error for error in errors)


def test_target_on_c_drive_warns(tmp_path) -> None:
    source = tmp_path / "source"

    ok, warnings, errors = validate_migration_paths(str(source), r"C:\CleanPilotCache\pip\Cache")

    assert ok, errors
    assert any("目标路径仍在 C 盘" in warning for warning in warnings)


def test_missing_source_is_plan_source_missing(tmp_path) -> None:
    rule = CacheMigrationRule(
        id="missing",
        name="missing",
        category="test",
        enabled=True,
        source_path_template=str(tmp_path / "missing"),
        target_relative_path="cache",
        strategy="junction",
        risk_level="低风险",
        description="desc",
        impact="impact",
        suggestion="rec",
    )

    result = CacheMigrationService().check_rule(rule, str(tmp_path / "target"))

    assert not result.source_exists
    assert not result.can_migrate
    assert result.status == "source_missing"
