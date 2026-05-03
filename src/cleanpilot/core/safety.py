from __future__ import annotations

from pathlib import Path

from cleanpilot.core.path_utils import expand_env_vars


FORBIDDEN_ROOTS = [
    "C:\\",
    r"C:\Windows",
    r"C:\Windows\System32",
    r"C:\Program Files",
    r"C:\Program Files (x86)",
    r"C:\Users",
    r"%USERPROFILE%",
    r"%APPDATA%",
    r"%LOCALAPPDATA%",
]


def normalize_path(path: str) -> Path:
    expanded = expand_env_vars(path)
    candidate = Path(expanded).expanduser()
    if not candidate.is_absolute():
        candidate = candidate.absolute()
    return candidate.resolve(strict=False)


def _path_key(path: Path) -> str:
    text = str(path.resolve(strict=False)).replace("/", "\\")
    return text.rstrip("\\").casefold()


def is_forbidden_root(path: Path) -> bool:
    candidate_key = _path_key(path)
    for raw in FORBIDDEN_ROOTS:
        expanded = expand_env_vars(raw)
        if "%" in expanded:
            continue
        forbidden = normalize_path(expanded)
        if candidate_key == _path_key(forbidden):
            return True
    return False


def validate_clean_path(path: str) -> tuple[bool, str]:
    try:
        normalized = normalize_path(path)
    except OSError as exc:
        return False, f"路径无法解析: {exc}"

    if is_forbidden_root(normalized):
        return False, "路径是禁止清理的危险根目录"

    if not normalized.exists():
        return False, "路径不存在，扫描时会自动跳过"

    return True, "路径检查通过"
