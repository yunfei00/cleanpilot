from __future__ import annotations

from cleanpilot.core.safety import (
    is_forbidden_root,
    is_preserved_content_root,
    normalize_path,
    validate_clean_path,
    validate_delete_directory_path,
)


def test_c_root_is_forbidden() -> None:
    assert is_forbidden_root(normalize_path(r"C:\\"))


def test_windows_root_is_forbidden() -> None:
    assert is_forbidden_root(normalize_path(r"C:\Windows"))


def test_localappdata_root_is_forbidden(monkeypatch, tmp_path) -> None:
    local_app_data = tmp_path / "AppData" / "Local"
    local_app_data.mkdir(parents=True)
    monkeypatch.setenv("LOCALAPPDATA", str(local_app_data))

    ok, _ = validate_clean_path(r"%LOCALAPPDATA%")

    assert not ok


def test_localappdata_cache_child_is_allowed(monkeypatch, tmp_path) -> None:
    local_app_data = tmp_path / "AppData" / "Local"
    cache_dir = local_app_data / "pip" / "Cache"
    cache_dir.mkdir(parents=True)
    monkeypatch.setenv("LOCALAPPDATA", str(local_app_data))

    ok, reason = validate_clean_path(r"%LOCALAPPDATA%\pip\Cache")

    assert ok, reason


def test_d_drive_project_build_is_not_forbidden() -> None:
    assert not is_forbidden_root(normalize_path(r"D:\code_2026\project\build"))


def test_appdata_code_cache_is_allowed(monkeypatch, tmp_path) -> None:
    app_data = tmp_path / "AppData" / "Roaming"
    cache_dir = app_data / "Code" / "Cache"
    cache_dir.mkdir(parents=True)
    monkeypatch.setenv("APPDATA", str(app_data))

    ok, reason = validate_clean_path(r"%APPDATA%\Code\Cache")

    assert ok, reason


def test_appdata_root_is_forbidden(monkeypatch, tmp_path) -> None:
    app_data = tmp_path / "AppData" / "Roaming"
    app_data.mkdir(parents=True)
    monkeypatch.setenv("APPDATA", str(app_data))

    ok, _ = validate_clean_path(r"%APPDATA%")

    assert not ok


def test_temp_root_is_preserved_for_content_cleanup(monkeypatch, tmp_path) -> None:
    temp_root = tmp_path / "Temp"
    temp_root.mkdir()
    monkeypatch.setenv("TEMP", str(temp_root))
    monkeypatch.setenv("TMP", str(temp_root))

    assert is_preserved_content_root(normalize_path("%TEMP%"))

    ok, reason = validate_delete_directory_path("%TEMP%")
    assert not ok
    assert "只能清理目录内容" in reason

    ok, reason = validate_delete_directory_path("%TEMP%", allow_preserved_content_root=True)
    assert ok, reason
