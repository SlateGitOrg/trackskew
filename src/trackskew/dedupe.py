"""Exact-retry removal and double-fire detection."""

from __future__ import annotations

import json
from dataclasses import dataclass

import pandas as pd

DOUBLE_FIRE_WINDOW_S = 1.0


@dataclass(frozen=True)
class DedupeResult:
    events: pd.DataFrame  # retries removed, with a boolean ``double_fire`` column
    retries_dropped: int

    @property
    def clean(self) -> pd.DataFrame:
        """Events with double-fires removed as well."""
        return self.events[~self.events["double_fire"]].reset_index(drop=True)

    @property
    def double_fire_ids(self) -> set[str]:
        return set(self.events.loc[self.events["double_fire"], "event_id"])


def drop_retries(events: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Keep the first delivery (earliest server time) of every event_id."""
    ordered = events.sort_values(["server_ts", "event_id"], kind="stable")
    kept = ordered.drop_duplicates("event_id", keep="first")
    return kept.reset_index(drop=True), len(events) - len(kept)


def flag_double_fires(events: pd.DataFrame, window: float = DOUBLE_FIRE_WINDOW_S) -> pd.Series:
    """Flag events that repeat (device, name, properties) within ``window`` seconds of the
    previous such event. The first occurrence is never flagged. Uses the device's own clock for
    client events, so a skewed clock does not matter."""
    local_ts = events["client_ts"].where(events["source"] == "client", events["server_ts"])
    keyed = pd.DataFrame(
        {
            "device_id": events["device_id"],
            "name": events["name"],
            "props_key": [json.dumps(p, sort_keys=True) for p in events["props"]],
            "local_ts": local_ts,
            "event_id": events["event_id"],
        }
    )
    keyed = keyed.sort_values(
        ["device_id", "name", "props_key", "local_ts", "event_id"], kind="stable"
    )
    gap = keyed.groupby(["device_id", "name", "props_key"], sort=False)["local_ts"].diff()
    flagged = (gap <= window).reindex(events.index, fill_value=False)
    return flagged.astype(bool)


def dedupe(events: pd.DataFrame, window: float = DOUBLE_FIRE_WINDOW_S) -> DedupeResult:
    kept, dropped = drop_retries(events)
    kept = kept.copy()
    kept["double_fire"] = flag_double_fires(kept, window)
    return DedupeResult(events=kept, retries_dropped=dropped)
