from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from typing import Callable

from cleanpilot.core.path_utils import app_data_dir


def recycle_from_file(request: Path) -> int:
    import pythoncom
    from win32com.shell import shell, shellcon

    work = (app_data_dir() / "recycle").resolve()
    request = request.resolve(strict=True)
    if request.name != "paths.json" or request.parent.parent != work or not request.parent.name.startswith("batch-"):
        return 2
    paths = json.loads(request.read_text(encoding="utf-8"))
    if not isinstance(paths, list) or not 1 <= len(paths) <= 32 or any(not isinstance(path, str) for path in paths):
        return 2
    pythoncom.CoInitialize()
    try:
        operation = pythoncom.CoCreateInstance(shell.CLSID_FileOperation, None, pythoncom.CLSCTX_ALL,
                                               shell.IID_IFileOperation)
        flags = shellcon.FOF_SILENT | shellcon.FOF_NOCONFIRMATION | shellcon.FOF_NOERRORUI
        operation.SetOperationFlags(flags | 0x00080000 | 0x20000000)  # Recycle, record undo.
        for path in paths:
            try:
                item = shell.SHCreateItemFromParsingName(path, None, shell.IID_IShellItem)
                operation.DeleteItem(item, None)
            except pythoncom.com_error:
                continue
        operation.PerformOperations()
        return int(operation.GetAnyOperationsAborted())
    finally:
        pythoncom.CoUninitialize()


def submit_recycle_batch(
    paths: list[str], stop: Event, *, on_wait: Callable[[int], None] | None = None,
) -> str | None:
    if stop.is_set():
        return "已停止，未提交给 Windows 回收站"
    work = app_data_dir() / "recycle"
    work.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="batch-", dir=work) as directory:
        request = Path(directory) / "paths.json"
        request.write_text(json.dumps(paths, ensure_ascii=False), encoding="utf-8")
        command = [sys.executable]
        if not getattr(sys, "frozen", False):
            command.append(str(Path(__file__).resolve().parents[1] / "app.py"))
        command.extend(("--recycle-worker", str(request)))
        proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        started = time.monotonic()
        last_elapsed = -1
        try:
            while proc.poll() is None:
                elapsed = int(time.monotonic() - started)
                if on_wait is not None and elapsed != last_elapsed:
                    on_wait(elapsed)
                    last_elapsed = elapsed
                if stop.wait(.1):
                    return "已请求停止，Windows 未确认此项目是否移动"
            return None if proc.returncode == 0 else "Windows 未能完成移动，文件可能正在使用或回收站不可用"
        finally:
            if proc.poll() is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
            proc.wait()
