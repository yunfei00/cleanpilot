from __future__ import annotations

from cleanpilot.storage.database import get_default_db_path


def test_database_path_uses_local_app_data_by_default(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "LocalAppData"))

    path = get_default_db_path()

    assert path == tmp_path / "LocalAppData" / "CleanPilot" / "cleanpilot.sqlite3"


def test_user_app_config_overrides_packaged_database_path(monkeypatch, tmp_path) -> None:
    local_app_data = tmp_path / "LocalAppData"
    user_config_dir = local_app_data / "CleanPilot" / "config"
    user_config_dir.mkdir(parents=True)
    custom_db = tmp_path / "custom" / "history.sqlite3"
    user_config_dir.joinpath("app_config.yaml").write_text(
        f"database:\n  path: '{custom_db}'\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("LOCALAPPDATA", str(local_app_data))

    path = get_default_db_path()

    assert path == custom_db
