"""Audit log helpers with hash chaining."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from .errors import RailforgeError
from .io import canonical_json


def utc_timestamp() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def read_events(path: Path) -> list[dict]:
    if not path.exists():
        return []
    events = []
    for line_number, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not raw_line.strip():
            continue
        try:
            events.append(json.loads(raw_line))
        except json.JSONDecodeError as exc:
            raise RailforgeError(
                "STATE_CORRUPTED",
                f"Invalid JSONL in {path} at line {line_number}: {exc}",
            ) from exc
    return events


def append_event(path: Path, event: dict) -> dict:
    events = read_events(path)
    previous_hash = events[-1]["hash"] if events else ""

    payload = dict(event)
    payload.setdefault("timestamp", utc_timestamp())
    payload["previous_hash"] = previous_hash
    payload["hash"] = _hash_event(payload)

    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, sort_keys=True, ensure_ascii=True))
        handle.write("\n")
        handle.flush()
    return payload


def verify_chain(path: Path) -> None:
    previous_hash = ""
    for index, event in enumerate(read_events(path), start=1):
        recorded_hash = event.get("hash")
        if not recorded_hash:
            raise RailforgeError("STATE_CORRUPTED", f"Missing event hash at line {index}")
        if event.get("previous_hash", "") != previous_hash:
            raise RailforgeError("STATE_CORRUPTED", f"Broken audit chain at line {index}")
        expected_hash = _hash_event(event)
        if expected_hash != recorded_hash:
            raise RailforgeError("STATE_CORRUPTED", f"Broken audit hash at line {index}")
        previous_hash = recorded_hash


def _hash_event(event: dict) -> str:
    payload = dict(event)
    previous_hash = payload.pop("previous_hash", "")
    payload.pop("hash", None)
    material = previous_hash + canonical_json(payload)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()
