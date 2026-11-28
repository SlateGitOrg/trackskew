"""Plain-text tables for the CLI and the demo."""

from __future__ import annotations

import pandas as pd


def format_table(rows: list[list[str]], header: list[str], align: str | None = None) -> str:
    """Fixed-width table. ``align`` has one 'l' or 'r' per column (default: first left)."""
    align = align or "l" + "r" * (len(header) - 1)
    widths = [len(h) for h in header]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))

    def line(cells: list[str]) -> str:
        parts = [
            c.ljust(widths[i]) if align[i] == "l" else c.rjust(widths[i])
            for i, c in enumerate(cells)
        ]
        return "  ".join(parts).rstrip()

    out = [line(header), line(["-" * w for w in widths])]
    out.extend(line(r) for r in rows)
    return "\n".join(out)


def pct(x: float, digits: int = 1) -> str:
    return f"{100 * x:.{digits}f}%"


def format_q(q: float) -> str:
    """Scientific notation; a q-value that underflowed to zero prints as a bound."""
    return "<1e-300" if q < 1e-300 else f"{q:.2e}"


def skew_summary(offsets: pd.DataFrame) -> str:
    est = offsets[offsets["offset_s"].notna()]
    corrected = est[est["corrected"]]
    lines = [
        f"devices: {len(offsets)}  with an estimate: {len(est)}  corrected: {len(corrected)}",
    ]
    if len(est):
        q = est["offset_s"].quantile([0.0, 0.5, 1.0])
        lines.append(
            f"offset over estimated devices: min {q[0.0]:.1f}s  "
            f"median {q[0.5]:.1f}s  max {q[1.0]:.1f}s"
        )
    rows = []
    if len(corrected):
        buckets = corrected["offset_s"].round(-1).astype(int)
        for value, n in sorted(buckets.value_counts().items()):
            members = corrected[buckets == value]["offset_s"]
            rows.append([f"{value:+d}s", str(n), f"{members.min():.1f}", f"{members.max():.1f}"])
        lines.append("")
        lines.append(format_table(rows, ["offset bucket", "devices", "min (s)", "max (s)"], "lrrr"))
    return "\n".join(lines)


def releases_table(table: pd.DataFrame) -> str:
    rows = [
        [
            r.check,
            r.platform,
            r.app_version,
            pct(r.prev_rate),
            pct(r.rate),
            format_q(r.q_value),
        ]
        for r in table.itertuples()
    ]
    header = ["check", "platform", "version", "previous rate", "new rate", "q-value"]
    return format_table(rows, header, "lllrrr")


def funnel_table(raw: pd.DataFrame, corrected: pd.DataFrame | None = None) -> str:
    if corrected is None:
        rows = [[r.step, str(r.sessions), pct(r.of_first)] for r in raw.itertuples()]
        return format_table(rows, ["step", "sessions", "of first"])
    rows = [
        [r.step, str(r.sessions), str(c.sessions), f"{c.sessions - r.sessions:+d}"]
        for r, c in zip(raw.itertuples(), corrected.itertuples(), strict=True)
    ]
    return format_table(rows, ["step", "raw", "corrected", "difference"])
