from __future__ import annotations

from pathlib import Path

from cleanpilot.core.path_utils import expand_env_vars
from cleanpilot.core.safety import is_forbidden_root, normalize_path


def _path_key(path: Path) -> str:
    return str(path.resolve(strict=False)).replace("/", "\\").rstrip("\\").casefold()


def _is_same_or_child(child: Path, parent: Path) -> bool:
    child_key = _path_key(child)
    parent_key = _path_key(parent)
    return child_key == parent_key or child_key.startswith(parent_key + "\\")


def _target_drive_exists(path: Path) -> bool:
    anchor = path.anchor
    if not anchor:
        return False
    return Path(anchor).exists()


def _is_c_drive(path: Path) -> bool:
    drive = path.drive.casefold()
    return drive == "c:"


def validate_migration_paths(source_path: str, target_path: str) -> tuple[bool, list[str], list[str]]:
    warnings: list[str] = []
    errors: list[str] = []

    try:
        source = normalize_path(source_path)
        target = normalize_path(target_path)
    except OSError as exc:
        return False, warnings, [f"路径无法解析: {exc}"]

    if not Path(expand_env_vars(source_path)).is_absolute():
        errors.append("源路径必须是绝对路径。")
    if not Path(expand_env_vars(target_path)).is_absolute():
        errors.append("目标路径必须是绝对路径。")

    if is_forbidden_root(source):
        errors.append("源路径是禁止迁移的危险目录。")

    if _path_key(source) == _path_key(target):
        errors.append("目标路径不能等于源路径。")
    elif _is_same_or_child(target, source):
        errors.append("目标路径不能位于源路径内部。")
    elif _is_same_or_child(source, target):
        errors.append("源路径不能位于目标路径内部。")

    if not _target_drive_exists(target):
        errors.append("目标路径所在磁盘不存在。")

    if _is_c_drive(target):
        warnings.append("目标路径仍在 C 盘，无法达到释放 C 盘空间的目的。")

    return not errors, warnings, errors

