"""Event table: JSONL reading and writing, and the shared column conventions."""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .plan import Version

COLUMNS = [
    "event_id",
    "device_id",
    "platform",
    "app_version",
    "name",
    "source",
    "client_ts",
    "server_ts",
    "props",
]


def frame_from_records(records: Iterable[dict[str, Any]]) -> pd.DataFrame:
    """Build the canonical event frame. Server events have ``client_ts`` NaN."""
    rows = []
    for rec in records:
        client_ts = rec.get("client_ts")
        app_version = str(rec["app_version"])
        try:
            Version.parse(app_version)
        except ValueError as exc:
            raise ValueError(
                f"event {rec['event_id']}: malformed app_version {app_version!r}"
            ) from exc
        rows.append(
            (
                str(rec["event_id"]),
                str(rec["device_id"]),
                str(rec["platform"]),
                app_version,
                str(rec["name"]),
                str(rec.get("source", "client")),
                np.nan if client_ts is None else float(client_ts),
                float(rec["server_ts"]),
                dict(rec.get("props") or {}),
            )
        )
    return pd.DataFrame(rows, columns=COLUMNS)


def _iter_lines(path: Path) -> Iterator[dict[str, Any]]:
    with open(path, encoding="utf-8") as handle:
        for number, line in enumerate(handle, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{number}: invalid JSON ({exc.msg})") from exc


def read_events(path: str | Path) -> pd.DataFrame:
    return frame_from_records(_iter_lines(Path(path)))


def record_to_line(rec: dict[str, Any]) -> str:
    client_ts = rec.get("client_ts")
    out = {
        "event_id": rec["event_id"],
        "device_id": rec["device_id"],
        "platform": rec["platform"],
        "app_version": rec["app_version"],
        "name": rec["name"],
        "source": rec["source"],
        "client_ts": None if client_ts is None else round(float(client_ts), 3),
        "server_ts": round(float(rec["server_ts"]), 3),
        "props": rec["props"],
    }
    return json.dumps(out, sort_keys=True, separators=(",", ":"))


def write_events(path: str | Path, records: Iterable[dict[str, Any]]) -> int:
    count = 0
    with open(path, "w", encoding="utf-8") as handle:
        for rec in records:
            handle.write(record_to_line(rec) + "\n")
            count += 1
    return count


def is_missing(value: Any) -> bool:
    return value is None or (isinstance(value, float) and np.isnan(value))
