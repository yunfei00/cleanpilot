from __future__ import annotations

import ctypes
import os
import subprocess
from pathlib import Path


FILE_ATTRIBUTE_REPARSE_POINT = 0x0400
INVALID_FILE_ATTRIBUTES = 0xFFFFFFFF


class JunctionError(RuntimeError):
    pass


def is_junction(path: str | Path) -> bool:
    path_obj = Path(path)
    if not path_obj.exists():
        return False
    if os.name != "nt":
        return os.path.islink(path_obj)
    attrs = ctypes.windll.kernel32.GetFileAttributesW(str(path_obj))
    if attrs == INVALID_FILE_ATTRIBUTES:
        return False
    return bool(attrs & FILE_ATTRIBUTE_REPARSE_POINT)


def create_junction(source_path: str | Path, target_path: str | Path) -> None:
    source = Path(source_path)
    target = Path(target_path)
    command = ["cmd", "/c", "mklink", "/J", str(source), str(target)]
    result = subprocess.run(command, capture_output=True, text=True, shell=False)
    if result.returncode != 0:
        message = (result.stderr or result.stdout or "mklink /J 执行失败").strip()
        raise JunctionError(message)


def remove_junction(source_path: str | Path) -> None:
    source = Path(source_path)
    if not is_junction(source):
        raise JunctionError("路径不是 Junction，拒绝删除。")
    result = subprocess.run(["cmd", "/c", "rmdir", str(source)], capture_output=True, text=True, shell=False)
    if result.returncode != 0:
        message = (result.stderr or result.stdout or "rmdir Junction 失败").strip()
        raise JunctionError(message)


def read_junction_target(source_path: str | Path) -> str | None:
    return None

