"""Repository location helpers."""

from __future__ import annotations

import os
from pathlib import Path

from .errors import RailforgeError


def find_repo_root(start: str | os.PathLike[str] | None = None) -> Path:
    env_root = os.environ.get("RAILFORGE_ROOT")
    if env_root:
        root = Path(env_root).resolve()
        if not (root / ".railforge").exists():
            raise RailforgeError("RAILFORGE_NOT_FOUND", f"Missing .railforge under {root}")
        return root

    current = Path(start or os.getcwd()).resolve()
    for candidate in (current, *current.parents):
        if (candidate / ".railforge").exists():
            return candidate

    raise RailforgeError("RAILFORGE_NOT_FOUND", "Unable to locate repository root")
