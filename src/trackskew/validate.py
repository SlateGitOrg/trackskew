"""Per-event schema validation against the versioned tracking plan."""

from __future__ import annotations

from typing import Any

import pandas as pd

from .plan import Plan, PropertySpec, Version

UNKNOWN_EVENT = "unknown_event"
MISSING_REQUIRED = "missing_required"
TYPE_MISMATCH = "type_mismatch"
ENUM_VIOLATION = "enum_violation"
OUT_OF_VERSION = "out_of_version"
OUT_OF_RANGE = "out_of_range"
CODES = (
    UNKNOWN_EVENT,
    MISSING_REQUIRED,
    TYPE_MISMATCH,
    ENUM_VIOLATION,
    OUT_OF_VERSION,
    OUT_OF_RANGE,
)

VIOLATION_COLUMNS = ["event_id", "code", "prop"]


def _type_ok(spec: PropertySpec, value: Any) -> bool:
    if isinstance(value, bool):
        return spec.type == "boolean"
    if spec.type == "string":
        return isinstance(value, str)
    if spec.type == "integer":
        return isinstance(value, int) or (isinstance(value, float) and value.is_integer())
    if spec.type == "number":
        return isinstance(value, int | float)
    return False


def check_properties(
    spec_props: dict[str, PropertySpec], props: dict[str, Any], version: Version
) -> list[tuple[str, str]]:
    """Return ``(code, property)`` pairs for one event's properties."""
    found: list[tuple[str, str]] = []
    for name, spec in spec_props.items():
        value = props.get(name)
        present = value is not None
        if not spec.active(version):
            if present:
                found.append((OUT_OF_VERSION, name))
            continue
        if not present:
            if spec.required:
                found.append((MISSING_REQUIRED, name))
            continue
        if not _type_ok(spec, value):
            found.append((TYPE_MISMATCH, name))
        elif spec.enum is not None and value not in spec.enum:
            found.append((ENUM_VIOLATION, name))
        elif spec.type in ("integer", "number") and (
            (spec.min is not None and value < spec.min)
            or (spec.max is not None and value > spec.max)
        ):
            found.append((OUT_OF_RANGE, name))
    return found


def validate_event(plan: Plan, name: str, app_version: str, props: dict[str, Any]):
    """Violations for one event as ``(code, property)`` pairs; property is '' at event level."""
    spec = plan.events.get(name)
    if spec is None:
        return [(UNKNOWN_EVENT, "")]
    version = Version.parse(app_version)
    if not spec.active(version):
        return [(OUT_OF_VERSION, "")]
    return check_properties(spec.properties, props, version)


def validate_events(events: pd.DataFrame, plan: Plan) -> pd.DataFrame:
    """One row per violation: ``event_id``, ``code``, ``prop``. Sorted for stable output."""
    rows: list[tuple[str, str, str]] = []
    for event_id, name, version, props in zip(
        events["event_id"], events["name"], events["app_version"], events["props"], strict=True
    ):
        for code, prop in validate_event(plan, name, version, props):
            rows.append((event_id, code, prop))
    out = pd.DataFrame(rows, columns=VIOLATION_COLUMNS)
    return out.sort_values(VIOLATION_COLUMNS, kind="stable").reset_index(drop=True)
