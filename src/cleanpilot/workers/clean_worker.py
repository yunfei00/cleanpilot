from __future__ import annotations

from PySide6.QtCore import QObject, Signal, Slot

from cleanpilot.core.cleaner import DiskCleaner
from cleanpilot.core.models import ScanSummary


class CleanWorker(QObject):
    progress_changed = Signal(int)
    detailed_progress_changed = Signal(int, int, int, str)
    message_changed = Signal(str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, summary: ScanSummary) -> None:
        super().__init__()
        self.summary = summary

    @Slot()
    def run(self) -> None:
        try:
            self.progress_changed.emit(0)
            cleaner = DiskCleaner(
                message_callback=self.message_changed.emit,
                progress_callback=self._emit_progress,
            )
            summary = cleaner.clean_scan_summary(self.summary)
            self.progress_changed.emit(100)
            self.finished.emit(summary)
        except Exception as exc:
            self.failed.emit(str(exc))

    def _emit_progress(self, percent: int, processed: int, total: int, path: str) -> None:
        self.progress_changed.emit(percent)
        self.detailed_progress_changed.emit(percent, processed, total, path)
