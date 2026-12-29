from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPainter
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
    QFrame, QHeaderView, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
    QProgressBar, QPushButton, QScrollArea, QSplitter, QStyle, QStyledItemDelegate,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)


@dataclass(frozen=True)
class Entry:
    name: str
    path: str
    mib: int
    status: str
    description: str
    impact: str
    children: tuple[Entry, ...] = ()


CACHE = "可考虑清理"
CHECK = "先确认"
KEEP = "建议保留"
PROTECTED = "系统保护"
STATUS_COLORS = {
    CACHE: ("#e4f5eb", "#196a43"), CHECK: ("#fff2d9", "#875511"),
    KEEP: ("#edf0f4", "#4f5d70"), PROTECTED: ("#eceff8", "#485b84"),
}

DOWNLOADS = Entry("下载", r"C:\Users\User\Downloads", 12698, CHECK,
                  "下载文件夹里有安装包、压缩包和个人文件。",
                  "确认安装包可以重新获取后，再逐个处理。压缩包可能是唯一的备份。")
BROWSER = Entry("Edge 浏览器缓存", r"C:\Users\User\AppData\Local\Microsoft\Edge\User Data\Default\Cache", 3277, CACHE,
                "这里存放 Edge 下载的网页图片等临时数据。",
                "关闭浏览器后可清理缓存。再次打开网页时，部分资源需要重新下载。")
TEMP = Entry("临时文件", r"C:\Users\User\AppData\Local\Temp", 2458, CACHE,
             "这里存放安装程序和应用生成的临时文件。",
             "建议先关闭正在安装或更新的软件，正在使用的文件应跳过。")
CHAT = Entry("聊天应用数据", r"C:\Users\User\Documents\Chat Files", 8602, KEEP,
             "这个示例目录可能包含聊天附件、图片和会话数据。",
             "优先在应用内查看存储管理，避免直接删除目录导致记录或附件丢失。")
APPDATA = Entry("AppData", r"C:\Users\User\AppData", 28467, KEEP,
                "应用设置、登录数据和缓存存放在这里。可以展开查看具体子目录。",
                "整目录清理可能导致软件配置丢失，建议逐项查看子目录。", (BROWSER, TEMP))
USERS = Entry("用户文件", r"C:\Users\User", 79462, CHECK,
              "这里包含个人文件、应用数据和下载内容。", "展开目录，逐项确认文件用途。",
              (APPDATA, DOWNLOADS, CHAT))
WINDOWS = Entry("Windows", r"C:\Windows", 36762, PROTECTED,
                "Windows 系统文件和组件位于此处。", "系统维护应通过 Windows 的存储设置或系统工具完成。")
PROGRAMS = Entry("已安装程序", r"C:\Program Files", 19251, KEEP,
                 "这里是已安装软件的程序目录。", "卸载软件请使用 Windows 设置中的已安装应用。")
PROGRAM_DATA = Entry("共享应用数据", r"C:\ProgramData", 9011, KEEP,
                     "软件可能在这里存放所有用户共享的数据。", "直接删除可能影响应用启动或更新。")
HIBERNATION = Entry("休眠文件", r"C:\hiberfil.sys", 6554, PROTECTED,
                    "Windows 使用该文件保存休眠状态。", "直接删除可能影响系统功能，建议保留。")
D_DOWNLOADS = Entry("归档", r"D:\Archive", 46694, CHECK,
                    "归档目录可能是较早的备份。", "清理前核对是否还有其他副本。")
D_MEDIA = Entry("媒体文件", r"D:\Media", 64307, KEEP,
                "这里存放本地视频和图片。", "打开位置后确认具体文件是否仍需保留。")
DRIVES = {
    "C: 系统盘": (238, 186.4, (USERS, WINDOWS, PROGRAMS, PROGRAM_DATA, HIBERNATION)),
    "D: 数据盘": (476, 123.2, (D_MEDIA, D_DOWNLOADS)),
}

AI_EXAMPLES = {
    DOWNLOADS.path: (
        "这是个人下载目录。示例扫描显示，主要占用来自安装包和压缩包。",
        "先看最大的几个安装包，确认可以重新下载后再处理。压缩包可能是唯一的备份。",
    ),
    BROWSER.path: (
        "路径指向 Edge 默认配置下的网页缓存，通常存放图片和脚本等可重新下载的资源。",
        "关闭 Edge 后清理这个缓存子目录。缓存会重新生成，部分网页第一次打开可能稍慢。",
    ),
    CHAT.path: (
        "从示例路径看，这可能是聊天软件的数据目录，里面可能混有附件和聊天记录。",
        "建议先在聊天软件里查看存储占用，按会话清理附件。删除整个目录可能一起丢失聊天记录。",
    ),
}


def size_text(mib: int) -> str:
    return f"{mib / 1024:.1f} GB" if mib >= 1024 else f"{mib:,} MB"


def label(text: str, role: str = "", wrap: bool = False) -> QLabel:
    widget = QLabel(text)
    widget.setObjectName(role)
    widget.setWordWrap(wrap)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    return widget


def button(text: str, callback, role: str = "") -> QPushButton:
    widget = QPushButton(text)
    widget.setObjectName(role)
    widget.clicked.connect(callback)
    return widget


class EntryItem(QTreeWidgetItem):
    def __init__(self, entry: Entry, checked: bool = False) -> None:
        super().__init__([entry.name, size_text(entry.mib), entry.status])
        self.entry = entry
        self.setToolTip(0, entry.path)
        if entry.status == CACHE:
            self.setCheckState(0, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        else:
            self.setFlags(self.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)

    def __lt__(self, other: EntryItem) -> bool:
        column = self.treeWidget().sortColumn()
        if column == 1:
            return (self.entry.mib, self.entry.name) < (other.entry.mib, other.entry.name)
        return super().__lt__(other)


class UsageDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(super().sizeHint(option, index).width(), 41)

    def paint(self, painter: QPainter, option, index) -> None:
        if index.column() == 0:
            super().paint(painter, option, index)
            return
        item = self.parent().itemFromIndex(index)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        x, y, w, h = option.rect.getRect()
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, QColor("#e8f1ff"))
        if index.column() == 1:
            painter.setPen(QColor("#26344a"))
            painter.drawText(QRect(x + 12, y + 2, w - 24, 23), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, index.data())
            width = max(1, w - 30)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#e5ebf2"))
            painter.drawRoundedRect(QRect(x + 12, y + 28, width, 4), 2, 2)
            parent = item.parent()
            max_size = parent.entry.mib if parent else self.parent().property("usedMiB")
            painter.setBrush(QColor("#6591ec"))
            painter.drawRoundedRect(QRect(x + 12, y + 28, max(3, int(width * min(item.entry.mib / max_size, 1))), 4), 2, 2)
        else:
            bg, fg = STATUS_COLORS[item.entry.status]
            tag = QRect(x + 10, y + 9, min(w - 16, 88), h - 18)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(bg))
            painter.drawRoundedRect(tag, 4, 4)
            painter.setPen(QColor(fg))
            painter.drawText(tag, Qt.AlignmentFlag.AlignCenter, index.data())
        painter.restore()


class DemoWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("CleanPilot · 磁盘清理助手 · 界面 Demo")
        self.resize(1220, 790)
        self.setMinimumSize(880, 630)
        self.checked: set[str] = set()
        self.trashed: set[str] = set()
        self.analyzed: set[str] = {DOWNLOADS.path}
        self.analysis_source = "本地 Ollama"
        self.model_id = "qwen3:4b"
        self.scan_timer = QTimer(self, interval=90)
        self.scan_timer.timeout.connect(self.scan_tick)
        self.scanning_step = 0
        self.current_entry: Entry | None = None
        central = QWidget()
        central.setObjectName("Canvas")
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(24, 18, 24, 16)
        layout.setSpacing(12)

        top = QHBoxLayout()
        brand_icon = label("CP", "BrandIcon")
        brand_icon.setFixedSize(36, 36)
        brand_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top.addWidget(brand_icon)
        top.addWidget(label("CleanPilot", "Brand"))
        top.addWidget(label("界面预览", "DemoTag"))
        top.addStretch()
        top.addWidget(button("模型设置", self.open_settings))
        layout.addLayout(top)

        overview = QFrame(objectName="Surface")
        overview_layout = QVBoxLayout(overview)
        overview_layout.setContentsMargins(18, 13, 18, 13)
        overview_layout.setSpacing(8)
        controls = QHBoxLayout()
        controls.addWidget(label("磁盘占用", "Heading"))
        controls.addStretch()
        self.drive = QComboBox()
        self.drive.addItems(DRIVES.keys())
        self.drive.setMinimumWidth(126)
        self.drive.currentIndexChanged.connect(self.change_drive)
        controls.addWidget(self.drive)
        self.scan_button = button("重新扫描", self.toggle_scan, "Primary")
        controls.addWidget(self.scan_button)
        overview_layout.addLayout(controls)
        stats = QHBoxLayout()
        self.capacity = label("", "Capacity")
        self.scan_status = label("示例扫描完成", "Muted")
        stats.addWidget(self.capacity)
        stats.addStretch()
        stats.addWidget(self.scan_status)
        overview_layout.addLayout(stats)
        self.usage = QProgressBar()
        self.usage.setRange(0, 1000)
        self.usage.setTextVisible(False)
        self.usage.setFixedHeight(8)
        overview_layout.addWidget(self.usage)
        layout.addWidget(overview)

        splitter = QSplitter()
        splitter.setHandleWidth(12)
        splitter.setChildrenCollapsible(False)
        listing = QFrame(objectName="Surface")
        left = QVBoxLayout(listing)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(0)
        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(12, 10, 12, 10)
        self.all_button = button("全部项目", lambda: self.set_filter(False), "Filter")
        self.clean_button = button("可清理项", lambda: self.set_filter(True), "Filter")
        self.clean_only = False
        for control in (self.all_button, self.clean_button):
            control.setCheckable(True)
            toolbar.addWidget(control)
        self.all_button.setChecked(True)
        toolbar.addStretch()
        self.search = QLineEdit(placeholderText="搜索目录或文件")
        self.search.setMaximumWidth(200)
        self.search.textChanged.connect(self.populate)
        toolbar.addWidget(self.search)
        left.addLayout(toolbar)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["目录或文件", "磁盘占用", "清理建议"])
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setIndentation(18)
        self.tree.setAllColumnsShowFocus(True)
        self.tree.setItemDelegate(UsageDelegate(self.tree))
        header = self.tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        header.setStretchLastSection(False)
        self.tree.setColumnWidth(1, 115)
        self.tree.setColumnWidth(2, 110)
        self.tree.setSortingEnabled(True)
        self.tree.sortItems(1, Qt.SortOrder.DescendingOrder)
        self.tree.currentItemChanged.connect(self.select_entry)
        self.tree.itemChanged.connect(self.update_checked)
        left.addWidget(self.tree)
        self.empty_label = label("没有匹配的项目", "Muted")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setMinimumHeight(90)
        left.addWidget(self.empty_label, 1)
        splitter.addWidget(listing)

        detail = QFrame(objectName="Surface")
        detail.setMinimumWidth(304)
        right = QVBoxLayout(detail)
        right.setContentsMargins(16, 14, 16, 14)
        right.setSpacing(10)
        right.addWidget(label("选中项详情", "Section"))
        self.title = label("", "EntryTitle", True)
        right.addWidget(self.title)
        self.subtitle = label("", "Muted", True)
        right.addWidget(self.subtitle)
        self.path_label = label("", "Path", True)
        self.path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        right.addWidget(self.path_label)
        divider = QFrame(objectName="Divider")
        divider.setFixedHeight(1)
        right.addWidget(divider)
        scroll = QScrollArea()
        scroll.setObjectName("AdviceScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        advice = QWidget()
        advice.setObjectName("AdviceContent")
        advice_layout = QVBoxLayout(advice)
        advice_layout.setContentsMargins(0, 0, 0, 0)
        advice_layout.setSpacing(9)
        self.advice_source = label("", "Section")
        advice_layout.addWidget(self.advice_source)
        self.recommendation = label("", "Recommendation", True)
        advice_layout.addWidget(self.recommendation)
        self.description_title = label("这是什么", "Subheading")
        self.description = label("", "Body", True)
        self.impact_title = label("处理后有什么影响", "Subheading")
        self.impact = label("", "Body", True)
        for widget in (self.description_title, self.description, self.impact_title, self.impact):
            advice_layout.addWidget(widget)
        advice_layout.addStretch()
        scroll.setWidget(advice)
        right.addWidget(scroll, 1)
        actions = QHBoxLayout()
        self.path_button = button("复制路径", self.copy_path)
        self.ai_button = button("AI 解释", self.explain_entry, "Primary")
        actions.addWidget(self.path_button)
        actions.addWidget(self.ai_button, 1)
        right.addLayout(actions)
        splitter.addWidget(detail)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([795, 360])
        layout.addWidget(splitter, 1)

        footer = QHBoxLayout()
        self.selection_status = label("", "Muted")
        footer.addWidget(self.selection_status)
        footer.addStretch()
        self.batch_button = button("分析占用大项", self.analyze_largest)
        footer.addWidget(self.batch_button)
        self.trash_button = button("移到回收站", self.confirm_trash, "Primary")
        footer.addWidget(self.trash_button)
        layout.addLayout(footer)
        self.change_drive()

    def drive_entries(self) -> tuple[Entry, ...]:
        return DRIVES[self.drive.currentText()][2]

    def walk_entries(self, entries: tuple[Entry, ...]):
        for entry in entries:
            if entry.path not in self.trashed:
                yield entry
                yield from self.walk_entries(entry.children)

    def change_drive(self) -> None:
        total, used, _ = DRIVES[self.drive.currentText()]
        self.usage.setValue(round(used / total * 1000))
        self.capacity.setText(f"已用 {used:g} GB / {total} GB    ·    可用 {total - used:.1f} GB")
        self.tree.setProperty("usedMiB", round(used * 1024))
        self.checked.clear()
        self.scan_status.setText("示例扫描完成")
        self.populate()

    def set_filter(self, clean_only: bool) -> None:
        self.clean_only = clean_only
        self.all_button.setChecked(not clean_only)
        self.clean_button.setChecked(clean_only)
        self.populate()

    def populate(self) -> None:
        previous = self.current_entry.path if self.current_entry else DOWNLOADS.path
        query = self.search.text().strip().casefold()
        self.tree.blockSignals(True)
        self.tree.clear()
        matches: dict[str, EntryItem] = {}

        def create_item(entry: Entry) -> EntryItem | None:
            if entry.path in self.trashed:
                return None
            children = [item for child in entry.children if (item := create_item(child)) is not None]
            if query and query not in f"{entry.name} {entry.path}".casefold() and not children:
                return None
            item = EntryItem(entry, entry.path in self.checked)
            item.addChildren(children)
            matches[entry.path] = item
            return item

        roots = self.drive_entries()
        if self.clean_only:
            roots = tuple(entry for entry in self.walk_entries(roots) if entry.status == CACHE)
        for entry in roots:
            if item := create_item(entry):
                self.tree.addTopLevelItem(item)
        for item in matches.values():
            if item.entry in (USERS, APPDATA) or query:
                item.setExpanded(True)
        current = matches.get(previous) or self.tree.topLevelItem(0)
        ancestor = current.parent() if current else None
        while ancestor:
            ancestor.setExpanded(True)
            ancestor = ancestor.parent()
        self.tree.setCurrentItem(current)
        self.tree.blockSignals(False)
        self.empty_label.setVisible(current is None)
        self.tree.setVisible(current is not None)
        self.select_entry(current)
        self.refresh_selection()

    def select_entry(self, item: EntryItem | None, *_previous) -> None:
        entry = item.entry if item else None
        self.current_entry = entry
        self.title.setText(entry.name if entry else "请选择一个项目")
        self.subtitle.setText(size_text(entry.mib) + " 磁盘占用" if entry else "")
        self.path_label.setText(entry.path if entry else "")
        self.path_label.setVisible(entry is not None)
        self.path_button.setEnabled(entry is not None)
        self.ai_button.setEnabled(entry is not None and self.analysis_source != "关闭 AI")
        for widget in (self.advice_source, self.recommendation, self.description_title, self.description, self.impact_title, self.impact):
            widget.setVisible(entry is not None)
        if entry:
            ai = entry.path in self.analyzed and self.analysis_source != "关闭 AI"
            self.advice_source.setText("AI 建议 · 示例" if ai else "本地建议")
            self.recommendation.setText(entry.status)
            bg, fg = STATUS_COLORS[entry.status]
            self.recommendation.setStyleSheet(f"background: {bg}; color: {fg};")
            description, impact = AI_EXAMPLES.get(entry.path, (entry.description, entry.impact)) if ai else (entry.description, entry.impact)
            self.description.setText(description)
            self.impact.setText(impact)
            self.ai_button.setText("重新解释" if ai else "AI 解释")

    def explain_entry(self) -> None:
        if self.current_entry:
            self.analyzed.add(self.current_entry.path)
            self.select_entry(self.tree.currentItem())

    def analyze_largest(self) -> None:
        entries = sorted(self.drive_entries(), key=lambda entry: entry.mib, reverse=True)[:10]
        self.analyzed.update(entry.path for entry in entries)
        self.select_entry(self.tree.currentItem())
        self.scan_status.setText(f"已生成 {len(entries)} 项示例建议")

    def copy_path(self) -> None:
        if self.current_entry:
            QApplication.clipboard().setText(self.current_entry.path)
            self.scan_status.setText("示例路径已复制")

    def update_checked(self, item: EntryItem, column: int) -> None:
        if column == 0 and item.entry.status == CACHE:
            if item.checkState(0) == Qt.CheckState.Checked:
                self.checked.add(item.entry.path)
            else:
                self.checked.discard(item.entry.path)
            self.refresh_selection()

    def selected_entries(self) -> list[Entry]:
        return [entry for entry in self.walk_entries(self.drive_entries()) if entry.path in self.checked]

    def refresh_selection(self) -> None:
        entries = self.selected_entries()
        amount = f"  ·  {size_text(sum(entry.mib for entry in entries))}" if entries else ""
        self.selection_status.setText(f"已选 {len(entries)} 项{amount}")
        self.trash_button.setEnabled(bool(entries) and not self.scan_timer.isActive())
        self.batch_button.setEnabled(self.analysis_source != "关闭 AI" and not self.scan_timer.isActive())

    def toggle_scan(self) -> None:
        if self.scan_timer.isActive():
            self.finish_scan("示例扫描已取消")
            return
        self.scanning_step = 0
        self.drive.setEnabled(False)
        self.scan_button.setText("取消扫描")
        self.scan_timer.start()
        self.refresh_selection()
        self.scan_tick()

    def scan_tick(self) -> None:
        self.scanning_step += 10
        self.scan_status.setText(f"正在模拟扫描 {self.scanning_step}%")
        if self.scanning_step >= 100:
            self.populate()
            self.finish_scan("示例扫描完成")

    def finish_scan(self, message: str) -> None:
        self.scan_timer.stop()
        self.drive.setEnabled(True)
        self.scan_button.setText("重新扫描")
        self.scan_status.setText(message)
        self.refresh_selection()

    def confirm_trash(self) -> None:
        entries = self.selected_entries()
        if not entries or self.scan_timer.isActive():
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("确认移到回收站")
        dialog.resize(470, 210)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label(f"移到回收站 · {len(entries)} 项", "Heading"))
        for entry in entries:
            layout.addWidget(label(f"{entry.name}    {size_text(entry.mib)}", "Body"))
        layout.addWidget(label("这是界面预览，操作只会更新示例列表。", "Muted", True))
        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        controls.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        controls.addButton("确认模拟", QDialogButtonBox.ButtonRole.AcceptRole)
        controls.accepted.connect(dialog.accept)
        controls.rejected.connect(dialog.reject)
        layout.addWidget(controls)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.trashed.update(entry.path for entry in entries)
            self.checked.clear()
            self.populate()
            self.scan_status.setText(f"已模拟移到回收站 · {len(entries)} 项")

    def open_settings(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("模型设置 · Demo")
        dialog.resize(460, 260)
        form = QFormLayout(dialog)
        provider = QComboBox()
        provider.addItems(["本地 Ollama", "OpenAI 兼容接口", "关闭 AI"])
        provider.setCurrentText(self.analysis_source)
        address = QLineEdit()
        api_key = QLineEdit()
        api_key.setEchoMode(QLineEdit.EchoMode.Password)
        model = QComboBox()
        model.setEditable(True)
        model.addItem("qwen3:4b")
        model.setCurrentText(self.model_id)
        result = label("", "Muted", True)

        def update_provider() -> None:
            mode = provider.currentText()
            address.setEnabled(mode != "关闭 AI")
            model.setEnabled(mode != "关闭 AI")
            form.setRowVisible(api_key, mode == "OpenAI 兼容接口")
            address.setText("http://127.0.0.1:11434" if mode == "本地 Ollama" else "")
            address.setPlaceholderText("输入服务地址")
            test_button.setEnabled(mode != "关闭 AI")
            result.clear()

        test_button = button("测试模型", lambda: result.setText("预览模式 · 测试请求未发送"))
        form.addRow("连接方式", provider)
        form.addRow("服务地址", address)
        form.addRow("API Key", api_key)
        form.addRow("模型", model)
        form.addRow(test_button, result)
        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        controls.button(QDialogButtonBox.StandardButton.Save).setText("保存")
        controls.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        controls.accepted.connect(dialog.accept)
        controls.rejected.connect(dialog.reject)
        form.addRow(controls)
        provider.currentIndexChanged.connect(update_provider)
        update_provider()
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.analysis_source = provider.currentText()
            self.model_id = model.currentText()
            self.select_entry(self.tree.currentItem())
            self.refresh_selection()


STYLE = """
QWidget { color: #1c293e; font-size: 14px; }
QWidget#Canvas, QDialog { background: #f3f6fa; }
QFrame#Surface { background: white; border: 1px solid #dce4ee; border-radius: 8px; }
QScrollArea#AdviceScroll, QWidget#AdviceContent { background: white; }
QLabel#BrandIcon { background: #234d9b; color: white; border-radius: 7px; font-weight: 700; }
QLabel#Brand, QLabel#Heading { font-size: 20px; font-weight: 700; }
QLabel#DemoTag { background: #e8eef7; color: #4b5e78; padding: 3px 7px; border-radius: 4px; }
QLabel#Capacity, QLabel#Section, QLabel#Subheading { font-weight: 700; }
QLabel#Section { font-size: 15px; }
QLabel#EntryTitle { font-size: 22px; font-weight: 700; }
QLabel#Muted { color: #53637a; }
QLabel#Body { color: #384a63; }
QLabel#Path { background: #f2f5f9; color: #4b5e78; padding: 7px; border-radius: 4px; }
QLabel#Recommendation { padding: 7px 9px; border-radius: 4px; font-weight: 700; }
QFrame#Divider { background: #e3eaf2; }
QProgressBar { border: none; border-radius: 4px; background: #e8edf4; }
QProgressBar::chunk { border-radius: 4px; background: #5281df; }
QPushButton, QLineEdit, QComboBox { background: #ffffff; border: 1px solid #cad6e5; border-radius: 5px; padding: 7px 11px; min-height: 18px; }
QPushButton:hover, QPushButton#Filter:hover { background: #edf3fd; }
QPushButton#Primary { background: #235fcb; color: white; border-color: #235fcb; font-weight: 700; }
QPushButton#Primary:hover { background: #1a4eaf; }
QPushButton#Primary:disabled, QPushButton:disabled { background: #e9eef5; color: #68788d; border-color: #e0e7f0; }
QPushButton#Filter { border-color: transparent; }
QPushButton#Filter:checked { background: #e8f1ff; color: #184eab; font-weight: 700; }
QLineEdit:focus, QComboBox:focus, QPushButton:focus { border-color: #5484d6; }
QTreeWidget { border: none; background: white; alternate-background-color: #f8fafd; outline: none; }
QTreeWidget::item:selected { background: #e8f1ff; color: #1c293e; }
QTreeWidget::item { border-bottom: 1px solid #f0f3f8; }
QHeaderView::section { background: #f2f5fa; color: #435673; border: none; border-bottom: 1px solid #e2e9f3; padding: 8px 12px; font-weight: 700; }
QSplitter::handle { background: transparent; width: 12px; }
"""


def create_demo() -> tuple[QApplication, DemoWindow]:
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    family = "Microsoft YaHei UI"
    if app.platformName() == "offscreen" and sys.platform == "win32":
        fonts = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Fonts"
        font_id = QFontDatabase.addApplicationFont(str(fonts / "msyh.ttc"))
        QFontDatabase.addApplicationFont(str(fonts / "msyhbd.ttc"))
        families = QFontDatabase.applicationFontFamilies(font_id)
        if families:
            family = families[0]
    app.setFont(QFont(family, 10))
    app.setStyleSheet(STYLE)
    return app, DemoWindow()


if __name__ == "__main__":
    application, window = create_demo()
    window.show()
    raise SystemExit(application.exec())
