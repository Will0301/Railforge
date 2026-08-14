"""Bid validation and scope manifest helpers."""

from __future__ import annotations

import os
from pathlib import PurePosixPath

from .constants import IGNORED_SCOPE_PREFIXES, RISK_LEVELS
from .errors import RailforgeError


def validate_bid(bid: dict, current_task: str | None) -> list[str]:
    required_fields = {
        "task",
        "summary",
        "create_files",
        "modify_files",
        "delete_files",
        "tests_expected",
        "risk",
    }
    if not isinstance(bid, dict):
        raise RailforgeError("BID_INVALID", "Bid must be an object")

    missing = sorted(required_fields - set(bid))
    if missing:
        raise RailforgeError("BID_INVALID", f"Missing bid fields: {', '.join(missing)}")

    if not isinstance(bid["task"], str) or not bid["task"]:
        raise RailforgeError("BID_INVALID", "Bid task must be a non-empty string")
    if current_task and bid["task"] != current_task:
        raise RailforgeError("BID_INVALID", "Bid task must match current_task")
    if not isinstance(bid["summary"], str) or not bid["summary"].strip():
        raise RailforgeError("BID_INVALID", "Bid summary must be a non-empty string")
    if bid["risk"] not in RISK_LEVELS:
        raise RailforgeError("BID_INVALID", f"Unsupported bid risk: {bid['risk']}")

    combined: list[str] = []
    for field in ("create_files", "modify_files", "delete_files", "tests_expected"):
        value = bid[field]
        if not isinstance(value, list):
            raise RailforgeError("BID_INVALID", f"{field} must be a list")
        for path in value:
            normalized = validate_relative_scope_path(path)
            combined.append(normalized)

    duplicates = {path for path in combined if combined.count(path) > 1}
    if duplicates:
        raise RailforgeError("BID_INVALID", f"Duplicate bid paths: {', '.join(sorted(duplicates))}")

    return sorted(set(combined))


def validate_relative_scope_path(path: str) -> str:
    if not isinstance(path, str) or not path.strip():
        raise RailforgeError("BID_INVALID", "Scope paths must be non-empty strings")
    if os.path.isabs(path):
        raise RailforgeError("BID_INVALID", f"Absolute path not allowed: {path}")
    normalized = path.replace("\\", "/")
    pure = PurePosixPath(normalized)
    if str(pure).startswith("../") or ".." in pure.parts:
        raise RailforgeError("BID_INVALID", f"Parent path traversal not allowed: {path}")
    if pure.parts and pure.parts[0] == ".git":
        raise RailforgeError("BID_INVALID", f".git paths are forbidden: {path}")
    if pure.parts[:2] == (".railforge", "runtime"):
        raise RailforgeError("BID_INVALID", f"Runtime paths are forbidden: {path}")
    if str(pure) in {".", ""}:
        raise RailforgeError("BID_INVALID", f"Invalid path: {path}")
    return str(pure)


def path_within_scope(path: str, allowed_paths: set[str], always_allowed: list[str]) -> bool:
    normalized = path.replace("\\", "/")
    if any(normalized.startswith(prefix) for prefix in IGNORED_SCOPE_PREFIXES):
        return True
    if normalized in allowed_paths:
        return True
    for prefix in always_allowed:
        normalized_prefix = prefix.replace("\\", "/")
        if normalized_prefix.endswith("/"):
            if normalized.startswith(normalized_prefix):
                return True
        elif normalized == normalized_prefix:
            return True
    return False
