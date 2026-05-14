from __future__ import annotations

import os
import sys
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from cleanpilot.core.path_utils import resource_root
from cleanpilot.ui.main_window import MainWindow


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def load_stylesheet() -> str:
    qss_path = resource_root() / "src" / "cleanpilot" / "resources" / "app.qss"
    if not qss_path.exists():
        qss_path = Path(__file__).resolve().parent / "resources" / "app.qss"
    try:
        return qss_path.read_text(encoding="utf-8")
    except OSError:
        return ""


def create_application(argv: list[str] | None = None) -> QApplication:
    app = QApplication(argv or sys.argv)
    app.setApplicationName("CleanPilot - Windows 磁盘清理助手")
    app.setOrganizationName("CleanPilot")
    app.setStyleSheet(load_stylesheet())
    return app


def main() -> int:
    app = create_application(sys.argv)
    window = MainWindow()
    window.show()

    smoke_exit_ms = os.getenv("CLEANPILOT_SMOKE_EXIT_MS")
    if smoke_exit_ms:
        try:
            QTimer.singleShot(int(smoke_exit_ms), app.quit)
        except ValueError:
            QTimer.singleShot(1500, app.quit)

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
