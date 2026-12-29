from __future__ import annotations

import os
import sys
from importlib import resources
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "--recycle-worker":
    from cleanpilot.core.recycle_worker import recycle_from_file

    raise SystemExit(recycle_from_file(Path(sys.argv[2])))

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from cleanpilot.ui.disk_window import DiskWindow


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def load_stylesheet() -> str:
    candidates = [
        Path(__file__).resolve().parent / "resources" / "app.qss",
    ]
    bundle_root = getattr(sys, "_MEIPASS", None)
    if bundle_root:
        candidates.extend(
            [
                Path(bundle_root) / "cleanpilot" / "resources" / "app.qss",
                Path(bundle_root) / "resources" / "app.qss",
            ]
        )

    for qss_path in candidates:
        try:
            return qss_path.read_text(encoding="utf-8")
        except OSError:
            continue

    try:
        return resources.files("cleanpilot").joinpath("resources", "app.qss").read_text(encoding="utf-8")
    except (FileNotFoundError, ModuleNotFoundError, OSError):
        return ""


def create_application(argv: list[str] | None = None) -> QApplication:
    app = QApplication(argv or sys.argv)
    app.setApplicationName("CleanPilot - Windows 磁盘清理助手")
    app.setOrganizationName("CleanPilot")
    app.setStyleSheet(load_stylesheet())
    return app


def main() -> int:
    app = create_application(sys.argv)
    window = DiskWindow()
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
