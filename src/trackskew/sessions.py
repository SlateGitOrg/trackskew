"""Session reconstruction on corrected time."""

from __future__ import annotations

import pandas as pd

SESSION_GAP_S = 1800.0


def build_sessions(events: pd.DataFrame, gap: float = SESSION_GAP_S) -> pd.DataFrame:
    """Order each device's events on ``ts`` (client events on corrected client time, server
    events on server time, interleaved) and start a new session after more than ``gap`` seconds
    of inactivity. Adds ``session_id`` and ``position`` (0-based within the session)."""
    ordered = events.sort_values(["device_id", "ts", "event_id"], kind="stable").copy()
    prev = ordered.groupby("device_id", sort=False)["ts"].shift()
    new_session = prev.isna() | ((ordered["ts"] - prev) > gap)
    index = new_session.groupby(ordered["device_id"], sort=False).cumsum().astype(int) - 1
    ordered["session_id"] = ordered["device_id"] + "#" + index.astype(str)
    ordered["position"] = ordered.groupby("session_id", sort=False).cumcount()
    return ordered.reset_index(drop=True)


def summarize_sessions(sessions: pd.DataFrame) -> pd.DataFrame:
    """One row per session. Platform and version come from the session's first event."""
    first = sessions[sessions["position"] == 0].set_index("session_id")
    grouped = sessions.groupby("session_id", sort=False)["ts"]
    out = pd.DataFrame(
        {
            "device_id": first["device_id"],
            "platform": first["platform"],
            "app_version": first["app_version"],
            "first_event": first["name"],
            "start_ts": grouped.min(),
            "end_ts": grouped.max(),
            "n_events": grouped.size(),
        }
    )
    out.index.name = "session_id"
    return out.reset_index().sort_values("session_id", kind="stable").reset_index(drop=True)
