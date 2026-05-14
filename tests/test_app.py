from __future__ import annotations

import cleanpilot.app as app_module


def test_load_stylesheet_from_source_tree() -> None:
    stylesheet = app_module.load_stylesheet()

    assert "QMainWindow" in stylesheet
    assert "QListWidget#Navigation" in stylesheet


def test_load_stylesheet_from_pyinstaller_bundle(monkeypatch, tmp_path) -> None:
    bundled_qss = tmp_path / "cleanpilot" / "resources" / "app.qss"
    bundled_qss.parent.mkdir(parents=True)
    bundled_qss.write_text("QMainWindow { color: red; }", encoding="utf-8")
    monkeypatch.setattr(app_module, "__file__", str(tmp_path / "missing" / "app.py"))
    monkeypatch.setattr(app_module.sys, "_MEIPASS", str(tmp_path), raising=False)

    stylesheet = app_module.load_stylesheet()

    assert stylesheet == "QMainWindow { color: red; }"
