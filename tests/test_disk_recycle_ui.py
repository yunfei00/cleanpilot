from __future__ import annotations

import os
import json
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QItemSelectionModel, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from cleanpilot.core.disk_usage import DiskEntry, DiskScan, scan_local
from cleanpilot.services.disk_model import ModelConfig
from cleanpilot.ui import disk_window
from cleanpilot.ui.disk_tree import CAN_EMPTY, CAN_RECYCLE


@pytest.mark.skipif(os.name != "nt", reason="Windows Recycle Bin")
def test_empty_recycle_bin_confirms_scope_and_runs_in_background(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setattr(disk_window, "read_model", lambda _: ModelConfig())
    app = QApplication.instance() or QApplication([])
    window = disk_window.DiskWindow()
    target = r"C:\Users\Example\AppData\Local\Temp"
    window.drives.addItem(target, target)
    window.drives.setCurrentIndex(window.drives.count() - 1)
    chosen = QMessageBox.StandardButton.No
    release = Event()

    def confirm(_window, title, text, _buttons, default):
        assert title == "清空回收站" and "C: " in text and "永久删除" in text
        assert default == QMessageBox.StandardButton.No
        return chosen

    def empty(root):
        assert root == "C:\\"
        assert release.wait(3)
        return True

    monkeypatch.setattr(QMessageBox, "warning", confirm)
    monkeypatch.setattr(disk_window, "empty_recycle_bin", empty)
    try:
        assert window.empty_trash.isEnabled() and not window.trash.isEnabled()
        window.empty_trash.click()
        assert window.task is None and window.recycle_notice.text() == ""

        chosen = QMessageBox.StandardButton.Yes
        window.empty_trash.click()
        assert window.task is not None and not window.empty_trash.isEnabled()
        assert window.recycle_timer.isActive()
        release.set()
    finally:
        release.set()
        deadline = monotonic() + 3
        while window.task is not None and monotonic() < deadline:
            app.processEvents()
            sleep(.01)
        window.close()
    assert window.task is None and window.empty_trash.isEnabled()
    assert not window.recycle_timer.isActive()
    assert window.recycle_notice.text() == "C: 回收站已清空"


def test_recycle_elapsed_is_cumulative_across_batch_progress(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setattr(disk_window, "read_model", lambda _: ModelConfig())
    now = 100.0
    monkeypatch.setattr(disk_window, "time", SimpleNamespace(monotonic=lambda: now))
    app = QApplication.instance() or QApplication([])
    window = disk_window.DiskWindow()
    window.recycle_stop = Event()
    try:
        window.start_recycle_clock()
        assert window.recycle_elapsed.text() == "已用时 00:00"
        now = 140
        window.recycle_timer.timeout.emit()
        window.recycle_progress("Windows 正在准备或移动 · 已处理 32 / 65")
        assert window.recycle_elapsed.text() == "已用时 00:40"
        now = 162
        window.recycle_progress("Windows 正在准备或移动 · 已处理 64 / 65")
        window.recycle_timer.timeout.emit()
        assert window.recycle_elapsed.text() == "已用时 01:02"
        assert window.recycle_notice.text().endswith("64 / 65")
    finally:
        window.recycle_timer.stop()
        window.close()


def test_remote_explanation_sends_redacted_path_without_dialog(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    config = ModelConfig("compatible", "https://example.invalid/v1", "test-model")
    monkeypatch.setattr(disk_window, "read_model", lambda _: config)
    app = QApplication.instance() or QApplication([])
    window = disk_window.DiskWindow()
    directory = DiskEntry(r"C:\Users\SampleUser\Downloads", True)
    window.current = DiskEntry("private-file.zip", False, logical=4096, parent=directory)

    def start_task(operation, complete, **_options):
        complete(operation(lambda _: None))

    def explain(received_config, payload, count):
        assert received_config == config and count == 1
        assert json.loads(payload)[0]["path"] == r"<磁盘>\Users\<用户>\Downloads\<文件>.zip"
        assert app.activeModalWidget() is None
        return [("用途", "建议", "影响")]

    monkeypatch.setenv("USERPROFILE", r"C:\Users\DifferentUser")
    monkeypatch.setattr(window, "start_task", start_task)
    monkeypatch.setattr(disk_window, "explain", explain)
    try:
        window.explain_selected()
        assert window.what.text() == "用途"
    finally:
        window.close()


@pytest.mark.skipif(os.name != "nt", reason="Windows cache policy")
def test_recycle_checked_rows_and_row_action_without_dialog(monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(disk_window, "read_model", lambda _: ModelConfig())
    app = QApplication.instance() or QApplication([])
    window = disk_window.DiskWindow()
    cache = tmp_path / "Temp"
    cache.mkdir()
    for count in range(1, 6):
        (cache / f"cache-{count}.bin").write_bytes(b"x" * count)
    (tmp_path / "private.txt").write_text("personal", encoding="utf-8")
    moved = []

    def fake_recycle(selected, _policy, **_options):
        moved.append(list(selected))
        return list(selected), []

    def finish():
        end = monotonic() + 3
        while window.task and monotonic() < end:
            app.processEvents()
            sleep(.01)
        assert window.task is None
        assert app.activeModalWidget() is None

    monkeypatch.setattr(disk_window, "recycle_entries", fake_recycle)
    window.scan = scan_local(tmp_path, Event(), lambda _: None)
    window.candidates = list(window.policy.cleanup_groups(window.scan.root))
    window.set_filter(True)
    window.show()
    app.processEvents()
    try:
        group, = window.candidates
        assert window.model.index(0, 0).data() == "用户临时文件"
        assert not window.trash.isEnabled()
        window.tree.expand(window.model.index_for_entry(group))
        app.processEvents()
        for row in (0, 1):
            index = window.model.index(row, 0, window.model.index_for_entry(group))
            rect = window.tree.visualRect(index)
            QTest.mouseClick(window.tree.viewport(), Qt.MouseButton.LeftButton, pos=rect.topLeft() + QPoint(9, rect.height() // 2))
            assert index.data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked
        app.processEvents()
        window.grab()
        window.trash.click()
        finish()
        assert len(moved[0]) == 2

        index = window.model.index(0, 3, window.model.index_for_entry(group))
        QTest.mouseClick(window.tree.viewport(), Qt.MouseButton.LeftButton, pos=window.tree.visualRect(index).center())
        finish()
        assert len(moved[1]) == 1

        selection = window.tree.selectionModel()
        for row in (0, 1):
            selection.select(window.model.index(row, 0, window.model.index_for_entry(group)),
                             QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        window.trash.click()
        finish()
        assert len(moved[2]) == 2
        assert not window.candidates
        assert (tmp_path / "private.txt").is_file()

        window.set_filter(False)
        index = next(window.model.index(row, 0) for row in range(window.model.rowCount())
                     if window.model.index(row, 0).data() == "private.txt")
        assert window.model.index(index.row(), 3).data(CAN_RECYCLE)
        assert window.model.setData(index, Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
        assert window.trash.isEnabled()
        window.trash.click()
        finish()
        assert [entry.name for entry in moved[3]] == ["private.txt"]
    finally:
        window.close()


@pytest.mark.skipif(os.name != "nt", reason="Windows cache policy")
def test_empty_temp_from_parent_row_preserves_root_and_reports_skipped(monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(disk_window, "read_model", lambda _: ModelConfig())
    temp = tmp_path / "Temp"
    nested = temp / "cache-dir"
    nested.mkdir(parents=True)
    (nested / "data.bin").write_bytes(b"sample")
    (temp / "unused.tmp").write_bytes(b"unused")
    (temp / "locked.tmp").write_bytes(b"locked")
    app = QApplication.instance() or QApplication([])
    window = disk_window.DiskWindow()
    window.scan = scan_local(tmp_path, Event(), lambda _: None)
    window.candidates = list(window.policy.cleanup_groups(window.scan.root))
    temp_entry, = window.scan.root.children

    def fake_recycle(selected, _policy, **_options):
        assert set(selected) == set(temp_entry.children)
        return ([entry for entry in selected if entry.name != "locked.tmp"],
                [(entry, "占用中") for entry in selected if entry.name == "locked.tmp"])

    monkeypatch.setattr(disk_window, "recycle_entries", fake_recycle)
    window.set_filter(True)
    window.show()
    app.processEvents()
    try:
        action = window.model.index(0, 3)
        assert action.data(CAN_EMPTY) and not action.data(CAN_RECYCLE)
        assert not window.tree.isExpanded(window.model.index(0, 0))
        QTest.mouseClick(window.tree.viewport(), Qt.MouseButton.LeftButton, pos=window.tree.visualRect(action).center())
        end = monotonic() + 3
        while window.task and monotonic() < end:
            app.processEvents()
            sleep(.01)
        assert window.task is None and app.activeModalWidget() is None
        assert temp.is_dir() and window.scan.root.children == [temp_entry]
        assert [entry.name for entry in temp_entry.children] == ["locked.tmp"]
        assert window.candidates == [temp_entry]
        assert not window.tree.isExpanded(window.model.index_for_entry(temp_entry))
        assert "跳过 1 项" in window.recycle_notice.text()
    finally:
        window.close()


@pytest.mark.skipif(os.name != "nt", reason="Windows cache policy")
def test_recycle_keeps_expanded_folders_current_item_and_scroll(monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(disk_window, "read_model", lambda _: ModelConfig())
    temp = tmp_path / "Temp"
    nested = temp / "folder"
    nested.mkdir(parents=True)
    for number in range(55):
        (nested / f"{number:02}.tmp").write_bytes(b"test")
    app = QApplication.instance() or QApplication([])
    window = disk_window.DiskWindow()
    window.scan = scan_local(tmp_path, Event(), lambda _: None)
    temp_entry, = window.scan.root.children
    folder_entry, = temp_entry.children
    removed = folder_entry.children[0]
    selected = folder_entry.children[29]
    monkeypatch.setattr(disk_window, "recycle_entries", lambda entries, _policy, **_: (list(entries), []))
    window.refresh_tree()
    window.show()
    app.processEvents()
    try:
        for entry in (temp_entry, folder_entry):
            window.tree.expand(window.model.index_for_entry(entry))
            app.processEvents()
        idx = window.model.index_for_entry(selected)
        window.tree.setCurrentIndex(idx)
        window.tree.scrollTo(idx)
        app.processEvents()
        previous_top = window.tree.visualRect(idx).top()
        window.recycle_one(removed)
        end = monotonic() + 3
        while window.task and monotonic() < end:
            app.processEvents()
            sleep(.01)
        assert window.task is None
        assert all(window.tree.isExpanded(window.model.index_for_entry(entry)) for entry in (temp_entry, folder_entry))
        assert window.current is selected and removed not in folder_entry.children
        assert window.tree.visualRect(window.model.index_for_entry(selected)).top() == previous_top
    finally:
        window.close()


@pytest.mark.skipif(os.name != "nt", reason="Windows cache policy")
def test_checkbox_and_actual_shift_range_are_both_recycled(monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(disk_window, "read_model", lambda _: ModelConfig())
    cache = tmp_path / "Temp"
    cache.mkdir()
    for index in range(5):
        (cache / f"{index}.tmp").write_text("sample")
    app = QApplication.instance() or QApplication([])
    window = disk_window.DiskWindow()
    window.scan = scan_local(tmp_path, Event(), lambda _: None)
    window.candidates = list(window.policy.cleanup_groups(window.scan.root))
    captured = []

    def fake_recycle(items, _policy, **_options):
        captured.extend(entry.name for entry in items)
        return list(items), []

    monkeypatch.setattr(disk_window, "recycle_entries", fake_recycle)
    window.set_filter(True)
    window.show()
    app.processEvents()
    try:
        parent = window.model.index(0, 0)
        window.tree.expand(parent)
        app.processEvents()
        box_index = window.model.index(0, 0, parent)
        box = window.tree.itemDelegate().checkbox_rect(window.tree.visualRect(box_index))
        QTest.mouseClick(window.tree.viewport(), Qt.MouseButton.LeftButton, pos=box.center())
        assert box_index.data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked
        for row, modifiers in ((1, Qt.KeyboardModifier.NoModifier), (3, Qt.KeyboardModifier.ShiftModifier)):
            rect = window.tree.visualRect(window.model.index(row, 0, parent))
            QTest.mouseClick(window.tree.viewport(), Qt.MouseButton.LeftButton, modifiers, rect.center())
        assert [entry.name for entry in window.selected_for_recycle()] == ["0.tmp", "1.tmp", "2.tmp", "3.tmp"]
        window.trash.click()
        end = monotonic() + 3
        while window.task and monotonic() < end:
            app.processEvents()
            sleep(.01)
        assert captured == ["0.tmp", "1.tmp", "2.tmp", "3.tmp"]
        assert window.task is None
    finally:
        window.close()


def test_large_files_view_sorts_and_filters_logical_size(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("SystemDrive", "C:")
    monkeypatch.setattr(disk_window, "read_model", lambda _: ModelConfig())
    app = QApplication.instance() or QApplication([])
    window = disk_window.DiskWindow()
    mib = 1024**2
    root = DiskEntry("D:\\", True)
    folder = DiskEntry("Recovery", True, logical=1000 * mib, parent=root)
    large = DiskEntry("large.iso", False, logical=200 * mib, allocated=mib, parent=folder)
    protected = DiskEntry("pagefile.sys", False, logical=110 * mib, parent=root)
    middle = DiskEntry("middle.zip", False, logical=101 * mib, allocated=300 * mib, parent=root)
    equal = DiskEntry("equal.bin", False, logical=100 * mib, parent=root)
    folder.children = [large]
    root.children = [folder, middle, equal, protected]
    window.scan = DiskScan(root, "test")
    window.files = sorted((middle, large, equal, protected), key=window.file_order)
    window.files_button.click()
    clicks = []
    window.tree.itemDelegate().recycle_requested.connect(clicks.append)
    monkeypatch.setattr(window, "recycle", lambda *_args, **_kwargs: None)
    window.show()
    app.processEvents()
    try:
        assert window.model.top == [large, protected, middle, equal]
        assert window.model.index(0, 1).data().startswith("200")
        assert window.model.index(0, 3).data(CAN_RECYCLE)
        assert window.model.index(0, 0).data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Unchecked
        assert not window.model.index(1, 3).data(CAN_RECYCLE)
        assert "系统" in window.model.index(1, 3).data(Qt.ItemDataRole.ToolTipRole)
        for row in (1, 0):
            rect = window.tree.visualRect(window.model.index(row, 3))
            QTest.mouseClick(window.tree.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
        assert clicks == [large]
        window.large_size_filter.setCurrentIndex(1)
        assert window.model.top == [large, protected, middle]
    finally:
        window.close()
