from __future__ import annotations

from types import SimpleNamespace

import pytest

from cleanpilot.core import junction_utils
from cleanpilot.core.junction_utils import JunctionError, create_junction, is_junction, remove_junction


def test_is_junction_false_for_normal_directory(tmp_path) -> None:
    directory = tmp_path / "normal"
    directory.mkdir()

    assert not is_junction(directory)


def test_create_junction_invokes_mklink(monkeypatch, tmp_path) -> None:
    calls = []

    def fake_run(command, capture_output, text, shell):
        calls.append(command)
        return SimpleNamespace(returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(junction_utils.subprocess, "run", fake_run)

    create_junction(tmp_path / "source", tmp_path / "target")

    assert calls
    assert calls[0][:4] == ["cmd", "/c", "mklink", "/J"]


def test_create_junction_failure_raises(monkeypatch, tmp_path) -> None:
    def fake_run(command, capture_output, text, shell):
        return SimpleNamespace(returncode=1, stdout="", stderr="failed")

    monkeypatch.setattr(junction_utils.subprocess, "run", fake_run)

    with pytest.raises(JunctionError):
        create_junction(tmp_path / "source", tmp_path / "target")


def test_remove_junction_refuses_non_junction(monkeypatch, tmp_path) -> None:
    directory = tmp_path / "normal"
    directory.mkdir()
    monkeypatch.setattr(junction_utils, "is_junction", lambda path: False)

    with pytest.raises(JunctionError):
        remove_junction(directory)
