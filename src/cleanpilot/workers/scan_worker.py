from __future__ import annotations

from PySide6.QtCore import QObject, Signal, Slot

from cleanpilot.core.models import CleanRule
from cleanpilot.core.scanner import DiskScanner


class ScanWorker(QObject):
    progress_changed = Signal(int)
    message_changed = Signal(str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, rules: list[CleanRule]) -> None:
        super().__init__()
        self.rules = rules
        self._cancel_requested = False

    @Slot()
    def run(self) -> None:
        try:
            self.progress_changed.emit(0)
            scanner = DiskScanner(
                message_callback=self.message_changed.emit,
                progress_callback=self.progress_changed.emit,
                cancel_callback=lambda: self._cancel_requested,
            )
            summary = scanner.scan_rules(self.rules)
            if summary.status != "cancelled":
                self.progress_changed.emit(100)
            self.finished.emit(summary)
        except Exception as exc:
            self.failed.emit(str(exc))

    @Slot()
    def cancel(self) -> None:
        self._cancel_requested = True
        self.message_changed.emit("正在取消扫描...")
