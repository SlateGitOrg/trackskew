"""Versioned tracking plan: semantic versions, event and property specs, sequence rules."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

_VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)(?:\.(\d+))?$")
PROPERTY_TYPES = ("string", "integer", "number", "boolean")
RULE_TYPES = ("precedence", "uniqueness", "first_event")


@dataclass(frozen=True, order=True)
class Version:
    """Numeric ``major.minor.patch`` app version; compares component-wise, not as text."""

    major: int
    minor: int
    patch: int = 0

    @classmethod
    def parse(cls, text: str | Version) -> Version:
        if isinstance(text, Version):
            return text
        match = _VERSION_RE.match(str(text).strip())
        if not match:
            raise ValueError(f"invalid app version: {text!r}")
        major, minor, patch = match.groups()
        return cls(int(major), int(minor), int(patch or 0))

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}"


def _window_contains(since: Version | None, until: Version | None, version: Version) -> bool:
    return (since is None or version >= since) and (until is None or version <= until)


@dataclass(frozen=True)
class PropertySpec:
    name: str
    type: str = "string"
    required: bool = False
    enum: tuple[Any, ...] | None = None
    min: float | None = None
    max: float | None = None
    since: Version | None = None
    until: Version | None = None

    def active(self, version: Version) -> bool:
        return _window_contains(self.since, self.until, version)


@dataclass(frozen=True)
class EventSpec:
    name: str
    source: str = "client"
    since: Version | None = None
    until: Version | None = None
    properties: dict[str, PropertySpec] = field(default_factory=dict)

    def active(self, version: Version) -> bool:
        return _window_contains(self.since, self.until, version)


@dataclass(frozen=True)
class Rule:
    id: str
    type: str
    event: str
    requires: str | None = None
    key: str | None = None
    within_seconds: float = 1800.0


@dataclass(frozen=True)
class Plan:
    version: int
    events: dict[str, EventSpec]
    rules: tuple[Rule, ...] = ()
    funnel: tuple[str, ...] = ()

    def rule(self, rule_id: str) -> Rule:
        for rule in self.rules:
            if rule.id == rule_id:
                return rule
        raise KeyError(rule_id)


def _opt_version(value: Any) -> Version | None:
    if value is None:
        return None
    if not isinstance(value, str):
        # An unquoted 5.10 is loaded by YAML as the float 5.1, which would silently
        # become version 5.1.0. Versions must be quoted strings.
        raise ValueError(
            f"version {value!r} must be a quoted string (YAML reads an unquoted 5.10 as 5.1)"
        )
    return Version.parse(value)


def _parse_property(name: str, raw: dict[str, Any] | None) -> PropertySpec:
    raw = raw or {}
    ptype = raw.get("type", "string")
    if ptype not in PROPERTY_TYPES:
        raise ValueError(f"property {name!r}: unknown type {ptype!r}")
    enum = raw.get("enum")
    return PropertySpec(
        name=name,
        type=ptype,
        required=bool(raw.get("required", False)),
        enum=tuple(enum) if enum is not None else None,
        min=raw.get("min"),
        max=raw.get("max"),
        since=_opt_version(raw.get("since")),
        until=_opt_version(raw.get("until")),
    )


def _parse_event(name: str, raw: dict[str, Any] | None) -> EventSpec:
    raw = raw or {}
    source = raw.get("source", "client")
    if source not in ("client", "server"):
        raise ValueError(f"event {name!r}: source must be client or server, got {source!r}")
    props = {p: _parse_property(p, spec) for p, spec in (raw.get("properties") or {}).items()}
    return EventSpec(
        name=name,
        source=source,
        since=_opt_version(raw.get("since")),
        until=_opt_version(raw.get("until")),
        properties=props,
    )


def parse_plan(document: dict[str, Any]) -> Plan:
    """Build a Plan from an already-loaded YAML mapping and check its internal references."""
    events = {n: _parse_event(n, e) for n, e in (document.get("events") or {}).items()}
    if not events:
        raise ValueError("tracking plan declares no events")
    rules = []
    for raw in document.get("rules") or []:
        rule = Rule(
            id=raw["id"],
            type=raw["type"],
            event=raw["event"],
            requires=raw.get("requires"),
            key=raw.get("key"),
            within_seconds=float(raw.get("within_seconds", 1800)),
        )
        if rule.type not in RULE_TYPES:
            raise ValueError(f"rule {rule.id!r}: unknown type {rule.type!r}")
        for ref in (rule.event, rule.requires):
            if ref is not None and ref not in events:
                raise ValueError(f"rule {rule.id!r} references unknown event {ref!r}")
        if rule.type == "precedence":
            if rule.requires is None or rule.key is None:
                raise ValueError(f"rule {rule.id!r}: precedence needs requires and key")
            if events[rule.event].source != "server" or events[rule.requires].source != "client":
                raise ValueError(f"rule {rule.id!r}: expects a server event gated by a client one")
        if rule.type == "uniqueness" and rule.key is None:
            raise ValueError(f"rule {rule.id!r}: uniqueness needs a key")
        rules.append(rule)
    funnel = tuple(document.get("funnel") or ())
    for step in funnel:
        if step not in events:
            raise ValueError(f"funnel step {step!r} is not an event in the plan")
    return Plan(
        version=int(document.get("version", 1)), events=events, rules=tuple(rules), funnel=funnel
    )


def load_plan(path: str | Path) -> Plan:
    with open(path, encoding="utf-8") as handle:
        return parse_plan(yaml.safe_load(handle))


def default_plan_text() -> str:
    return (Path(__file__).parent / "data" / "plan.yaml").read_text(encoding="utf-8")


def load_default_plan() -> Plan:
    return parse_plan(yaml.safe_load(default_plan_text()))
