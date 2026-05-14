from __future__ import annotations

import os
import re
import sys
from pathlib import Path


_ENV_PATTERN = re.compile(r"%([^%]+)%")


def expand_env_vars(path: str) -> str:
    """Expand Windows-style and Python-supported environment variables."""

    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        return os.environ.get(key, match.group(0))

    return os.path.expanduser(os.path.expandvars(_ENV_PATTERN.sub(replace, path)))


def expand_path(path: str) -> Path:
    return Path(expand_env_vars(path))


def project_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[3]


def resource_root() -> Path:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass).resolve()
    return project_root()
