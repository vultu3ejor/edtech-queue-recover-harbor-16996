# SPDX-License-Identifier: MIT
"""Degraded baseline lease manager (missing TTL reclamation, SKIP LOCKED, and fencing)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from app.clock import VirtualClock
from app.config import DEFAULT_LEASE_TTL_SECONDS
from app.db import DatabaseClient, compute_raw_submissions_sha256


class StaleFenceError(RuntimeError):
    """Raised when a stale worker attempt tries to mutate a job after lease reassignment."""


def reclaim_expired_leases(db: DatabaseClient, clock: VirtualClock) -> int:
    """Degraded baseline: does not reclaim expired CLAIMED zombie leases."""
    _ = (db, clock)
    return 0


def claim_batch(
    db: DatabaseClient,
    worker_id: str,
    batch_size: int,
    clock: VirtualClock,
    lease_ttl_seconds: int = DEFAULT_LEASE_TTL_SECONDS,
) -> list[dict[str, Any]]:
    """Degraded baseline: claims PENDING jobs without FOR UPDATE SKIP LOCKED."""
    now = clock.now()
    expires = now + timedelta(seconds=lease_ttl_seconds)
    with db.cursor(commit=False) as cur:
        cur.execute(
            "SELECT j.job_id, j.submission_id, j.course_id, j.learner_id, "
            "j.attempt_no, j.max_attempts, r.payload_text, r.payload_sha256 "
            "FROM grading_jobs j "
            "JOIN raw_submissions r ON r.submission_id = j.submission_id "
            "WHERE j.status = 'PENDING' "
            "ORDER BY j.job_id LIMIT %s",
            (batch_size,),
        )
        rows = cur.fetchall()

    claimed: list[dict[str, Any]] = []
    if not rows:
        return claimed

    with db.cursor(commit=True) as cur:
        for r in rows:
            next_attempt = int(r[4]) + 1
            cur.execute(
                "UPDATE grading_jobs "
                "SET status = 'CLAIMED', attempt_no = %s, leased_by = %s, "
                "leased_at = %s, lease_expires_at = %s, updated_at = %s "
                "WHERE job_id = %s",
                (next_attempt, worker_id, now, expires, now, str(r[0])),
            )
            claimed.append(
                {
                    "job_id": str(r[0]),
                    "submission_id": str(r[1]),
                    "course_id": str(r[2]),
                    "learner_id": str(r[3]),
                    "attempt_no": next_attempt,
                    "max_attempts": int(r[5]),
                    "payload_text": str(r[6]),
                    "payload_sha256": str(r[7]),
                }
            )
    return claimed


def complete_job_fenced(
    db: DatabaseClient,
    job: dict[str, Any],
    worker_id: str,
    score: float,
    passed: bool,
    clock: VirtualClock,
    raise_on_stale: bool = False,
) -> bool:
    """Degraded baseline: overwrites completion without attempt_no or leased_by fencing."""
    _ = (worker_id, raise_on_stale)
    now = clock.now()
    with db.cursor(commit=True) as cur:
        cur.execute(
            "UPDATE grading_jobs "
            "SET status = 'COMPLETED', final_score = %s, passed = %s, "
            "leased_by = NULL, lease_expires_at = NULL, completed_at = %s, updated_at = %s "
            "WHERE job_id = %s",
            (score, passed, now, now, job["job_id"]),
        )
        idem = f"grade:{job['submission_id']}:attempt:{job['attempt_no']}:unfenced"
        cur.execute(
            "INSERT INTO grade_ledger (submission_id, course_id, learner_id, attempt_no, "
            "entry_type, score_delta, passed, reason, idempotency_key, recorded_at) "
            "VALUES (%s, %s, %s, %s, 'GRADE', %s, %s, 'graded_submission', %s, %s) "
            "ON CONFLICT (idempotency_key) DO NOTHING",
            (
                job["submission_id"],
                job["course_id"],
                job["learner_id"],
                int(job["attempt_no"]),
                score,
                passed,
                idem,
                now,
            ),
        )
    return True


def get_queue_status(db: DatabaseClient, clock: VirtualClock) -> dict[str, Any]:
    """Return queue counts, expired zombie count, DLQ rows, lag, and raw_submissions SHA-256."""
    now = clock.now()
    counts = {
        "PENDING": 0,
        "CLAIMED": 0,
        "RETRYING": 0,
        "COMPLETED": 0,
        "DEAD_LETTERED": 0,
    }
    with db.cursor(commit=False) as cur:
        cur.execute("SELECT status, COUNT(*) FROM grading_jobs GROUP BY status")
        for st, cnt in cur.fetchall():
            counts[str(st)] = int(cnt)
        cur.execute(
            "SELECT COUNT(*) FROM grading_jobs "
            "WHERE status = 'CLAIMED' AND lease_expires_at IS NOT NULL AND lease_expires_at <= %s",
            (now,),
        )
        expired_zombies = int(cur.fetchone()[0])
        cur.execute("SELECT COUNT(*) FROM grading_dlq")
        dlq_rows = int(cur.fetchone()[0])

    lag = counts["PENDING"] + counts["CLAIMED"] + counts["RETRYING"]
    return {
        "pending": counts["PENDING"],
        "claimed": counts["CLAIMED"],
        "retrying": counts["RETRYING"],
        "completed": counts["COMPLETED"],
        "dead_lettered": counts["DEAD_LETTERED"],
        "expired_zombies": expired_zombies,
        "dlq_rows": dlq_rows,
        "lag": lag,
        "raw_submissions_sha256": compute_raw_submissions_sha256(db),
    }
