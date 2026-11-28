"""Seeded synthetic event stream for a shop app, with planted defects and a ground-truth sidecar.

Everything here is synthetic. Nothing reads the wall clock: the study window starts at a fixed
date and all randomness comes from one ``numpy`` generator.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from .events import write_events
from .plan import Version, default_plan_text

START_TS = datetime(2026, 3, 1, tzinfo=UTC).timestamp()
RELEASES = (("5.2.0", 0), ("5.2.1", 6), ("5.3.0", 12), ("5.3.1", 21))
SKIP_PROBABILITY = 0.15
ROLLOUT_DAYS = 5
SESSIONS_PER_DEVICE_DAY = 0.32
NOISE_RATE = 0.003
FAST_SHARE, SLOW_SHARE, OFFLINE_SHARE = 0.03, 0.01, 0.10
FAST_OFFSET_S, SLOW_OFFSET_S = 7200.0, -900.0
DOUBLE_FIRE_SHARE = 0.40
BANNER_OLD_NAME_SHARE = 0.20
RETRY_SHARE = 0.01
PROTECTED_PROPS = ("order_id",)  # identifiers are never dropped by background noise
MIN_EVENTS_FOR_CLOCK_PLANTING = 20
# Sessions start within the first 20 minutes of an hourly slot. A session lasts well under 10
# minutes, so consecutive sessions are always more than the 30-minute inactivity gap apart.
SLOT_JITTER_S = 1200


@dataclass(frozen=True)
class Generated:
    records: list[dict[str, Any]]
    truth: dict[str, Any]


def _noisy(rng: np.random.Generator, props: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in props.items() if k in PROTECTED_PROPS or rng.random() >= NOISE_RATE}


def _session(
    rng: np.random.Generator, dev: dict[str, Any], version: str, t0: float, order_no: list[int]
) -> list[dict[str, Any]]:
    """True-time events of one session. ``t`` is the true instant; clocks are applied later."""
    v = Version.parse(version)
    events: list[dict[str, Any]] = []
    t = t0

    def add(name: str, props: dict[str, Any], source: str = "client", double: bool = False):
        events.append({"name": name, "source": source, "t": t, "props": props, "double": double})

    add("app_open", _noisy(rng, {"launch_type": str(rng.choice(["cold", "warm"], p=[0.3, 0.7]))}))
    if rng.random() < 0.15:
        t += rng.uniform(3, 20)
        old_name = v < Version(5, 3, 0) or (
            v == Version(5, 3, 0) and rng.random() < BANNER_OLD_NAME_SHARE
        )
        add(
            "promo_banner_tap" if old_name else "banner_tap",
            _noisy(
                rng,
                {
                    "banner_id": f"b{int(rng.integers(1, 9))}",
                    "placement": str(rng.choice(["home", "cart"], p=[0.7, 0.3])),
                },
            ),
        )
    cart: list[float] = []
    for _ in range(int(rng.choice(4, p=[0.2, 0.4, 0.3, 0.1]))):
        t += rng.uniform(4, 40)
        price = round(float(rng.uniform(5, 400)), 2)
        product = f"p{int(rng.integers(1, 200)):03d}"
        view = {
            "product_id": product,
            "price": price,
            "category": str(rng.choice(["home", "tools", "toys", "books", "garden", "sport"])),
        }
        if v >= Version(5, 3, 0):
            view["referrer"] = str(rng.choice(["search", "feed", "banner"], p=[0.5, 0.4, 0.1]))
        add("product_view", _noisy(rng, view))
        if rng.random() < 0.4:
            t += rng.uniform(3, 15)
            qty = int(rng.integers(1, 4))
            props = _noisy(rng, {"product_id": product, "price": price, "quantity": qty})
            add("add_to_cart", props)
            if dev["platform"] == "ios" and version == "5.3.1" and rng.random() < DOUBLE_FIRE_SHARE:
                t_first = t
                t = t_first + rng.uniform(0.05, 0.3)
                add("add_to_cart", dict(props), double=True)
                t = t_first
            cart.append(price * qty)
    if cart and rng.random() < 0.6:
        t += rng.uniform(5, 30)
        started = {
            "cart_value": round(sum(cart), 2),
            "currency": dev["currency"],
            "item_count": len(cart),
        }
        if dev["platform"] == "android" and version == "5.3.0":
            del started["currency"]  # planted: this release stopped sending it
        add("checkout_started", _noisy(rng, started))
        if rng.random() < 0.7:
            t += rng.uniform(10, 60)
            order_no[0] += 1
            order_id = f"o{order_no[0]:06d}"
            method = str(rng.choice(["card", "wallet", "bank"], p=[0.6, 0.3, 0.1]))
            add("checkout_completed", _noisy(rng, {"order_id": order_id, "payment_method": method}))
            t += rng.uniform(1.5, 5.0)
            purchase = {
                "order_id": order_id,
                "amount": round(sum(cart), 2),
                "currency": dev["currency"],
            }
            add("purchase", _noisy(rng, purchase), source="server")
    return events


def generate(
    seed: int = 13,
    n_devices: int = 3000,
    days: int = 30,
    session_rate: float = SESSIONS_PER_DEVICE_DAY,
) -> Generated:
    rng = np.random.default_rng(seed)
    platforms = np.where(rng.random(n_devices) < 0.5, "android", "ios")
    mult = np.clip(rng.lognormal(0.0, 0.5, n_devices), 0.6, 3.0)
    currencies = rng.choice(["USD", "EUR", "GBP"], size=n_devices, p=[0.7, 0.2, 0.1])
    counts = rng.poisson(session_rate * mult[:, None], size=(n_devices, days))

    devices: list[dict[str, Any]] = []
    for i in range(n_devices):
        adopt: list[int | None] = [0]
        for _, release_day in RELEASES[1:]:
            skipped = rng.random() < SKIP_PROBABILITY
            adopt.append(None if skipped else release_day + int(rng.integers(0, ROLLOUT_DAYS)))
        devices.append(
            {
                "id": f"d{i:05d}",
                "platform": str(platforms[i]),
                "currency": str(currencies[i]),
                "adopt": adopt,
            }
        )

    order_no = [0]
    sessions: list[list[list[dict[str, Any]]]] = []  # per device: list of sessions
    for i, dev in enumerate(devices):
        dev_sessions = []
        for day in range(days):
            n = int(counts[i, day])
            if n == 0:
                continue
            version = RELEASES[
                max(k for k, a in enumerate(dev["adopt"]) if a is not None and a <= day)
            ][0]
            slots = rng.choice(16, size=min(n, 16), replace=False)
            for slot in sorted(int(s) for s in slots):
                t0 = (
                    START_TS
                    + day * 86400
                    + (6 + slot) * 3600
                    + float(rng.uniform(0, SLOT_JITTER_S))
                )
                events = _session(rng, dev, version, t0, order_no)
                for e in events:
                    e["version"] = version
                dev_sessions.append(events)
        sessions.append(dev_sessions)

    client_counts = np.array(
        [sum(e["source"] == "client" for s in ds for e in s) for ds in sessions]
    )
    eligible = np.flatnonzero(client_counts >= MIN_EVENTS_FOR_CLOCK_PLANTING)
    # Small runs may have too few active devices to plant every share; plant what fits.
    n_fast = min(round(FAST_SHARE * n_devices), len(eligible))
    n_slow = min(round(SLOW_SHARE * n_devices), len(eligible) - n_fast)
    n_off = min(round(OFFLINE_SHARE * n_devices), len(eligible))
    chosen = rng.choice(eligible, size=n_fast + n_slow, replace=False)
    fast, slow = set(chosen[:n_fast].tolist()), set(chosen[n_fast:].tolist())
    offline_pick = set(rng.choice(eligible, size=n_off, replace=False).tolist())

    records: list[dict[str, Any]] = []
    double_ids: list[str] = []
    offset_truth: dict[str, float] = {}
    offline_devices: list[str] = []
    event_no = 0
    for i, dev in enumerate(devices):
        offset = FAST_OFFSET_S if i in fast else SLOW_OFFSET_S if i in slow else 0.0
        if offset:
            offset_truth[dev["id"]] = offset
        delays = [0.0] * len(sessions[i])
        if i in offline_pick:
            target = rng.uniform(0.3, 0.6) * client_counts[i]
            used = 0
            for s_idx in rng.permutation(len(sessions[i])).tolist():
                size = sum(e["source"] == "client" for e in sessions[i][s_idx])
                if used + size <= target:
                    delays[s_idx] = float(rng.uniform(3600, 8 * 3600))
                    used += size
            if any(delays):
                offline_devices.append(dev["id"])
        for s_idx, events in enumerate(sessions[i]):
            for e in events:
                event_no += 1
                event_id = f"e{event_no:07d}"
                if e["source"] == "client":
                    latency = 0.2 + float(rng.exponential(0.6))
                    client_ts = e["t"] + offset
                    server_ts = e["t"] + delays[s_idx] + latency
                else:
                    client_ts, server_ts = None, e["t"]
                if e["double"]:
                    double_ids.append(event_id)
                records.append(
                    {
                        "event_id": event_id,
                        "device_id": dev["id"],
                        "platform": dev["platform"],
                        "app_version": e["version"],
                        "name": e["name"],
                        "source": e["source"],
                        "client_ts": client_ts,
                        "server_ts": server_ts,
                        "props": e["props"],
                    }
                )

    retry_mask = rng.random(len(records)) < RETRY_SHARE
    retries = []
    for rec, is_retry in zip(records, retry_mask, strict=True):
        if is_retry:
            again = dict(rec)
            again["server_ts"] = rec["server_ts"] + float(rng.uniform(1, 30))
            retries.append(again)
    records.extend(retries)
    records.sort(key=lambda r: (r["server_ts"], r["event_id"]))

    truth = {
        "synthetic": True,
        "seed": seed,
        "n_devices": n_devices,
        "days": days,
        "n_records": len(records),
        "n_exact_retries": len(retries),
        "clock_offsets_s": dict(sorted(offset_truth.items())),
        "offline_batch_devices": sorted(offline_devices),
        "double_fire_event_ids": sorted(double_ids),
        "noise_rate": NOISE_RATE,
        "planted": [
            "android 5.3.0: checkout_started stops sending currency",
            "ios 5.3.1: add_to_cart double-fires within 300 ms on 40% of taps",
            "5.3.0: promo_banner_tap renamed banner_tap; 20% of taps keep the old name",
            f"{n_fast} devices with clocks 2 h fast, {n_slow} with clocks 15 min slow",
            "offline devices upload 30-60% of their events 1-8 h late with correct clocks",
        ],
    }
    return Generated(records, truth)


def write_dataset(out_dir: str | Path, seed: int = 13, **kwargs: Any) -> dict[str, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    data = generate(seed, **kwargs)
    paths = {
        "events": out / "events.jsonl",
        "truth": out / "events.truth.json",
        "plan": out / "plan.yaml",
    }
    write_events(paths["events"], data.records)
    paths["truth"].write_text(json.dumps(data.truth, sort_keys=True), encoding="utf-8")
    paths["plan"].write_text(default_plan_text(), encoding="utf-8")
    return paths
