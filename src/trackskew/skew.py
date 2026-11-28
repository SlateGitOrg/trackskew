"""Per-device clock offset estimation and correction."""

from __future__ import annotations

import numpy as np
import pandas as pd

PERCENTILE = 95.0
CORRECTION_THRESHOLD_S = 60.0
MIN_EVENTS = 8


def estimate_offsets(
    events: pd.DataFrame,
    percentile: float = PERCENTILE,
    threshold: float = CORRECTION_THRESHOLD_S,
    min_events: int = MIN_EVENTS,
) -> pd.DataFrame:
    """Clock offset per device: the ``percentile`` of ``client_ts - server_ts`` over its client
    events.

    A device with offset o produces differences o - delay, where delay is network latency or the
    wait in an offline queue and is never negative. Delay can only pull the difference down, so
    the upper tail is the least delayed sample. A low percentile or the median would mistake an
    offline batch for a slow clock. Offsets beyond +/- ``threshold`` are marked for correction;
    devices with fewer than ``min_events`` client events get no estimate.
    """
    client = events[events["source"] == "client"]
    diff = (client["client_ts"] - client["server_ts"]).rename("diff")
    grouped = diff.groupby(client["device_id"])
    out = pd.DataFrame(
        {
            "n_events": grouped.size(),
            "offset_s": grouped.apply(lambda s: float(np.percentile(s.to_numpy(), percentile))),
        }
    )
    out.loc[out["n_events"] < min_events, "offset_s"] = np.nan
    out["corrected"] = out["offset_s"].abs() > threshold
    out["applied_s"] = np.where(out["corrected"], out["offset_s"], 0.0)
    out.index.name = "device_id"
    return out.reset_index().sort_values("device_id", kind="stable").reset_index(drop=True)


def apply_offsets(events: pd.DataFrame, offsets: pd.DataFrame | None) -> pd.DataFrame:
    """Add ``ts``: corrected time for client events, server time for server events.
    ``offsets=None`` leaves client clocks as reported (the raw view)."""
    out = events.copy()
    if offsets is None:
        applied = pd.Series(0.0, index=out.index)
    else:
        lookup = offsets.set_index("device_id")["applied_s"]
        applied = out["device_id"].map(lookup).fillna(0.0)
    out["ts"] = np.where(out["source"] == "client", out["client_ts"] - applied, out["server_ts"])
    return out
