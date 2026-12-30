from __future__ import annotations

import ntpath
import os
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from threading import Event

from cleanpilot.core.disk_usage import DiskEntry, is_reparse
from cleanpilot.core.path_utils import app_data_dir, project_root
from cleanpilot.core.recycle_worker import submit_recycle_batch


@dataclass(frozen=True, slots=True)
class Advice:
    category: str
    status: str
    description: str
    impact: str


TEMP = Advice("Windows 临时文件", "可考虑清理", "安装程序和应用运行时生成的临时文件。",
              "先关闭相关程序。正在使用或扫描后发生变化的文件会跳过。")
BROWSER = Advice("浏览器网页缓存", "可考虑清理", "保存网页图片和脚本等可重新下载的资源。",
                 "建议先关闭浏览器。网页首次重新打开时可能加载稍慢。")
PROTECTED = Advice("Windows 系统区域", "系统保护", "此位置由 Windows 或已安装软件管理。",
                   "建议使用 Windows 存储设置或卸载程序处理。")
PERSONAL = Advice("个人文件", "先确认", "这里可能包含自己保存的文件或备份。",
                  "先打开位置确认用途，以及是否还有其他副本。")
APPDATA = Advice("应用数据", "建议保留", "这里可能存放应用设置、登录信息、缓存或离线数据。",
                 "优先使用应用内的存储管理功能。")
UNKNOWN = Advice("未识别项目", "先确认", "仅凭扫描结果无法确认用途。",
                 "先打开所在位置核实。涉及应用数据时，优先通过应用自身管理。")
SKIPPED = Advice("扫描受限", "建议保留", "此项目可能是链接、共享分配的文件，或扫描时无法完整访问。",
                 "占用统计可能不完整，请先在资源管理器中确认。")

SYSTEM_DIRECTORIES = {"Windows", "Program Files", "Program Files (x86)", "ProgramData", "Boot", "EFI", "Recovery"}
VOLUME_DIRECTORIES = {"system volume information", "$recycle.bin"}
VOLUME_FILES = {"pagefile.sys", "swapfile.sys", "hiberfil.sys"}


def path_key(path: str) -> str:
    return ntpath.normcase(ntpath.normpath(path)).rstrip("\\")


def cache_roots() -> dict[str, Advice]:
    base = os.environ.get("LOCALAPPDATA")
    if not base or not ntpath.isabs(base) or not ntpath.splitdrive(base)[0].endswith(":"):
        return {}
    return {
        ntpath.normcase(ntpath.normpath(ntpath.join(base, relative))): advice
        for relative, advice in (
            ("Temp", TEMP),
            (r"Microsoft\Edge\User Data\Default\Cache", BROWSER),
            (r"Google\Chrome\User Data\Default\Cache", BROWSER),
        )
    }


class DiskPolicy:
    def __init__(self) -> None:
        self.caches = cache_roots()
        system_drive = os.environ.get("SystemDrive", "C:").rstrip("\\/") + "\\"
        self.system_trees = {path_key(ntpath.join(system_drive, directory)) for directory in SYSTEM_DIRECTORIES}
        self.system_trees.update(path_key(p) for p in (os.environ.get("SystemRoot"), os.environ.get("ProgramFiles"),
                                 os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramData"), os.environ.get("ProgramW6432"))
                                 if p and ntpath.isabs(p))
        self.protected_trees = {
            path_key(p) for p in (str(app_data_dir()),
                                  str(project_root()) if getattr(sys, "frozen", False) else "")
            if p and ntpath.isabs(p)
        }
        self.temp_roots = {root for root, advice in self.caches.items() if advice is TEMP}
        home = os.environ.get("USERPROFILE", "")
        libraries = ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos", "AppData")
        self.preserved_roots = {
            path_key(p) for p in (home, os.environ.get("APPDATA", ""), os.environ.get("LOCALAPPDATA", ""),
                                  *(ntpath.join(home, name) for name in libraries), *self.caches, str(project_root()))
            if p and ntpath.isabs(p)
        }
        for p in (os.environ.get("TEMP"), os.environ.get("TMP")):
            if not p or not ntpath.isabs(p):
                continue
            path = path_key(p)
            drive, tail = ntpath.splitdrive(path)
            if (len(drive) == 2 and tail and path not in self.preserved_roots
                    and not any(root.startswith(path + "\\") for root in self.preserved_roots | self.protected_trees)):
                self.temp_roots.add(path)
            self.preserved_roots.add(path)

    def classify(self, entry: DiskEntry) -> Advice:
        if entry.blocked:
            return SKIPPED
        path = ntpath.normcase(ntpath.normpath(entry.path))
        _, tail = ntpath.splitdrive(path)
        parts = tail.strip("\\").split("\\")
        if self.is_system_path(path):
            return PROTECTED
        for root, advice in self.caches.items():
            if path == root or path.startswith(root + "\\"):
                return advice
        if path_key(path) in self.temp_roots:
            return TEMP
        if "appdata" in parts:
            return APPDATA
        if parts[0] == "users":
            return PERSONAL
        return UNKNOWN

    def is_system_path(self, path: str) -> bool:
        _, tail = ntpath.splitdrive(path)
        first, _, rest = tail.strip("\\").partition("\\")
        return (first in VOLUME_DIRECTORIES or (not rest and first in VOLUME_FILES)
                or any(path == root or path.startswith(root + "\\") for root in self.system_trees))

    def recycle_block_reason(self, entry: DiskEntry) -> str | None:
        path = path_key(entry.path)
        drive, tail = ntpath.splitdrive(path)
        parts = tail.strip("\\").split("\\")
        if self.is_system_path(path):
            return "受保护的 Windows 系统位置"
        if entry.blocked:
            return "扫描受限，或项目是链接、共享分配文件"
        if entry.parent is None or len(drive) != 2 or not drive.endswith(":") or not tail:
            return "此位置不能直接移到回收站"
        if path in self.preserved_roots or any(
            path == root or path.startswith(root + "\\") or root.startswith(path + "\\")
            for root in self.protected_trees | self.system_trees
        ):
            return "此目录受保护，需要保留"
        if entry.directory and (
            (parts[0] == "users" and len(parts) <= 2)
            or any(root.startswith(path + "\\") for root in self.preserved_roots)
        ):
            return "此目录包含需要保留的位置"
        return None

    def selectable(self, entry: DiskEntry) -> bool:
        return self.recycle_block_reason(entry) is None

    def can_empty(self, entry: DiskEntry) -> bool:
        if not entry.directory or entry.blocked or not entry.children:
            return False
        path = path_key(entry.path)
        known = path in self.temp_roots or path in self.caches
        scoped = entry.parent is None and self.classify(entry) in (TEMP, BROWSER)
        return (known or scoped) and any(self.selectable(child) for child in entry.children)

    def cleanup_groups(self, root: DiskEntry):
        roots = self.temp_roots | self.caches.keys()
        stack = [root]
        while stack:
            entry = stack.pop()
            if entry.blocked or not entry.directory:
                continue
            if self.can_empty(entry):
                yield entry
            elif any(cache.startswith(path_key(entry.path) + "\\") for cache in roots):
                stack.extend(child for child in reversed(entry.children) if child.directory)

    def cleanup_group_label(self, entry: DiskEntry) -> str:
        path = path_key(entry.path)
        if path in self.temp_roots:
            return "用户临时文件"
        if self.caches.get(path) is BROWSER:
            return "Edge 网页缓存" if "\\microsoft\\edge\\" in path else "Chrome 网页缓存"
        return ntpath.basename(entry.path) or entry.name


def verified_info(entry: DiskEntry, policy: DiskPolicy) -> os.stat_result:
    if not policy.selectable(entry):
        raise ValueError("此项目不在允许清理的范围内")
    path = Path(entry.path)
    if not path.is_absolute() or len(path.drive) != 2 or any(part in (".", "..") or ":" in part for part in path.parts[1:]):
        raise ValueError("路径不受支持")
    for ancestor in reversed(path.parents):
        info = ancestor.lstat()
        if is_reparse(info) or not stat.S_ISDIR(info.st_mode):
            raise ValueError("目录路径包含链接或挂载点")
    return verify_entry_info(entry, path.lstat())


def verify_entry_info(entry: DiskEntry, info: os.stat_result) -> os.stat_result:
    correct_type = stat.S_ISDIR(info.st_mode) if entry.directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    if (is_reparse(info) or not correct_type
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_SYSTEM):
        raise ValueError("此路径的类型不允许清理")
    if (not entry.directory and info.st_size != entry.logical) or (entry.file_id and info.st_ino != entry.file_id):
        raise ValueError("项目在扫描后发生变化，请重新扫描")
    if entry.modified_ns and not entry.modified_ns <= info.st_mtime_ns < entry.modified_ns + 1_000_000_000:
        raise ValueError("项目在扫描后发生变化，请重新扫描")
    return info


def fingerprint(info: os.stat_result) -> tuple[int, ...]:
    return info.st_dev, info.st_ino, info.st_size, info.st_ctime_ns, info.st_mtime_ns


def verify_folder_contents(entry: DiskEntry, policy: DiskPolicy, stop: Event | None = None) -> None:
    pending = [(entry, entry.path)]
    while pending:
        folder, path = pending.pop()
        expected = {child.name: child for child in folder.children}
        with os.scandir(path) as listing:
            for actual in listing:
                if stop is not None and stop.is_set():
                    raise InterruptedError("已停止核对")
                child = expected.pop(actual.name, None)
                if child is None:
                    raise ValueError("文件夹有新增或未扫描的内容，请重新扫描")
                if not policy.selectable(child):
                    raise ValueError(f"文件夹包含不能移动的项目：{actual.name}")
                verify_entry_info(child, os.lstat(actual.path))
                if child.directory:
                    pending.append((child, actual.path))
        if expected:
            raise ValueError("文件夹内容在扫描后发生变化，请重新扫描")


def recycle_entries(selected: dict[DiskEntry, tuple[int, ...]], policy: DiskPolicy, *, stop: Event | None = None, progress=None):
    stop = stop or Event()
    progress = progress or (lambda _message: None)
    moved = []
    failures = []
    items = list(selected.items())
    total = len(items)
    for start in range(0, total, 32):
        if stop.is_set():
            break
        batch = []
        for index, (entry, before) in enumerate(items[start:start + 32], start + 1):
            if stop.is_set():
                break
            if entry.directory or index == start + 1:
                progress(f"正在核对 {index} / {total} · {entry.name}")
            try:
                if fingerprint(verified_info(entry, policy)) != before:
                    raise ValueError("项目在选中后发生变化，请重新扫描")
                if entry.directory:
                    verify_folder_contents(entry, policy, stop)
                    if fingerprint(verified_info(entry, policy)) != before:
                        raise ValueError("文件夹在核对期间发生变化，请重新扫描")
            except (OSError, ValueError) as exc:
                if not stop.is_set():
                    failures.append((entry, str(exc)))
            else:
                batch.append(entry)
        if not batch or stop.is_set():
            continue
        def waiting(elapsed: int) -> None:
            minutes, seconds = divmod(elapsed, 60)
            progress(f"Windows 正在准备或移动 · 本批已等 {minutes:02d}:{seconds:02d} · 已处理 {start} / {total}")

        try:
            problem = submit_recycle_batch([entry.path for entry in batch], stop, on_wait=waiting)
        except OSError as exc:
            problem = str(exc)
        for entry in batch:
            if os.path.lexists(entry.path):
                failures.append((entry, problem or "Windows 未移动此项目，可能正在使用"))
            else:
                moved.append(entry)
    return moved, failures
