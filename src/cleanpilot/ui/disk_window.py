from __future__ import annotations

import heapq
import os
import shutil
import time
from itertools import chain, islice, takewhile
from pathlib import Path
from threading import Event

from PySide6.QtCore import QDir, QItemSelectionModel, QPoint, QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QTextOption
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QFileDialog, QFrame,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow, QMessageBox,
    QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSplitter, QStyle,
    QVBoxLayout, QWidget,
)

from cleanpilot.core.disk_advice import DiskPolicy, fingerprint, recycle_entries, verified_info
from cleanpilot.core.disk_usage import DiskEntry, DiskScan, ScanCancelled, scan_disk, sort_entries
from cleanpilot.core.recycle_worker import empty_recycle_bin, recycle_bin_root
from cleanpilot.core.size_utils import format_bytes
from cleanpilot.services.disk_model import explain, summary
from cleanpilot.ui.disk_settings import DiskSettings, Task, read_model
from cleanpilot.ui.disk_tree import COLORS, DiskTreeModel, DiskTreeView, DiskUsageDelegate


LARGE_FILE_THRESHOLD = 100 * 1024**2


def label(text="", role="", wrap=False):
    widget = QLabel(text)
    widget.setObjectName(role)
    widget.setWordWrap(wrap)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    return widget


def button(text, callback, role=""):
    widget = QPushButton(text)
    widget.setObjectName(role)
    widget.clicked.connect(callback)
    return widget


class DiskWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("CleanPilot · 磁盘清理助手")
        self.resize(1220, 790)
        self.setMinimumSize(880, 630)
        self.settings = QSettings()
        self.config = read_model(self.settings)
        self.policy = DiskPolicy()
        self.scan: DiskScan | None = None
        self.current: DiskEntry | None = None
        self.task: Task | None = None
        self.stop: Event | None = None
        self.recycle_stop: Event | None = None
        self.recycle_started: float | None = None
        self.recycle_timer = QTimer(self, interval=1000)
        self.recycle_timer.timeout.connect(self.update_recycle_elapsed)
        self.expanded_entries: set[DiskEntry] = set()
        self.answers: dict[DiskEntry, tuple[str, str, str]] = {}
        self.clean_only = False
        self.files_only = False
        self.files: list[DiskEntry] = []
        self.candidates: list[DiskEntry] = []
        self.search_timer = QTimer(self, singleShot=True, interval=260)
        self.search_timer.timeout.connect(self.refresh_tree)
        self.search_slice = QTimer(self, interval=0)
        self.search_slice.timeout.connect(self.search_step)
        self.search_source = iter(())
        self.search_query = ""
        self.search_hits = []
        central = QWidget(objectName="DiskCanvas")
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(24, 18, 24, 16)
        layout.setSpacing(12)

        top = QHBoxLayout()
        icon = label("CP", "DiskBrandIcon")
        icon.setFixedSize(36, 36)
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top.addWidget(icon)
        top.addWidget(label("CleanPilot", "DiskHeading"))
        top.addStretch()
        self.settings_button = button("设置", self.open_settings)
        self.settings_button.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_FileDialogDetailedView))
        top.addWidget(self.settings_button)
        layout.addLayout(top)

        overview = QFrame(objectName="DiskSurface")
        stats = QVBoxLayout(overview)
        stats.setContentsMargins(18, 13, 18, 13)
        stats.setSpacing(8)
        controls = QHBoxLayout()
        controls.addWidget(label("磁盘占用", "DiskHeading"))
        controls.addStretch()
        self.drives = QComboBox()
        self.drives.setMinimumWidth(132)
        self.drives.setMaximumWidth(310)
        for drive in QDir.drives():
            path = str(Path(drive.absoluteFilePath()))
            self.drives.addItem(path[:2] + (" 系统盘" if path[:2].casefold() == os.environ.get("SystemDrive", "C:").casefold() else ""), path)
        self.folder_button = button("选择文件夹…", self.pick_folder)
        self.scan_button = button("开始扫描", self.start_scan, "DiskPrimary")
        for widget in (self.drives, self.folder_button, self.scan_button):
            controls.addWidget(widget)
        stats.addLayout(controls)
        values = QHBoxLayout()
        self.capacity = label(role="DiskStrong")
        self.status = label("尚未扫描", "DiskMuted")
        self.status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.status.setWordWrap(True)
        values.addWidget(self.capacity)
        values.addWidget(self.status, 1)
        stats.addLayout(values)
        self.usage = QProgressBar()
        self.usage.setRange(0, 1000)
        self.usage.setTextVisible(False)
        self.usage.setFixedHeight(8)
        stats.addWidget(self.usage)
        layout.addWidget(overview)

        splitter = QSplitter()
        splitter.setHandleWidth(12)
        splitter.setChildrenCollapsible(False)
        listing = QFrame(objectName="DiskSurface")
        left = QVBoxLayout(listing)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(0)
        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(12, 10, 12, 10)
        self.all_button = button("全部项目", lambda: self.set_filter(False), "DiskFilter")
        self.clean_button = button("可清理项", lambda: self.set_filter(True), "DiskFilter")
        self.files_button = button("大文件", lambda: self.set_filter(False, files_only=True), "DiskFilter")
        for toggle in (self.all_button, self.clean_button, self.files_button):
            toggle.setCheckable(True)
            toolbar.addWidget(toggle)
        self.all_button.setChecked(True)
        self.large_size_filter = QComboBox()
        self.large_size_filter.addItems(["按大小降序", "大于 100 MB"])
        self.large_size_filter.hide()
        self.large_size_filter.currentIndexChanged.connect(self.refresh_tree)
        toolbar.addWidget(self.large_size_filter)
        toolbar.addStretch()
        self.search = QLineEdit(placeholderText="搜索目录或文件")
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(220)
        self.search.textChanged.connect(self.queue_search)
        toolbar.addWidget(self.search)
        left.addLayout(toolbar)
        self.tree = DiskTreeView()
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setIndentation(18)
        self.tree.setAllColumnsShowFocus(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tree.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.tree.setMouseTracking(True)
        delegate = DiskUsageDelegate(self.tree)
        delegate.recycle_requested.connect(self.recycle_one)
        self.tree.setItemDelegate(delegate)
        self.model = DiskTreeModel(self.policy, self.refresh_selection, self.status.setText, self.tree)
        self.tree.setModel(self.model)
        self.tree.expanded.connect(lambda index: self.expanded_entries.add(index.internalPointer()))
        self.tree.collapsed.connect(lambda index: self.expanded_entries.discard(index.internalPointer()))
        self.tree.selectionModel().currentChanged.connect(self.selection_changed)
        self.tree.selectionModel().selectionChanged.connect(self.refresh_selection)
        self.tree.doubleClicked.connect(lambda idx: self.open_location() if idx.column() == 0 and not idx.internalPointer().directory else None)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in ((1, 120), (2, 120), (3, 74)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            header.resizeSection(column, width)
        left.addWidget(self.tree)
        self.empty = label("选择磁盘后，点击开始扫描", "DiskMuted", True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        left.addWidget(self.empty, 1)
        splitter.addWidget(listing)

        details = QFrame(objectName="DiskSurface")
        details.setMinimumWidth(306)
        right = QVBoxLayout(details)
        right.setContentsMargins(16, 14, 16, 14)
        right.setSpacing(10)
        right.addWidget(label("选中项详情", "DiskSection"))
        scroll = QScrollArea(widgetResizable=True)
        scroll.setObjectName("DiskAdviceScroll")
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget(objectName="DiskAdviceContent")
        info = QVBoxLayout(content)
        info.setContentsMargins(0, 0, 0, 0)
        info.setSpacing(9)
        self.title = label("请选择一个项目", "DiskTitle", True)
        self.size = label(role="DiskMuted", wrap=True)
        self.path = QPlainTextEdit(readOnly=True, objectName="DiskPath")
        self.path.setWordWrapMode(QTextOption.WrapMode.WrapAnywhere)
        self.path.setFixedHeight(62)
        self.advice_source = label("本地建议", "DiskSection")
        self.tag = label(role="DiskTag", wrap=True)
        self.what = label(role="DiskBody", wrap=True)
        self.action = label(role="DiskBody", wrap=True)
        self.impact = label(role="DiskBody", wrap=True)
        self.what_heading = label("这是什么", "DiskStrong")
        self.action_heading = label("建议怎么处理", "DiskStrong")
        self.impact_heading = label("处理后有什么影响", "DiskStrong")
        self.detail_rows = (self.size, self.path, self.advice_source, self.tag, self.what_heading, self.what,
                            self.action_heading, self.action, self.impact_heading, self.impact)
        for widget in (self.title, *self.detail_rows):
            info.addWidget(widget)
        info.addStretch()
        scroll.setWidget(content)
        right.addWidget(scroll, 1)
        actions = QHBoxLayout()
        self.open_button = button("打开位置", self.open_location)
        self.ai_button = button("AI 解释", self.explain_selected, "DiskPrimary")
        actions.addWidget(self.open_button)
        actions.addWidget(self.ai_button, 1)
        actions.addStretch()
        right.addLayout(actions)
        splitter.addWidget(details)
        splitter.setSizes([795, 360])
        splitter.setStretchFactor(0, 2)
        layout.addWidget(splitter, 1)

        footer = QHBoxLayout()
        self.selection = label("已选 0 项", "DiskMuted")
        self.recycle_notice = label(role="DiskMuted", wrap=True)
        self.recycle_elapsed = label(role="DiskMuted")
        self.recycle_elapsed.setFixedWidth(self.recycle_elapsed.fontMetrics().horizontalAdvance("已用时 00:00:00") + 6)
        self.recycle_elapsed.hide()
        footer.addWidget(self.selection)
        footer.addWidget(self.recycle_notice, 1)
        footer.addWidget(self.recycle_elapsed)
        self.trash = button("移到回收站", self.recycle_selected, "DiskPrimary")
        self.empty_trash = button("清空回收站", self.empty_selected_recycle_bin)
        self.cancel_recycle = button("停止清理", self.stop_recycle)
        self.cancel_recycle.hide()
        footer.addWidget(self.cancel_recycle)
        footer.addWidget(self.trash)
        footer.addWidget(self.empty_trash)
        layout.addLayout(footer)

        previous = self.settings.value("disk/target", os.environ.get("SystemDrive", "C:") + "\\", type=str)
        found = self.drives.findData(previous)
        if found < 0 and Path(previous).is_dir():
            self.drives.addItem(previous, previous)
            found = self.drives.count() - 1
        self.drives.setCurrentIndex(max(0, found))
        self.drives.currentIndexChanged.connect(self.change_target)
        self.refresh_tree()
        self.update_capacity()

    def pick_folder(self):
        path = QFileDialog.getExistingDirectory(self, "选择扫描文件夹", self.drives.currentData() or "")
        if not path:
            return
        path = str(Path(path))
        index = self.drives.findData(path)
        if index < 0:
            self.drives.addItem(path, path)
            index = self.drives.count() - 1
        self.drives.setCurrentIndex(index)

    def change_target(self):
        self.scan = None
        self.candidates = []
        self.files = []
        self.answers.clear()
        self.model.checked.clear()
        self.recycle_notice.clear()
        self.recycle_notice.setToolTip("")
        self.recycle_elapsed.hide()
        self.refresh_tree()
        self.update_capacity()
        self.status.setText("尚未扫描")

    def update_capacity(self):
        try:
            total, used, free = shutil.disk_usage(self.drives.currentData() or "")
            self.usage.setValue(round(1000 * used / max(1, total)))
            self.capacity.setText(f"已用 {format_bytes(used)} / {format_bytes(total)}   ·   可用 {format_bytes(free)}")
        except OSError:
            self.capacity.setText("无法读取磁盘容量")
            self.usage.setValue(0)

    def start_scan(self):
        if self.stop is not None:
            self.stop.set()
            self.scan_button.setEnabled(False)
            self.status.setText("正在取消扫描…")
            return
        target = self.drives.currentData()
        if not target or self.task is not None:
            return
        self.settings.setValue("disk/target", target)
        executable = self.settings.value("disk/windirstat", "", type=str)
        stop = self.stop = Event()
        self.status.setText("正在准备扫描…")
        self.scan_button.setText("取消扫描")
        started = time.monotonic()

        def operation(progress):
            try:
                result = scan_disk(Path(target), executable, stop, progress)
                candidates = list(self.policy.cleanup_groups(result.root))
                sort_entries(candidates)
                files = []
                for entry in result.root.walk():
                    if stop.is_set():
                        return None
                    if not entry.directory:
                        files.append(entry)
                files.sort(key=self.file_order)
                if not stop.is_set():
                    return result, candidates, files, time.monotonic() - started
            except ScanCancelled:
                pass
            return None

        self.start_task(operation, self.scan_finished)

    def scan_finished(self, result):
        if result is None or (self.stop and self.stop.is_set()):
            self.status.setText("扫描已取消")
            return
        self.scan, self.candidates, self.files, elapsed = result
        self.answers.clear()
        self.model.checked.clear()
        self.update_capacity()
        note = " · 部分位置未读取" if self.scan.partial else ""
        self.status.setText(f"{self.scan.source} · {elapsed:.1f} 秒{note}")
        self.status.setToolTip(f"跳过或受限的项目：{self.scan.skipped}" if self.scan.partial else "")
        self.refresh_tree()

    def start_task(self, operation, complete, *, error=None, progress=None):
        self.task = Task(operation, self)
        self.task.result.connect(complete)
        self.task.error.connect(error or self.show_error)
        self.task.progress.connect(progress or self.status.setText)
        self.task.finished.connect(self.task_finished)
        self.set_busy(True)
        self.task.start()

    def show_error(self, message):
        self.status.setText("操作失败")
        box = QMessageBox(QMessageBox.Icon.Warning, "CleanPilot", message, parent=self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.exec()

    def task_finished(self):
        self.task.deleteLater()
        self.task = None
        self.stop = None
        self.recycle_stop = None
        if self.recycle_started is not None:
            self.update_recycle_elapsed()
            self.recycle_timer.stop()
            self.recycle_started = None
        self.cancel_recycle.hide()
        self.scan_button.setText("重新扫描" if self.scan else "开始扫描")
        self.set_busy(False)

    def set_busy(self, busy):
        for widget in (self.settings_button, self.drives, self.folder_button, self.tree, self.search,
                       self.all_button, self.clean_button, self.files_button, self.large_size_filter):
            widget.setEnabled(not busy)
        self.scan_button.setEnabled(not busy or self.stop is not None)
        self.refresh_selection()

    def set_filter(self, clean_only, *, files_only=False):
        self.clean_only = clean_only
        self.files_only = files_only
        self.all_button.setChecked(not clean_only and not files_only)
        self.clean_button.setChecked(clean_only)
        self.files_button.setChecked(files_only)
        self.large_size_filter.setVisible(files_only)
        self.refresh_tree()

    def queue_search(self):
        self.clear_search()
        self.search_timer.start()

    def clear_search(self):
        self.search_slice.stop()
        self.search_source = iter(())
        self.search_hits = []

    @staticmethod
    def search_key(entry):
        return -entry.size, entry.name.casefold()

    @staticmethod
    def file_order(entry):
        return -entry.logical, entry.name.casefold()

    def file_entries(self):
        if self.large_size_filter.currentIndex() == 1:
            return list(takewhile(lambda entry: entry.logical > LARGE_FILE_THRESHOLD, self.files))
        return self.files

    def search_step(self):
        chunk = list(islice(self.search_source, 4096))
        if chunk:
            self.search_hits = heapq.nsmallest(1001, (*self.search_hits, *(
                entry for entry in chunk if self.search_query in entry.name.casefold()
                or self.search_query in self.search_group_names.get(entry, "").casefold()
            )), key=self.file_order if self.files_only else self.search_key)
            return
        self.search.setToolTip("仅显示最大的 1,000 个匹配项" if len(self.search_hits) > 1000 else "")
        entries = self.search_hits[:1000]
        self.clear_search()
        self.show_entries(entries, flat=True)

    def refresh_tree(self):
        self.search_timer.stop()
        self.clear_search()
        query = self.search.text().strip().casefold()
        entries = self.file_entries() if self.files_only else self.candidates if self.clean_only else self.scan.root.children if self.scan else []
        flat = self.files_only
        if self.scan and query:
            self.search_query = query
            self.search_group_names = {group: self.policy.cleanup_group_label(group) for group in entries} if self.clean_only else {}
            if self.clean_only:
                self.search_source = chain.from_iterable(group.walk() for group in entries)
            elif flat:
                self.search_source = iter(entries)
            else:
                self.search_source = self.scan.root.walk()
                next(self.search_source)
            self.show_entries([], flat=True, searching=True)
            self.search_slice.start()
        else:
            self.search.setToolTip("")
            self.show_entries(entries, flat=flat)

    def show_entries(self, entries, flat, searching=False):
        self.expanded_entries.clear()
        self.model.logical_sizes = self.files_only
        self.model.cleanup_groups = self.clean_only
        self.model.show_entries(entries, flat)
        self.tree.setVisible(bool(entries))
        self.empty.setVisible(not entries)
        self.empty.setText("正在搜索…" if searching else "没有匹配的项目" if self.scan else "选择磁盘后，点击开始扫描")
        if entries:
            self.tree.selectionModel().setCurrentIndex(self.model.index(0, 0), QItemSelectionModel.SelectionFlag.NoUpdate)
        else:
            self.current = None
            self.render_details()
        self.refresh_selection()

    def selection_changed(self, index, _previous):
        self.current = index.internalPointer() if index.isValid() else None
        self.render_details()

    def render_details(self):
        entry = self.current
        title = self.model.group_labels.get(entry, entry.name) if entry else "请选择一个项目"
        self.title.setText(title)
        for widget in self.detail_rows:
            widget.setVisible(entry is not None)
        self.open_button.setEnabled(entry is not None)
        self.ai_button.setVisible(self.config.enabled)
        if self.config.enabled:
            self.ai_button.setToolTip("向本机模型发送项目路径和大小" if self.config.on_this_computer
                                      else "向已配置的模型发送脱敏路径和大小")
        self.ai_button.setEnabled(entry is not None and self.task is None)
        if entry is None:
            return
        advice = self.policy.classify(entry)
        self.path.setPlainText(entry.path)
        self.path.setToolTip(entry.path)
        heading = "磁盘占用" if entry.allocated is not None else "文件大小"
        suffix = f" · 文件大小 {format_bytes(entry.logical)}" if entry.allocated is not None and entry.allocated != entry.logical else ""
        self.size.setText(f"{heading} {format_bytes(entry.size)}{suffix}")
        bg, fg = COLORS[advice.status]
        self.tag.setText(advice.status)
        self.tag.setStyleSheet(f"background: {bg}; color: {fg};")
        answer = self.answers.get(entry) if self.config.enabled else None
        self.advice_source.setText("AI 建议" if answer else "本地建议")
        self.ai_button.setText("重新解释" if answer else "AI 解释")
        self.action.setVisible(bool(answer))
        self.action_heading.setVisible(bool(answer))
        self.what.setText(answer[0] if answer else advice.description)
        self.action.setText(answer[1] if answer else "")
        self.impact.setText(answer[2] if answer else advice.impact)

    def refresh_selection(self):
        if not hasattr(self, "trash"):
            return
        entries = self.selected_for_recycle()
        size = format_bytes(sum(entry.size for entry in entries))
        self.selection.setText(f"已选 {len(entries)} 项" + (f" · {size}" if entries else ""))
        self.trash.setEnabled(bool(entries) and self.task is None)
        root = self.selected_recycle_bin_root()
        self.empty_trash.setEnabled(root is not None and self.task is None)
        self.empty_trash.setToolTip(f"清空 {root[:2]} 回收站中的所有项目" if root else "请选择 Windows 盘符")
        self.ai_button.setEnabled(self.current is not None and self.task is None)

    def selected_for_recycle(self):
        # Limit the action to the current view, including items below the fetched rows.
        checked = self.model.checked
        if self.model.flat and checked:
            visible_checks = (entry for entry in self.model.top if entry in checked)
        else:
            visible_checks = iter(checked)
        entries = [*visible_checks, *(
            idx.internalPointer() for idx in self.tree.selectionModel().selectedRows()
            if idx.internalPointer() is not None and self.policy.selectable(idx.internalPointer())
        )]
        entries = list(dict.fromkeys(entries))
        selected = set(entries)
        return [entry for entry in entries if not self.has_selected_ancestor(entry, selected)]

    @staticmethod
    def has_selected_ancestor(entry, selected):
        parent = entry.parent
        while parent is not None:
            if parent in selected:
                return True
            parent = parent.parent
        return False

    def open_location(self):
        if self.current:
            path = Path(self.current.path)
            folder = path if self.current.directory else path.parent
            if folder.is_dir():
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
            else:
                self.status.setText("该位置已不存在或无法访问")

    def open_settings(self):
        dialog = DiskSettings(self.settings, self.config, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            if dialog.config != self.config:
                self.answers.clear()
            self.config = dialog.config
            self.render_details()
            self.refresh_selection()
            self.status.setText(f"模型设置已保存 · {self.config.model}" if self.config.enabled else "设置已保存 · AI 已关闭")

    def explain_selected(self):
        entry = self.current
        if self.task is not None or not self.config.enabled or entry is None:
            return
        config = self.config
        items = [(entry, self.policy.classify(entry))]
        payload = summary(items, local=config.on_this_computer, include_paths=True)
        self.status.setText("正在生成解释…")

        def complete(answers):
            self.answers[entry] = answers[0]
            self.status.setText("已生成解释")
            self.render_details()

        self.start_task(lambda _: explain(config, payload, 1), complete, error=self.status.setText)

    def recycle_selected(self):
        self.recycle(self.selected_for_recycle())

    def selected_recycle_bin_root(self):
        return recycle_bin_root(self.drives.currentData() or "") if os.name == "nt" else None

    def empty_selected_recycle_bin(self):
        root = self.selected_recycle_bin_root()
        if self.task is not None or root is None:
            return
        drive = root[:2]
        choice = QMessageBox.warning(
            self, "清空回收站", f"要永久删除 {drive} 回收站中的所有项目吗？此操作无法撤销。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        self.recycle_notice.setText(f"正在清空 {drive} 回收站…")
        self.recycle_notice.setToolTip("")
        self.start_recycle_clock()

        def complete(emptied):
            self.update_capacity()
            self.recycle_notice.setText(f"{drive} 回收站已清空" if emptied else f"{drive} 回收站已经是空的")

        def failed(message):
            self.update_capacity()
            self.recycle_notice.setText(f"未能清空 {drive} 回收站，悬停查看原因")
            self.recycle_notice.setToolTip(message)

        self.start_task(lambda _: empty_recycle_bin(root), complete, error=failed)

    def start_recycle_clock(self):
        self.recycle_started = time.monotonic()
        self.update_recycle_elapsed()
        self.recycle_elapsed.show()
        self.recycle_timer.start()

    def update_recycle_elapsed(self):
        if self.recycle_started is None:
            return
        minutes, seconds = divmod(int(time.monotonic() - self.recycle_started), 60)
        elapsed = f"{minutes:02d}:{seconds:02d}" if minutes < 60 else f"{minutes // 60:02d}:{minutes % 60:02d}:{seconds:02d}"
        self.recycle_elapsed.setText(f"已用时 {elapsed}")

    def recycle_one(self, entry):
        if self.policy.can_empty(entry):
            self.recycle(list(entry.children), empty_folder=entry)
        else:
            self.recycle([entry])

    def recycle(self, entries, *, empty_folder=None):
        if not entries or self.task is not None:
            return
        self.start_recycle_clock()
        states = {entry: self.model.checked[entry] for entry in entries if entry in self.model.checked}
        recorded = {entry: state for entry, state in states.items() if isinstance(state, tuple)}
        rejected = {entry: state for entry, state in states.items() if isinstance(state, str)}
        stop = self.recycle_stop = Event()
        self.cancel_recycle.setEnabled(True)
        self.cancel_recycle.show()
        self.recycle_notice.setText(f"正在清空 {empty_folder.name}…" if empty_folder else f"正在移动 {len(entries)} 项…")
        self.recycle_notice.setToolTip("")

        def operation(progress):
            failures = []
            for index, entry in enumerate(entries, 1):
                if stop.is_set():
                    break
                if index == 1 or index % 32 == 0:
                    progress(f"正在准备 {index} / {len(entries)} 项")
                if entry in rejected:
                    failures.append((entry, rejected[entry]))
                elif entry not in recorded:
                    try:
                        recorded[entry] = fingerprint(verified_info(entry, self.policy))
                    except (OSError, ValueError) as exc:
                        failures.append((entry, str(exc)))
            moved, errors = recycle_entries(recorded, self.policy, stop=stop, progress=progress)
            return moved, failures + errors, entries, stop.is_set()

        self.start_task(operation, lambda result: self.trash_finished(result, empty_folder),
                        error=self.recycle_notice.setText, progress=self.recycle_progress)

    def recycle_progress(self, message):
        if self.recycle_stop is not None and not self.recycle_stop.is_set():
            self.recycle_notice.setText(message)

    def stop_recycle(self):
        if self.recycle_stop is not None:
            self.recycle_stop.set()
            self.cancel_recycle.setEnabled(False)
            self.recycle_notice.setText("正在停止清理…")

    def trash_finished(self, result, empty_folder=None):
        moved, failures, attempted, stopped = result
        expanded = self.expanded_entries.copy()
        selected = self.current
        current_top = self.tree.indexAt(QPoint(self.tree.columnViewportPosition(0) + self.tree.columnWidth(0) - 2, 1))
        anchor = current_top.internalPointer() if current_top.isValid() else None
        offset = self.tree.visualRect(current_top).top() if current_top.isValid() else 0
        scrollbar = self.tree.verticalScrollBar()
        scroll_value = scrollbar.value()
        visible_entries = self.model.top if self.model.flat else None
        parents = set()
        for entry in moved:
            parent = entry.parent
            parents.add(parent)
            while parent is not None:
                parent.logical = max(0, parent.logical - entry.logical)
                if parent.allocated is not None and entry.allocated is not None:
                    parent.allocated = max(0, parent.allocated - entry.allocated)
                parents.add(parent.parent)
                parent = parent.parent
        removed = set(moved)
        self.tree.setUpdatesEnabled(False)
        self.clear_search()
        self.model.show_entries([])
        for parent in parents:
            if parent is not None:
                parent.children[:] = [entry for entry in parent.children if entry not in removed]
                sort_entries(parent.children)
        self.answers.clear()
        if self.scan is not None:
            self.candidates = list(self.policy.cleanup_groups(self.scan.root))
            sort_entries(self.candidates)
        if removed:
            self.files = [entry for entry in self.files if entry not in removed and not self.has_selected_ancestor(entry, removed)]
        attempted_set = set(attempted)
        for entry in list(self.model.checked):
            if entry not in attempted_set and not self.has_selected_ancestor(entry, removed):
                continue
            self.model.checked.pop(entry, None)
        if visible_entries is not None and self.search.text().strip():
            self.show_entries([entry for entry in visible_entries if entry not in removed and not
                               self.has_selected_ancestor(entry, removed)], flat=True)
        else:
            self.refresh_tree()
        for entry in sorted(expanded, key=lambda item: item.path.count("\\")):
            idx = self.model.index_for_entry(entry)
            if idx.isValid():
                self.tree.expand(idx)
        while selected is not None:
            idx = self.model.index_for_entry(selected)
            if idx.isValid():
                self.tree.selectionModel().setCurrentIndex(idx, QItemSelectionModel.SelectionFlag.NoUpdate)
                break
            selected = selected.parent if not self.model.flat else None
        self.tree.doItemsLayout()
        anchor_index = self.model.index_for_entry(anchor)
        if anchor_index.isValid() and not self.tree.visualRect(anchor_index).isEmpty():
            self.tree.scrollTo(anchor_index, QAbstractItemView.ScrollHint.PositionAtTop)
            scrollbar.setValue(scrollbar.value() + self.tree.visualRect(anchor_index).top() - offset)
        else:
            scrollbar.setValue(scroll_value)
        self.tree.setUpdatesEnabled(True)
        self.update_capacity()
        prefix = ("已停止 · " if stopped else "") + (f"{empty_folder.name} · " if empty_folder else "")
        text = f"{prefix}已移到回收站 {len(moved)} 项"
        if failures:
            text += f" · 跳过 {len(failures)} 项，悬停查看原因"
        self.recycle_notice.setText(text)
        self.recycle_notice.setToolTip("\n".join(f"{entry.path}：{reason}" for entry, reason in failures[:20]))

    def closeEvent(self, event):
        if self.task is not None:
            if self.recycle_stop is not None:
                self.stop_recycle()
            if self.stop is not None:
                self.stop.set()
                self.status.setText("正在取消扫描…")
            event.ignore()
        else:
            super().closeEvent(event)
