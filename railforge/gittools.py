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


def changed_line_count(root: Path, ignored_prefixes: tuple[str, ...] = ()) -> int:
    """Count lines changed against HEAD (tracked diffs plus untracked files)."""
    total = 0
    diff = run_git(root, "diff", "HEAD", "--numstat", "--no-renames")
    for raw_line in diff.stdout.splitlines():
        parts = raw_line.split("\t", 2)
        if len(parts) != 3 or _is_ignored(parts[2], ignored_prefixes):
            continue
        added, deleted, _ = parts
        if added.isdigit() and deleted.isdigit():
            total += int(added) + int(deleted)

    untracked = run_git(root, "ls-files", "--others", "--exclude-standard", "-z")
    for name in untracked.stdout.split("\0"):
        if not name or _is_ignored(name, ignored_prefixes):
            continue
        try:
            data = (root / name).read_bytes()
        except OSError:
            continue
        if b"\0" in data:
            continue
        total += data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)
    return total


def _is_ignored(path: str, prefixes: tuple[str, ...]) -> bool:
    normalized = _strip_quotes(path).replace("\\", "/")
    return any(normalized.startswith(prefix) for prefix in prefixes)


def _strip_quotes(path: str) -> str:
    if len(path) >= 2 and path[0] == '"' and path[-1] == '"':
        return path[1:-1]
    return path
