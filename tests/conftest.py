# SPDX-License-Identifier: MIT
"""Pytest fixtures for edtech_queue_recover_harbor_16996 verification."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import pytest

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

ENV_DIR = Path(os.environ.get("HARBOR_ENV_DIR", "/workspace/environment")).resolve()
if str(ENV_DIR) not in sys.path:
    sys.path.insert(0, str(ENV_DIR))

from app.clock import VirtualClock  # noqa: E402
from app.config import DEFAULT_CLOCK_ISO, DEFAULT_SEED  # noqa: E402
from app.db import DatabaseClient  # noqa: E402
from seed_outage import seed_database  # noqa: E402


@pytest.fixture(scope="session")
def env_dir() -> Path:
    return ENV_DIR


@pytest.fixture()
def vclock() -> VirtualClock:
    return VirtualClock(DEFAULT_CLOCK_ISO)


@pytest.fixture()
def db_client() -> Any:
    client = DatabaseClient()
    client.init_schema()
    yield client
    client.close()


@pytest.fixture()
def seeded_db() -> Any:
    client = DatabaseClient()
    summary = seed_database(client, seed=DEFAULT_SEED, scale="full", include_digest=False)
    yield client, summary
    client.close()
