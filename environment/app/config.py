# SPDX-License-Identifier: MIT
"""Configuration constants for the offline EdTech grading-queue recovery lab."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_DATABASE_URL = "postgresql://edtech_user:edtech_offline_dev@db:5432/edtech_recover_lab"
DEFAULT_CLOCK_ISO = "2026-05-10T08:00:00+00:00"
DEFAULT_SEED = 616996
DEFAULT_LEASE_TTL_SECONDS = 30
DEFAULT_BACKOFF_BASE_SECONDS = 2.0
DEFAULT_BACKOFF_CAP_SECONDS = 60.0
DEFAULT_MAX_ATTEMPTS = 3
ENV_ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = ENV_ROOT / "db" / "schema.sql"
INCIDENT_LOG_PATH = ENV_ROOT / "logs" / "incident.jsonl"


@dataclass(frozen=True)
class ServiceConfig:
    """Immutable runtime settings loaded from environment variables."""

    database_url: str
    clock_iso: str
    lease_ttl_seconds: int = DEFAULT_LEASE_TTL_SECONDS
    backoff_base_seconds: float = DEFAULT_BACKOFF_BASE_SECONDS
    backoff_cap_seconds: float = DEFAULT_BACKOFF_CAP_SECONDS
    max_attempts: int = DEFAULT_MAX_ATTEMPTS


def load_config() -> ServiceConfig:
    """Load runtime configuration without external network calls."""
    return ServiceConfig(
        database_url=os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL),
        clock_iso=os.environ.get("EDTECH_CLOCK_ISO", DEFAULT_CLOCK_ISO),
        lease_ttl_seconds=int(
            os.environ.get("EDTECH_LEASE_TTL_SECONDS", str(DEFAULT_LEASE_TTL_SECONDS))
        ),
        backoff_base_seconds=float(
            os.environ.get("EDTECH_BACKOFF_BASE_SECONDS", str(DEFAULT_BACKOFF_BASE_SECONDS))
        ),
        backoff_cap_seconds=float(
            os.environ.get("EDTECH_BACKOFF_CAP_SECONDS", str(DEFAULT_BACKOFF_CAP_SECONDS))
        ),
        max_attempts=int(os.environ.get("EDTECH_MAX_ATTEMPTS", str(DEFAULT_MAX_ATTEMPTS))),
    )
