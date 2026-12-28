# SPDX-License-Identifier: MIT
"""Deterministic monotonic VirtualClock decoupled from host wall-clock time."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta

from app.config import DEFAULT_CLOCK_ISO


def parse_utc_iso(raw: str) -> datetime:
    """Parse an ISO-8601 timestamp string into a timezone-aware UTC datetime."""
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


class VirtualClock:
    """Monotonic logical UTC clock used for lease TTLs, backoff, and ledger timestamps."""

    def __init__(self, start_iso: str | None = None) -> None:
        raw = start_iso or os.environ.get("EDTECH_CLOCK_ISO", DEFAULT_CLOCK_ISO)
        self._current: datetime = parse_utc_iso(raw)
        self._origin: datetime = self._current

    def now(self) -> datetime:
        """Return current logical UTC timestamp."""
        return self._current

    def now_iso(self) -> str:
        """Return current logical UTC timestamp formatted as ISO-8601."""
        return self._current.isoformat()

    def now_epoch(self) -> float:
        """Return current logical UTC epoch seconds."""
        return self._current.timestamp()

    def advance(self, seconds: float) -> datetime:
        """Advance logical time forward; negative deltas raise ValueError."""
        if seconds < 0:
            raise ValueError(f"VirtualClock cannot move backward by {seconds} seconds")
        self._current = self._current + timedelta(seconds=seconds)
        return self._current

    def set(self, target: datetime | str) -> datetime:
        """Move logical clock forward to target; backward rewinds raise ValueError."""
        dt = parse_utc_iso(target) if isinstance(target, str) else target.astimezone(UTC)
        if dt < self._current:
            raise ValueError(
                f"VirtualClock rewind rejected: target {dt.isoformat()} "
                f"< current {self._current.isoformat()}"
            )
        self._current = dt
        return self._current

    def reset(self, start_iso: str | None = None) -> datetime:
        """Reset logical clock for a fresh isolated test run."""
        self._current = parse_utc_iso(start_iso) if start_iso else self._origin
        return self._current
