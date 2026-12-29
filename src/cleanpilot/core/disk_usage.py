from __future__ import annotations

import csv
import ntpath
import os
import shutil
import stat
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from typing import Callable

from cleanpilot.core.path_utils import app_data_dir, project_root


class ScanCancelled(Exception):
    pass


@dataclass(slots=True, eq=False)
class DiskEntry:
    name: str
    directory: bool
    logical: int = 0
    allocated: int | None = None
    modified_ns: int = 0
    file_id: int = 0
    blocked: bool = False
    parent: DiskEntry | None = None
    children: list[DiskEntry] = field(default_factory=list)

    @property
    def size(self) -> int:
        return self.allocated if self.allocated is not None else self.logical

    @property
    def path(self) -> str:
        names = [self.name]
        parent = self.parent
        while parent is not None:
            names.append(parent.name)
            parent = parent.parent
        return ntpath.join(*reversed(names)) if os.name == "nt" else os.path.join(*reversed(names))

    def walk(self):
        stack = [self]
        while stack:
            entry = stack.pop()
            yield entry
            stack.extend(reversed(entry.children))


@dataclass(slots=True)
class DiskScan:
    root: DiskEntry
    source: str
    skipped: int = 0
    partial: bool = False


def sort_entries(entries: list[DiskEntry]) -> None:
    entries.sort(key=lambda item: (-item.size, item.name.casefold(), item.name))


def parse_windirstat_csv(report: Path, root: Path, stop: Event) -> DiskScan:
    root_text = ntpath.normpath(str(root))
    scan_root = DiskEntry(root_text, True)
    parents = {ntpath.normcase(root_text): scan_root}
    root_found = False
    skipped = 0
    with report.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.reader(stream)
        # WinDirStat localizes column labels, but writes these fields in fixed order.
        if len(next(rows, [])) not in (9, 10):
            raise ValueError("WinDirStat 报告格式不受支持")
        for row in rows:
            if stop.is_set():
                raise ScanCancelled
            if len(row) not in (9, 10):
                raise ValueError("WinDirStat 报告不完整")
            path = ntpath.normpath(row[0])
            key = ntpath.normcase(path)
            flags = int(row[7], 16)
            kind = flags & 0x1FFF
            if kind not in (2, 4, 8):
                continue
            if key == ntpath.normcase(root_text):
                entry = scan_root
                root_found = True
            else:
                parent = parents.get(ntpath.normcase(ntpath.dirname(path)))
                if parent is None:
                    continue
                entry = DiskEntry(ntpath.basename(path), kind != 8, parent=parent)
                parent.children.append(entry)
                if entry.directory:
                    parents[key] = entry
            entry.logical = max(0, int(row[3]))
            entry.allocated = max(0, int(row[4])) if row[4] else None
            if not entry.directory and row[6].endswith("Z"):
                try:
                    entry.modified_ns = int(datetime.fromisoformat(row[6]).timestamp()) * 1_000_000_000
                except (ValueError, OSError, OverflowError):
                    pass
            entry.file_id = int(row[8], 16)
            entry.blocked = bool(flags & (0x4000 | 0x00F00000 | 0x08000000)) or bool(entry.parent and entry.parent.blocked)
            skipped += bool(flags & 0x4000)
    if not root_found:
        raise ValueError("报告中找不到所选扫描位置")
    for entry in parents.values():
        sort_entries(entry.children)
    return DiskScan(scan_root, "WinDirStat", skipped, bool(skipped))


def find_windirstat(configured: str = "") -> Path | None:
    if configured:
        return Path(configured) if Path(configured).is_file() else None
    candidates = [project_root() / "tools" / "WinDirStat.exe"]
    if executable := shutil.which("WinDirStat.exe"):
        candidates.append(Path(executable))
    for key in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
        if folder := os.environ.get(key):
            candidates.append(Path(folder) / "WinDirStat" / "WinDirStat.exe")
    return next((path for path in candidates if path.is_file()), None)


def supports_export(executable: Path) -> bool:
    try:
        import pywintypes
        import win32api
    except ImportError:
        return False
    try:
        info = win32api.GetFileVersionInfo(str(executable), "\\")
        ms = info["FileVersionMS"]
        return (ms >> 16, ms & 0xFFFF) >= (2, 5)
    except (pywintypes.error, OSError, KeyError):
        return False


def run_windirstat(executable: Path, root: Path, stop: Event, progress: Callable[[str], None]) -> DiskScan:
    progress("WinDirStat 正在读取磁盘…")
    work_dir = app_data_dir() / "scan"
    work_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="report-", dir=work_dir) as temp:
        report = Path(temp) / "scan.csv"
        target = str(root).rstrip("\\") if len(str(root)) == 3 else str(root)
        with subprocess.Popen(
            [str(executable), "/SaveTo", str(report), target],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ) as process:
            while process.poll() is None:
                if stop.wait(0.12):
                    try:
                        process.terminate()
                    except ProcessLookupError:
                        pass
                    raise ScanCancelled
            if not report.is_file():
                raise OSError("WinDirStat 未生成报告")
            exit_code = process.returncode
        progress("正在整理磁盘占用…")
        result = parse_windirstat_csv(report, root, stop)
        result.partial |= exit_code != 0
        return result


def is_reparse(info: os.stat_result) -> bool:
    return bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT) or stat.S_ISLNK(info.st_mode)


def scan_local(root: Path, stop: Event, progress: Callable[[str], None]) -> DiskScan:
    entry = DiskEntry(str(root), True)
    result = DiskScan(entry, "本地扫描")
    scanned = 0
    pending = [(entry, str(root), False)]
    while pending:
        if stop.is_set():
            raise ScanCancelled
        parent, path, visited = pending.pop()
        if visited:
            parent.logical = sum(child.logical for child in parent.children)
            sort_entries(parent.children)
            continue
        pending.append((parent, path, True))
        try:
            with os.scandir(path) as listing:
                for child in listing:
                    if stop.is_set():
                        raise ScanCancelled
                    try:
                        info = child.stat(follow_symlinks=False)
                    except OSError:
                        result.skipped += 1
                        continue
                    directory = stat.S_ISDIR(info.st_mode)
                    linked = is_reparse(info)
                    if not directory and not stat.S_ISREG(info.st_mode) and not linked:
                        continue
                    item = DiskEntry(child.name, directory, 0 if directory or linked else info.st_size,
                                     modified_ns=info.st_mtime_ns, file_id=info.st_ino, blocked=linked, parent=parent)
                    parent.children.append(item)
                    if directory and not linked:
                        pending.append((item, child.path, False))
                    elif linked:
                        result.skipped += 1
                    scanned += 1
                    if scanned % 4096 == 0:
                        progress(f"本地扫描 · 已读取 {scanned:,} 项")
        except OSError:
            parent.blocked = True
            result.skipped += 1
    result.partial = bool(result.skipped)
    return result


def scan_disk(root: Path, configured: str, stop: Event, progress: Callable[[str], None]) -> DiskScan:
    if is_reparse(root.lstat()) or not root.is_dir():
        raise OSError("请选择磁盘或普通文件夹")
    executable = find_windirstat(configured)
    if executable and supports_export(executable):
        try:
            return run_windirstat(executable, root, stop, progress)
        except (OSError, ValueError, csv.Error):
            progress("WinDirStat 导出失败，正在本地扫描…")
    else:
        progress("正在本地扫描…")
    return scan_local(root, stop, progress)
