"""Session funnel counts."""

from __future__ import annotations

import pandas as pd


def funnel_counts(sessions: pd.DataFrame, steps: tuple[str, ...] | list[str]) -> pd.DataFrame:
    """Sessions that reach each step, with the steps occurring in order within the session.

    A session reaches step i when its events contain steps 0..i as an ordered subsequence, so a
    purchase recorded before its checkout does not count.
    """
    steps = list(steps)
    reached = [0] * len(steps)
    ordered = sessions.sort_values(["session_id", "position"], kind="stable")
    for _, names in ordered.groupby("session_id", sort=False)["name"]:
        stage = 0
        for name in names:
            if stage < len(steps) and name == steps[stage]:
                stage += 1
        for i in range(stage):
            reached[i] += 1
    out = pd.DataFrame({"step": steps, "sessions": reached})
    top = out["sessions"].iloc[0] if len(out) else 0
    out["of_first"] = out["sessions"] / top if top else 0.0
    return out
