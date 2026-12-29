from __future__ import annotations

import csv
import os
from pathlib import Path
from threading import Event
from urllib.error import URLError

import pytest

from cleanpilot.core.disk_advice import DiskPolicy, verified_info, verify_folder_contents
from cleanpilot.core.disk_usage import DiskEntry, ScanCancelled, parse_windirstat_csv, scan_local
from cleanpilot.core import recycle_worker
from cleanpilot.services.disk_model import ModelConfig, explain, request_json, summary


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
def test_unresponsive_recycle_worker_is_stopped(monkeypatch, tmp_path, cancelled):
    class Process:
        killed = False
        waited = False

        def poll(self):
            return None

        def kill(self):
            self.killed = True

        def wait(self):
            self.waited = True

    process = Process()
    monkeypatch.setattr(recycle_worker, "app_data_dir", lambda: tmp_path)
    monkeypatch.setattr(recycle_worker.subprocess, "Popen", lambda *_args, **_options: process)
    stop = Event()
    if cancelled:
        stop.set()
    result = recycle_worker.submit_recycle_batch(["example"], stop, timeout=0)
    assert ("停止" if cancelled else "未响应") in result
    assert process.killed and process.waited
