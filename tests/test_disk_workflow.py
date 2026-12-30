from __future__ import annotations

import csv
import os
from pathlib import Path
from threading import Event
from urllib.error import URLError

import pytest

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox

from cleanpilot.core.disk_advice import DiskPolicy, PROTECTED, verified_info, verify_folder_contents
from cleanpilot.core.disk_usage import DiskEntry, ScanCancelled, parse_windirstat_csv, scan_local
from cleanpilot.core import recycle_worker
from cleanpilot.services.disk_model import ModelConfig, explain, request_json, summary
from cleanpilot.services import disk_model
from cleanpilot.ui.disk_settings import DiskSettings, read_model


@pytest.mark.parametrize("address", ["http://192.168.1.10:11434", "http://[fd00::10]:11434/v1", "http://ollama.home:11434/v1/"])
def test_ollama_accepts_remote_servers(address):
    config = ModelConfig("ollama", address, "llama")
    assert config.enabled and not config.on_this_computer
    assert config.base_url() == address.rstrip("/").removesuffix("/v1") + "/v1"
    assert ModelConfig("ollama", "http://127.0.0.1:11434", "llama").on_this_computer


@pytest.mark.parametrize("address", ["http://0.0.0.0:11434", "http://192.168.1.999:11434", "http://192.168.1.10:99999", "ftp://192.168.1.10"])
def test_ollama_rejects_invalid_endpoints(address):
    assert not ModelConfig("ollama", address, "llama").enabled


def test_compatible_model_save_and_reopen(monkeypatch, tmp_path):
    import sys
    from types import SimpleNamespace

    credential = {}

    def write(value, _flags):
        credential.update(value)
        # Win32 CredWrite accepts text while CredRead returns the raw UTF-16 bytes.
        credential["CredentialBlob"] = value["CredentialBlob"].encode("utf-16-le")

    monkeypatch.setitem(sys.modules, "pywintypes", SimpleNamespace(error=OSError))
    monkeypatch.setitem(sys.modules, "win32cred", SimpleNamespace(CRED_TYPE_GENERIC=1, CRED_PERSIST_LOCAL_MACHINE=2,
                         CredWrite=write, CredRead=lambda *_: credential))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "settings.ini"
    settings = QSettings(str(path), QSettings.Format.IniFormat)
    dialog = DiskSettings(settings, ModelConfig())
    dialog.provider.setCurrentIndex(dialog.provider.findData("compatible"))
    dialog.address.setText("https://example.invalid/v1")
    dialog.key.setText("fake-key")
    dialog.request_done(["test-model"])
    dialog.buttons.button(QDialogButtonBox.StandardButton.Save).click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    reloaded = read_model(QSettings(str(path), QSettings.Format.IniFormat))
    assert reloaded == ModelConfig("compatible", "https://example.invalid/v1", "test-model", "fake-key")
    assert "fake-key" not in path.read_text(encoding="utf-8")
    reopened = DiskSettings(settings, reloaded)
    assert reopened.provider.currentData() == "compatible" and reopened.model.currentText() == "test-model"
    credential.clear()
    credential["CredentialBlob"] = b"legacy-key"
    assert disk_model.load_key() == "legacy-key"


def test_import_localized_windirstat_report(tmp_path):
    report = tmp_path / "scan.csv"
    with report.open("w", encoding="utf-8-sig", newline="") as stream:
        csv.writer(stream).writerows([
            ["名称", "文件", "文件夹", "逻辑大小", "实际大小", "属性", "更新时间", "标记", "标识"],
            ["C:\\", 2, 1, 24, 8192, "", "", "0x02", "0x0"],
            [r"C:\folder", 1, 0, 20, 4096, "", "", "0x04", "0x1"],
            [r"C:\folder\config", 0, 0, 20, 4096, "A", "", "0x08", "0x2"],
            [r"C:\system.dat", 0, 0, 4, 4096, "A", "", "0x4008", "0x3"],
        ])
    scan = parse_windirstat_csv(report, Path("C:/"), Event())
    assert scan.partial
    folder, file = scan.root.children
    assert folder.name == "folder" and folder.size == 4096
    assert folder.children[0].file_id == 2
    assert file.blocked


def test_local_scan_sorts_sizes_and_cancels(tmp_path):
    (tmp_path / "first.bin").write_bytes(b"a")
    (tmp_path / "second.bin").write_bytes(b"abc")
    stop = Event()
    result = scan_local(tmp_path, stop, lambda _: None)
    assert [entry.name for entry in result.root.children] == ["second.bin", "first.bin"]
    assert result.root.size == 4
    stop.set()
    with pytest.raises(ScanCancelled):
        scan_local(tmp_path, stop, lambda _: None)


@pytest.mark.skipif(os.name != "nt", reason="Windows cache policy")
def test_manual_recycling_and_cache_filter_are_independent(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    cache = tmp_path / "Temp"
    cache.mkdir()
    file = cache / "cache.bin"
    file.write_bytes(b"cache")
    docs = tmp_path / "Documents"
    docs.mkdir()
    (docs / "private.txt").write_bytes(b"private")
    scan = scan_local(tmp_path, Event(), lambda _: None)
    policy = DiskPolicy()
    assert not policy.selectable(scan.root)
    assert not policy.selectable(next(item for item in scan.root.children if item.name == "Temp"))
    folder = next(item for item in scan.root.children if item.name == "Documents")
    assert policy.selectable(folder) and policy.selectable(folder.children[0])
    group, = policy.cleanup_groups(scan.root)
    assert group.name == "Temp" and policy.can_empty(group)
    entry, = group.children
    assert entry.name == "cache.bin"
    assert verified_info(entry, policy).st_size == 5
    before = file.stat()
    os.utime(file, ns=(before.st_atime_ns, before.st_mtime_ns + 2_000_000_000))
    with pytest.raises(ValueError, match="重新扫描"):
        verified_info(entry, policy)


@pytest.mark.skipif(os.name != "nt", reason="Windows recycling policy")
def test_manual_folder_recycling_rejects_new_files_and_protected_paths(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    folder_path = tmp_path / "Archives"
    folder_path.mkdir()
    (folder_path / "old.zip").write_bytes(b"old")
    root = scan_local(tmp_path, Event(), lambda _: None).root
    folder, = root.children
    policy = DiskPolicy()
    assert policy.selectable(folder)
    verify_folder_contents(folder, policy)
    (folder_path / "new.zip").write_bytes(b"new")
    with pytest.raises(ValueError, match="重新扫描"):
        verify_folder_contents(folder, policy)
    system = DiskEntry("Windows", True, parent=DiskEntry("C:\\", True))
    assert not policy.selectable(system)
    assert not policy.selectable(DiskEntry("file.dll", False, parent=system))
    assert not policy.selectable(DiskEntry("link", True, blocked=True, parent=root))


def test_system_protection_uses_actual_locations(monkeypatch):
    monkeypatch.setenv("SystemDrive", "C:")
    monkeypatch.setenv("SystemRoot", r"C:\Windows")
    monkeypatch.setenv("ProgramFiles", r"E:\Installed Apps")
    policy = DiskPolicy()
    for drive, directory, protected in (
        ("D:", "Recovery", False), ("D:", "Windows", False), ("C:", "Windows", True),
        ("E:", "Installed Apps", True), ("D:", "$Recycle.Bin", True),
    ):
        parent = DiskEntry(drive + "\\" + directory, True)
        entry = DiskEntry("download.iso", False, parent=parent)
        assert (policy.classify(entry) == PROTECTED) is protected
        assert policy.selectable(entry) is not protected


def test_online_summary_omits_paths_and_replies_use_item_ids(monkeypatch, tmp_path):
    (tmp_path / "private-file.pdf").write_bytes(b"x")
    root = scan_local(tmp_path, Event(), lambda _: None).root
    item, = root.children
    payload = summary([(item, DiskPolicy().classify(item))], local=False)
    assert str(tmp_path) not in payload and "private-file" not in payload
    assert '"extension": ".pdf"' in payload
    with_path = summary([(item, DiskPolicy().classify(item))], local=False, include_paths=True)
    assert "private-file" not in with_path and "<文件>.pdf" in with_path
    config = ModelConfig("compatible", "https://models.example/v1", "test")
    monkeypatch.setattr("cleanpilot.services.disk_model.chat", lambda *_: '[{"id":1,"what":"用途","action":"核实","impact":"影响"}]')
    assert explain(config, payload, 1) == [("用途", "核实", "影响")]
    assert not ModelConfig().enabled
    assert not ModelConfig("compatible", "http://models.example/v1", "test").enabled


def test_model_timeout_is_distinguished_from_connection_refused(monkeypatch):
    class Offline:
        def open(self, request, timeout):
            raise URLError(TimeoutError())

    monkeypatch.setattr("cleanpilot.services.disk_model.build_opener", lambda *_: Offline())
    config = ModelConfig("ollama", "http://127.0.0.1:11434", "test")
    with pytest.raises(ValueError, match="回复超时（90 秒）"):
        request_json(config, "/chat/completions", {}, timeout=90)


@pytest.mark.parametrize("cancelled", [False, True])
def test_recycle_worker_can_wait_past_old_timeout_or_be_stopped(monkeypatch, tmp_path, cancelled):
    elapsed = 0
    stop = Event()

    def wait(seconds):
        nonlocal elapsed
        elapsed += 10
        if cancelled and elapsed >= 40:
            stop.set()
        return stop.is_set()

    class Process:
        killed = False
        waited = False
        returncode = 0

        def poll(self):
            return None if elapsed < 50 else self.returncode

        def kill(self):
            self.killed = True

        def wait(self):
            self.waited = True

    process = Process()
    monkeypatch.setattr(recycle_worker, "app_data_dir", lambda: tmp_path)
    monkeypatch.setattr(recycle_worker.subprocess, "Popen", lambda *_args, **_options: process)
    monkeypatch.setattr(stop, "wait", wait)
    result = recycle_worker.submit_recycle_batch(["example"], stop)
    if cancelled:
        assert "停止" in result and process.killed
        assert elapsed == 40
    else:
        assert result is None and not process.killed
        assert elapsed == 50
    assert process.waited


@pytest.mark.parametrize("target", [None, "", "C:", r"C:\Users", r"\\server\share"])
def test_empty_recycle_bin_rejects_non_drive_roots(target):
    with pytest.raises(ValueError, match="盘符"):
        recycle_worker.empty_recycle_bin(target)


@pytest.mark.skipif(os.name != "nt", reason="Windows Shell")
@pytest.mark.parametrize(("count", "result"), [(0, 0), (3, 0), (3, -2147024891)])
def test_empty_recycle_bin_targets_only_requested_drive(monkeypatch, count, result):
    from ctypes import windll

    from win32com.shell import shell, shellcon

    root = "D:\\"
    queries, emptied = [], []

    def query(path):
        queries.append(path)
        return count * 4096, count

    def empty(*args):
        emptied.append(args)
        return result

    monkeypatch.setattr(shell, "SHQueryRecycleBin", query)
    monkeypatch.setattr(windll.shell32, "SHEmptyRecycleBinW", empty)
    if result < 0:
        with pytest.raises(OSError, match="0x80070005"):
            recycle_worker.empty_recycle_bin(root)
    else:
        assert recycle_worker.empty_recycle_bin(root) == bool(count)
    assert queries == [root]
    flags = shellcon.SHERB_NOCONFIRMATION | shellcon.SHERB_NOPROGRESSUI | shellcon.SHERB_NOSOUND
    assert emptied == ([(None, root, flags)] if count else [])
