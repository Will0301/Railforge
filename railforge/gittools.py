"""Git helpers."""

from __future__ import annotations

import subprocess
from pathlib import Path

from .errors import RailforgeError


def run_git(root: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["git", *args],
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )
    if check and result.returncode != 0:
        output = result.stderr.strip() or result.stdout.strip() or "git command failed"
        raise RailforgeError("GIT_ERROR", output)
    return result


def is_git_repo(root: Path) -> bool:
    result = subprocess.run(
        ["git", "rev-parse", "--is-inside-work-tree"],
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )
    return result.returncode == 0 and result.stdout.strip() == "true"


def current_hooks_path(root: Path) -> str | None:
    result = run_git(root, "config", "--get", "core.hooksPath", check=False)
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def modified_paths(root: Path) -> set[str]:
    result = run_git(root, "status", "--porcelain")
    paths: set[str] = set()
    for raw_line in result.stdout.splitlines():
        if not raw_line:
            continue
        entry = raw_line[3:]
        if " -> " in entry:
            old_path, new_path = entry.split(" -> ", 1)
            paths.add(_strip_quotes(old_path))
            paths.add(_strip_quotes(new_path))
            continue
        paths.add(_strip_quotes(entry))
    return paths


def _strip_quotes(path: str) -> str:
    if len(path) >= 2 and path[0] == '"' and path[-1] == '"':
        return path[1:-1]
    return path
