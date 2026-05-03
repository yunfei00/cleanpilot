from __future__ import annotations

from pathlib import Path

from cleanpilot.services.cache_migration_service import CacheMigrationService


def test_set_npm_cache_by_npmrc_replaces_only_cache_line(monkeypatch, tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    npmrc = home / ".npmrc"
    npmrc.write_text("registry=https://registry.npmjs.org/\ncache=C:\\old-cache\nstrict-ssl=false\n", encoding="utf-8")
    target = tmp_path / "new cache"
    monkeypatch.setattr(Path, "home", lambda: home)
    service = CacheMigrationService()

    ok, message = service.set_npm_cache_by_npmrc(str(target))

    assert ok, message
    text = npmrc.read_text(encoding="utf-8")
    assert "registry=https://registry.npmjs.org/" in text
    assert f"cache={target.resolve(strict=False)}" in text
    assert "strict-ssl=false" in text
    assert "C:\\old-cache" not in text
    assert target.exists()


def test_set_npm_cache_by_npmrc_appends_cache_line(monkeypatch, tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    npmrc = home / ".npmrc"
    npmrc.write_text("registry=https://example.test/\n", encoding="utf-8")
    target = tmp_path / "npm-cache"
    monkeypatch.setattr(Path, "home", lambda: home)
    service = CacheMigrationService()

    ok, message = service.set_npm_cache_by_npmrc(str(target))

    assert ok, message
    assert npmrc.read_text(encoding="utf-8").splitlines()[-1] == f"cache={target.resolve(strict=False)}"


def test_get_default_old_npm_cache_paths(monkeypatch, tmp_path: Path) -> None:
    home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", lambda: home)
    service = CacheMigrationService()

    paths = service.get_default_old_npm_cache_paths()

    assert paths == [
        home / "AppData" / "Local" / "npm-cache",
        home / "AppData" / "Roaming" / "npm-cache",
    ]


def test_delete_directory_deletes_only_npm_cache(monkeypatch, tmp_path: Path) -> None:
    home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", lambda: home)
    cache = tmp_path / "somewhere" / "npm-cache"
    cache.mkdir(parents=True)
    (cache / "data.bin").write_bytes(b"abc")
    service = CacheMigrationService()

    ok, message = service.delete_directory(cache)

    assert ok, message
    assert not cache.exists()


def test_delete_directory_refuses_node_modules(monkeypatch, tmp_path: Path) -> None:
    home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", lambda: home)
    node_modules = tmp_path / "project" / "node_modules" / "npm-cache"
    node_modules.mkdir(parents=True)
    service = CacheMigrationService()

    ok, message = service.delete_directory(node_modules)

    assert not ok
    assert "node_modules" in message
    assert node_modules.exists()

