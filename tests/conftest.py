"""Shared pytest fixtures for WarmRoute tests."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

BACKEND_SRC = Path(__file__).resolve().parent.parent / "backend" / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

os.environ["APP_MODE"] = "DEMO"
os.environ["DB_BACKEND"] = "memory"
os.environ["AUTH_MODE"] = "demo"
os.environ["DEMO_MODE"] = "true"
os.environ["SEED_DEMO_DATA"] = "false"

from common.db import InMemoryStore, set_store_for_testing  # noqa: E402


@pytest.fixture
def clean_store():
    """Provide an isolated empty InMemoryStore with default hubs and shelter."""
    store = InMemoryStore()
    set_store_for_testing(store)
    yield store
    set_store_for_testing(None)


@pytest.fixture
def seeded_store():
    """Provide an isolated InMemoryStore populated with demo fixtures."""
    from common.seed_data import seed_store

    store = InMemoryStore()
    seed_store(store)
    set_store_for_testing(store)
    yield store
    set_store_for_testing(None)
