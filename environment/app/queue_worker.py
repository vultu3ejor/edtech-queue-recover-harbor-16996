# SPDX-License-Identifier: MIT
"""Degraded baseline queue worker (crashes on poison payloads, lacks DLQ and backoff)."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from app.clock import VirtualClock
from app.config import (
    DEFAULT_BACKOFF_BASE_SECONDS,
    DEFAULT_BACKOFF_CAP_SECONDS,
    DEFAULT_LEASE_TTL_SECONDS,
)
from app.db import DatabaseClient
from app.gradebook_sync import sync_gradebook_batch, sync_gradebook_entry
from app.lease_manager import (
    claim_batch,
    complete_job_fenced,
    get_queue_status,
    reclaim_expired_leases,
)


class PoisonPayloadError(ValueError):
    """Structured error raised when a submission payload is non-recoverable."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


class TransientGradingError(RuntimeError):
    """Retryable transient error raised during job grading."""


def compute_backoff_seconds(
    attempt_no: int,
    base: float = DEFAULT_BACKOFF_BASE_SECONDS,
    cap: float = DEFAULT_BACKOFF_CAP_SECONDS,
) -> float:
    """Degraded baseline: zero backoff causes tight crash loops."""
    _ = (attempt_no, base, cap)
    return 0.0


def validate_and_score_rubric(payload_text: str) -> float:
    """Degraded baseline: unguarded JSON/UTF-8/rubric parsing crashes on poison pills."""
    data = json.loads(payload_text)
    note = str(data.get("note", ""))
    note.encode("utf-8")
    items = data["items"]
    total = sum(
        float(it["weight"]) * (float(it["earned"]) / float(it["max"])) * 100.0 for it in items
    )
    return round(total, 2)


def route_to_dlq(
    db: DatabaseClient,
    job: dict[str, Any],
    error_code: str,
    error_detail: str,
    backoff_seconds: float,
    clock: VirtualClock,
) -> bool:
    """Degraded baseline: dead-letter routing is unimplemented."""
    _ = (db, job, error_code, error_detail, backoff_seconds, clock)
    raise NotImplementedError("grading_dlq routing not implemented")


def schedule_retry(
    db: DatabaseClient,
    job: dict[str, Any],
    error_detail: str,
    clock: VirtualClock,
    base_backoff: float = DEFAULT_BACKOFF_BASE_SECONDS,
    cap_backoff: float = DEFAULT_BACKOFF_CAP_SECONDS,
) -> dict[str, Any]:
    """Degraded baseline: immediately re-queues without exponential backoff or cap."""
    _ = (base_backoff, cap_backoff)
    now = clock.now()
    with db.cursor(commit=True) as cur:
        cur.execute(
            "UPDATE grading_jobs "
            "SET status = 'PENDING', leased_by = NULL, lease_expires_at = NULL, "
            "next_attempt_at = NULL, last_error = %s, updated_at = %s "
            "WHERE job_id = %s",
            (error_detail[:240], now, job["job_id"]),
        )
    return {"status": "PENDING", "backoff_seconds": 0.0}


def _load_passing_scores(db: DatabaseClient) -> dict[str, float]:
    with db.cursor(commit=False) as cur:
        cur.execute("SELECT course_id, passing_score FROM courses")
        return {str(cid): float(ps) for cid, ps in cur.fetchall()}


def process_job(
    db: DatabaseClient,
    job: dict[str, Any],
    worker_id: str,
    clock: VirtualClock,
    passing_scores: dict[str, float] | None = None,
    transient_error_fn: Callable[[dict[str, Any]], None] | None = None,
    sync_rollup: bool = False,
) -> dict[str, Any]:
    """Degraded baseline: does not isolate poison pills or backoff transient errors."""
    score = validate_and_score_rubric(job["payload_text"])
    if transient_error_fn is not None:
        transient_error_fn(job)

    scores_map = passing_scores if passing_scores is not None else _load_passing_scores(db)
    passing_score = scores_map.get(job["course_id"], 70.0)
    passed = score >= passing_score
    committed = complete_job_fenced(db, job, worker_id, score, passed, clock)
    if not committed:
        return {"status": "STALE_REJECTED"}
    if sync_rollup:
        sync_gradebook_entry(db, job["course_id"], job["learner_id"], clock)
    return {"status": "COMPLETED", "score": score, "passed": passed}


def drain_queue(
    db: DatabaseClient,
    clock: VirtualClock,
    worker_id: str = "worker-main",
    batch_size: int = 50,
    max_rounds: int = 500,
    lease_ttl_seconds: int = DEFAULT_LEASE_TTL_SECONDS,
    sync_rollups: bool = True,
) -> dict[str, Any]:
    """Drain claimable grading jobs until lag is cleared or max_rounds reached."""
    reclaimed = reclaim_expired_leases(db, clock)
    passing_scores = _load_passing_scores(db)
    processed = completed = dead_lettered = retrying = stale_rejected = 0

    for _ in range(max_rounds):
        batch = claim_batch(
            db,
            worker_id=worker_id,
            batch_size=batch_size,
            clock=clock,
            lease_ttl_seconds=lease_ttl_seconds,
        )
        if not batch:
            break
        touched_pairs: list[tuple[str, str]] = []
        for job in batch:
            res = process_job(
                db,
                job,
                worker_id=worker_id,
                clock=clock,
                passing_scores=passing_scores,
                sync_rollup=False,
            )
            processed += 1
            st = res["status"]
            if st == "COMPLETED":
                completed += 1
                touched_pairs.append((job["course_id"], job["learner_id"]))
            elif st == "DEAD_LETTERED":
                dead_lettered += 1
            elif st == "RETRYING":
                retrying += 1
            elif st == "STALE_REJECTED":
                stale_rejected += 1
        if sync_rollups and touched_pairs:
            sync_gradebook_batch(db, touched_pairs, clock)

    status = get_queue_status(db, clock)
    return {
        "reclaimed": reclaimed,
        "processed": processed,
        "completed": completed,
        "dead_lettered": dead_lettered,
        "retrying": retrying,
        "stale_rejected": stale_rejected,
        "remaining_lag": status["lag"],
        "dlq_rows": status["dlq_rows"],
    }
