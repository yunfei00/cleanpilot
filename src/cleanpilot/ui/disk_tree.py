from __future__ import annotations

from PySide6.QtCore import QAbstractItemModel, QEvent, QItemSelectionModel, QModelIndex, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPolygon
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTreeView

from cleanpilot.core.disk_advice import DiskPolicy, fingerprint, verified_info
from cleanpilot.core.disk_usage import DiskEntry
from cleanpilot.core.size_utils import format_bytes


COLORS = {"可考虑清理": ("#e4f5eb", "#196a43"), "先确认": ("#fff2d9", "#875511"),
          "建议保留": ("#edf0f4", "#4f5d70"), "系统保护": ("#eceff8", "#485b84")}
CAN_RECYCLE = Qt.ItemDataRole.UserRole + 1
CAN_EMPTY = Qt.ItemDataRole.UserRole + 2


class DiskTreeView(QTreeView):
    def selectionCommand(self, index, event=None):
        if (index.isValid() and index.column() == 0
                and index.data(Qt.ItemDataRole.CheckStateRole) is not None
                and event is not None and event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease)
                and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier
                and self.itemDelegate().checkbox_rect(self.visualRect(index)).contains(event.position().toPoint())):
            return QItemSelectionModel.SelectionFlag.NoUpdate
        return super().selectionCommand(index, event)


class DiskTreeModel(QAbstractItemModel):
    def __init__(self, policy: DiskPolicy, on_check, on_error, parent=None):
        super().__init__(parent)
        self.policy = policy
        self.on_check = on_check
        self.on_error = on_error
        self.checked: dict[DiskEntry, tuple[int, ...] | str] = {}
        self.visible: dict[DiskEntry | None, int] = {}
        self.top: list[DiskEntry] = []
        self.flat = False
        self.logical_sizes = False
        self.cleanup_groups = False
        self.positions: dict[DiskEntry, int] = {}

    def show_entries(self, entries: list[DiskEntry], flat: bool = False):
        self.beginResetModel()
        self.top = entries
        self.group_labels = {entry: self.policy.cleanup_group_label(entry) for entry in entries
                             if self.cleanup_groups and (not flat or self.policy.can_empty(entry))}
        self.top_entries = self.group_labels.keys() if not flat else set()
        self.flat = flat
        self.visible = {None: min(200, len(entries))}
        self.positions = {entry: row for row, entry in enumerate(entries[:200])}
        self.endResetModel()

    def entries(self, entry):
        return self.top if entry is None else entry.children if not self.flat else []

    def columnCount(self, parent=QModelIndex()):
        return 4

    def rowCount(self, parent=QModelIndex()):
        if parent.isValid() and parent.column() != 0:
            return 0
        return self.visible.get(parent.internalPointer(), 0)

    def hasChildren(self, parent=QModelIndex()):
        return (not parent.isValid() or parent.column() == 0) and bool(self.entries(parent.internalPointer()))

    def canFetchMore(self, parent):
        return self.hasChildren(parent) and self.rowCount(parent) < len(self.entries(parent.internalPointer()))

    def fetchMore(self, parent):
        self.reveal(parent, self.rowCount(parent) + 200)

    def reveal(self, parent, count):
        entry = parent.internalPointer()
        lo = self.rowCount(parent)
        hi = min(count, len(self.entries(entry)))
        if hi > lo:
            self.beginInsertRows(parent, lo, hi - 1)
            self.visible[entry] = hi
            for row in range(lo, hi):
                self.positions[self.entries(entry)[row]] = row
            self.endInsertRows()

    def index_for_entry(self, entry):
        if entry is None:
            return QModelIndex()
        if not self.flat and entry not in self.top_entries and entry.parent is not None and entry.parent.parent is not None:
            parent = self.index_for_entry(entry.parent)
            if not parent.isValid():
                return QModelIndex()
        else:
            parent = QModelIndex()
        entries = self.entries(parent.internalPointer())
        row = self.positions.get(entry)
        if row is None:
            try:
                row = entries.index(entry)
            except ValueError:
                return QModelIndex()
            self.reveal(parent, row + 1)
        return self.index(row, 0, parent)

    def index(self, row, column, parent=QModelIndex()):
        if not self.hasIndex(row, column, parent):
            return QModelIndex()
        return self.createIndex(row, column, self.entries(parent.internalPointer())[row])

    def parent(self, index):
        if not index.isValid() or self.flat:
            return QModelIndex()
        entry = index.internalPointer()
        if entry in self.top_entries or entry.parent is None:
            return QModelIndex()
        parent = entry.parent
        if parent is None or parent not in self.positions:
            return QModelIndex()
        return self.createIndex(self.positions[parent], 0, parent)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return ("目录或文件", "大小 ↓", "清理建议", "操作")[section]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        entry = index.internalPointer()
        col = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return self.group_labels.get(entry, entry.name)
            if col == 1:
                return format_bytes(entry.logical if self.logical_sizes else entry.size)
            if col == 2:
                return self.policy.classify(entry).status
        if role == CAN_RECYCLE and col == 3:
            return self.policy.selectable(entry)
        if role == CAN_EMPTY and col == 3:
            return self.policy.can_empty(entry)
        if role == Qt.ItemDataRole.ToolTipRole:
            if col == 3:
                if self.policy.can_empty(entry):
                    return "将已扫描的内容移到回收站，保留此文件夹"
                return self.policy.recycle_block_reason(entry) or "移到回收站"
            return entry.path
        if col == 0 and role == Qt.ItemDataRole.CheckStateRole and self.policy.selectable(entry):
            return Qt.CheckState.Checked if entry in self.checked else Qt.CheckState.Unchecked
        return None

    def flags(self, index):
        flags = super().flags(index)
        if index.isValid() and index.column() == 0 and self.policy.selectable(index.internalPointer()):
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if not index.isValid() or role != Qt.ItemDataRole.CheckStateRole:
            return False
        entry = index.internalPointer()
        if not self.policy.selectable(entry):
            return False
        if value == Qt.CheckState.Checked or value == Qt.CheckState.Checked.value:
            try:
                if entry not in self.checked:
                    self.checked[entry] = fingerprint(verified_info(entry, self.policy))
            except (OSError, ValueError) as exc:
                self.checked[entry] = str(exc)
                self.on_error(f"此项目需要重新扫描或无法访问：{exc}")
        else:
            self.checked.pop(entry, None)
        self.dataChanged.emit(index, index, [Qt.ItemDataRole.CheckStateRole])
        self.on_check()
        return True


class DiskUsageDelegate(QStyledItemDelegate):
    recycle_requested = Signal(object)

    @staticmethod
    def button_rect(rect):
        return rect.adjusted(8, 6, -8, -6)

    @staticmethod
    def checkbox_rect(rect):
        return QRect(rect.left() + 3, rect.center().y() - 7, 15, 15)

    def editorEvent(self, event, model, option, index):
        state = index.data(Qt.ItemDataRole.CheckStateRole) if index.column() == 0 else None
        if state is not None and event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick):
            if event.button() == Qt.MouseButton.LeftButton and self.checkbox_rect(option.rect).contains(event.position().toPoint()):
                if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                    return False
                if event.type() == QEvent.Type.MouseButtonRelease:
                    state = Qt.CheckState.Unchecked if state == Qt.CheckState.Checked else Qt.CheckState.Checked
                    model.setData(index, state, Qt.ItemDataRole.CheckStateRole)
                return True
            return False
        if index.column() == 3:
            clickable = (index.data(CAN_EMPTY) or index.data(CAN_RECYCLE)) and bool(option.state & QStyle.StateFlag.State_Enabled)
            if not clickable:
                return False
            if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick):
                if event.button() == Qt.MouseButton.LeftButton and self.button_rect(option.rect).contains(event.position().toPoint()):
                    if event.type() == QEvent.Type.MouseButtonRelease:
                        self.recycle_requested.emit(index.internalPointer())
                    return True
            if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.recycle_requested.emit(index.internalPointer())
                return True
            return False
        return super().editorEvent(event, model, option, index)

    def sizeHint(self, option, index):
        return QSize(super().sizeHint(option, index).width(), 39)

    def paint(self, painter: QPainter, option, index):
        if index.column() == 0:
            state = index.data(Qt.ItemDataRole.CheckStateRole)
            if state is None:
                super().paint(painter, option, index)
                return
            box = QStyleOptionViewItem(option)
            self.initStyleOption(box, index)
            indicator = self.checkbox_rect(option.rect)
            box.features &= ~QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
            box.rect.adjust(22, 0, 0, 0)
            if option.state & QStyle.StateFlag.State_Selected:
                painter.fillRect(option.rect, QColor("#e8f1ff"))
            option.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, box, painter, option.widget)
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            checked = state == Qt.CheckState.Checked
            painter.setPen(QColor("#235fcb" if checked else "#91a0b5"))
            painter.setBrush(QColor("#235fcb" if checked else "#ffffff"))
            painter.drawRoundedRect(indicator, 3, 3)
            if not checked:
                painter.restore()
                return
            x, y = indicator.x(), indicator.y()
            pen = QPen(QColor("white"))
            pen.setWidth(2)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.drawPolyline(QPolygon([QPoint(x + 3, y + 7), QPoint(x + 6, y + 10), QPoint(x + 11, y + 4)]))
            painter.restore()
            return
        entry = index.internalPointer()
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        x, y, width, height = option.rect.getRect()
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, QColor("#e8f1ff"))
        if index.column() == 1:
            painter.setPen(QColor("#26344a"))
            painter.drawText(QRect(x + 10, y + 2, width - 20, 22), Qt.AlignmentFlag.AlignVCenter, index.data())
            bar = width - 26
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#e5ebf2"))
            painter.drawRoundedRect(QRect(x + 10, y + 27, bar, 4), 2, 2)
            logical = index.model().logical_sizes
            size = entry.logical if logical else entry.size
            parent_size = (entry.parent.logical if logical else entry.parent.size) if entry.parent else 0
            if size:
                ratio = size / max(size, parent_size)
                painter.setBrush(QColor("#6591ec"))
                painter.drawRoundedRect(QRect(x + 10, y + 27, max(3, int(bar * ratio)), 4), 2, 2)
        elif index.column() == 2:
            bg, fg = COLORS[index.data()]
            tag = QRect(x + 8, y + 8, min(width - 16, 95), height - 16)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(bg))
            painter.drawRoundedRect(tag, 4, 4)
            painter.setPen(QColor(fg))
            painter.drawText(tag, Qt.AlignmentFlag.AlignCenter, index.data())
        elif (empty := index.data(CAN_EMPTY)) or index.data(CAN_RECYCLE) or index.model().logical_sizes:
            rect = self.button_rect(option.rect)
            enabled = (empty or index.data(CAN_RECYCLE)) and bool(option.state & QStyle.StateFlag.State_Enabled)
            painter.setPen(QColor("#e6c9c9" if enabled else "#dde3eb"))
            hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
            painter.setBrush(QColor(("#fff3f3" if hover else "#ffffff") if enabled else "#f1f4f8"))
            painter.drawRoundedRect(rect, 5, 5)
            painter.setPen(QColor("#a02b2b" if enabled else "#6a7788"))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "清空" if empty else "删除")
        painter.restore()
