# SPDX-License-Identifier: MIT
"""Pydantic API schemas and domain dataclasses for the EdTech recovery service."""

from __future__ import annotations

from pydantic import BaseModel, Field


class QueueStatusResponse(BaseModel):
    pending: int
    claimed: int
    retrying: int
    completed: int
    dead_lettered: int
    expired_zombies: int
    dlq_rows: int
    lag: int
    raw_submissions_sha256: str


class DrainRequest(BaseModel):
    worker_id: str = Field(default="worker-api", min_length=1, max_length=64)
    batch_size: int = Field(default=50, ge=1, le=500)
    max_rounds: int = Field(default=500, ge=1, le=5000)
    lease_ttl_seconds: int = Field(default=30, ge=1, le=3600)


class DrainResponse(BaseModel):
    reclaimed: int
    processed: int
    completed: int
    dead_lettered: int
    retrying: int
    stale_rejected: int
    remaining_lag: int
    dlq_rows: int


class GradebookPair(BaseModel):
    course_id: str = Field(min_length=1, max_length=32)
    learner_id: str = Field(min_length=1, max_length=32)


class GradebookSyncRequest(BaseModel):
    pairs: list[GradebookPair] = Field(min_length=1, max_length=500)
    direction: str = Field(default="auto")
    lock_hold_ms: float = Field(default=0.0, ge=0.0, le=500.0)


class GradebookSyncResponse(BaseModel):
    synced_pairs: int
    courses_locked: int
    learners_locked: int


class ReconcileResponse(BaseModel):
    corrections_posted: int
    awards_issued: int
    total_corrections: int
    total_awards: int
    grade_drift_count: int
    missing_awards_count: int
    spurious_awards_count: int
    rollup_drift_count: int
    drift: int
    raw_submissions_sha256: str
