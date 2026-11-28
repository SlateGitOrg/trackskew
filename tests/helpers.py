"""Test helpers."""

from __future__ import annotations

import re

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def clean_text(text: str) -> str:
    """Strip ANSI codes and collapse runs of whitespace per line."""
    return "\n".join(" ".join(line.split()) for line in ANSI.sub("", text).splitlines())


def make_event(
    event_id,
    device,
    name,
    client_ts,
    server_ts,
    props=None,
    platform="android",
    version="5.3.0",
    source="client",
):
    return {
        "event_id": event_id,
        "device_id": device,
        "platform": platform,
        "app_version": version,
        "name": name,
        "source": source,
        "client_ts": client_ts,
        "server_ts": server_ts,
        "props": props or {},
    }
