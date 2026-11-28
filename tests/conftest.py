"""Shared fixtures. The seed-13 dataset is generated once per test session."""

from __future__ import annotations

import pytest

from trackskew.events import frame_from_records
from trackskew.generate import generate
from trackskew.pipeline import analyze
from trackskew.plan import load_default_plan


@pytest.fixture(scope="session")
def plan():
    return load_default_plan()


@pytest.fixture(scope="session")
def generated():
    return generate(seed=13)


@pytest.fixture(scope="session")
def events(generated):
    return frame_from_records(generated.records)


@pytest.fixture(scope="session")
def truth(generated):
    return generated.truth


@pytest.fixture(scope="session")
def analysis(events, plan):
    return analyze(events, plan)
