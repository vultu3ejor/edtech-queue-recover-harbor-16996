# SPDX-License-Identifier: MIT
"""M2 verification: VirtualClock zombie lease reclamation, SKIP LOCKED, and monotonic fencing."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest

from app.api import create_app
from app.clock import VirtualClock
from app.db import DatabaseClient
from app.lease_manager import (
    StaleFenceError,
    claim_batch,
    complete_job_fenced,
    reclaim_expired_leases,
)
from app.queue_worker import drain_queue, schedule_retry
from helpers import asgi_request, independent_audit_metrics, independent_raw_submissions_digest


def test_m2_zombie_reclamation_and_full_queue_drain(seeded_db: Any, vclock: VirtualClock) -> None:
    """Reclaim all 64 zombie leases via VirtualClock, respect RETRYING backoff, drain to lag==0."""
    db, summary = seeded_db
    raw_sha_before = summary["raw_submissions_sha256"]

    # Pick 1 pending job and place it in RETRYING with next_attempt_at = t0 + 10s.
    batch_one = claim_batch(db, "worker-backoff", 1, vclock, lease_ttl_seconds=30)
    assert len(batch_one) == 1
    retry_job = batch_one[0]
    retry_info = schedule_retry(
        db, retry_job, "temp_timeout", vclock, base_backoff=10.0, cap_backoff=60.0
    )
    assert retry_info["status"] == "RETRYING"

    # Reclaiming at t0 must reclaim exactly the 64 seeded zombies (not active leases).
    reclaimed = reclaim_expired_leases(db, vclock)
    assert reclaimed == 64

    # Verify reclaimed zombie jobs preserved attempt_no == 1 (never reset to 0).
    with db.cursor(commit=False) as cur:
        cur.execute("SELECT COUNT(*) FROM grading_jobs WHERE status = 'PENDING' AND attempt_no = 1")
        assert int(cur.fetchone()[0]) == 64

    # Claiming at t0 + 5s must NOT claim the RETRYING job scheduled for t0 + 10s.
    vclock.advance(5)
    app = create_app(clock=vclock)
    sc, _, body = asgi_request(
        app,
        "POST",
        "/api/v1/queue/drain",
        json_body={"worker_id": "api-1", "batch_size": 250},
    )
    assert sc == 200
    payload = json.loads(body.decode("utf-8"))
    assert payload["remaining_lag"] == 1
    with db.cursor(commit=False) as cur:
        cur.execute("SELECT status FROM grading_jobs WHERE job_id = %s", (retry_job["job_id"],))
        assert cur.fetchone()[0] == "RETRYING"

    # Advance VirtualClock past t0 + 10s and drain the final job to lag == 0.
    vclock.advance(6)
    sc2, _, body2 = asgi_request(
        app,
        "POST",
        "/api/v1/queue/drain",
        json_body={"worker_id": "api-2", "batch_size": 250},
    )
    assert sc2 == 200
    payload2 = json.loads(body2.decode("utf-8"))
    assert payload2["remaining_lag"] == 0
    assert payload2["dlq_rows"] == 18

    metrics = independent_audit_metrics(db)
    assert metrics["completed"] == 2382
    assert metrics["dead_lettered"] == 18
    assert metrics["dlq_count"] == 18
    assert metrics["lag"] == 0

    raw_cnt, raw_sha_after = independent_raw_submissions_digest(db)
    assert raw_cnt == 2400
    assert raw_sha_after == raw_sha_before


def test_m2_concurrent_16_workers_skip_locked_and_monotonic_fencing(
    seeded_db: Any, vclock: VirtualClock
) -> None:
    """Enforce attempt_no/leased_by fencing and zero double-claims across 16 concurrent workers."""
    db, _ = seeded_db

    # 1. Explicit monotonic attempt_no and worker ownership fencing check.
    # Reclaim the 64 seeded zombies first so the lowest PENDING job_id is deterministic.
    assert reclaim_expired_leases(db, vclock) == 64

    first_claim = claim_batch(db, "worker-stale", 1, vclock, lease_ttl_seconds=15)
    assert len(first_claim) == 1
    stale_job = first_claim[0]
    assert stale_job["attempt_no"] == 2

    # Advance VirtualClock beyond lease TTL, reclaim, and re-claim as worker-fresh.
    vclock.advance(20)
    assert reclaim_expired_leases(db, vclock) == 1

    fresh_claim = claim_batch(db, "worker-fresh", 1, vclock, lease_ttl_seconds=30)
    assert len(fresh_claim) == 1
    fresh_job = fresh_claim[0]
    assert fresh_job["job_id"] == stale_job["job_id"]
    assert fresh_job["attempt_no"] == 3

    # Stale attempt_no=2 (even from active worker_id) must be rejected by attempt_no fence.
    same_worker_stale = {**fresh_job, "attempt_no": stale_job["attempt_no"]}
    assert complete_job_fenced(db, same_worker_stale, "worker-fresh", 15.0, False, vclock) is False
    with pytest.raises(StaleFenceError):
        complete_job_fenced(
            db, same_worker_stale, "worker-fresh", 15.0, False, vclock, raise_on_stale=True
        )

    # Stale attempt_no=2 from old worker must also be rejected.
    assert complete_job_fenced(db, stale_job, "worker-stale", 11.11, False, vclock) is False
    with pytest.raises(StaleFenceError):
        complete_job_fenced(
            db, stale_job, "worker-stale", 11.11, False, vclock, raise_on_stale=True
        )

    # Matching attempt_no=3 with wrong leased_by owner must ALSO be rejected.
    assert complete_job_fenced(db, fresh_job, "worker-impostor", 22.22, False, vclock) is False

    # Active owner with attempt_no=3 commits cleanly.
    assert complete_job_fenced(db, fresh_job, "worker-fresh", 88.5, True, vclock) is True

    # Late stale retry after completion MUST NOT overwrite final_score or insert ledger rows.
    assert complete_job_fenced(db, stale_job, "worker-stale", 12.0, False, vclock) is False
    with db.cursor(commit=False) as cur:
        cur.execute(
            "SELECT status, attempt_no, final_score FROM grading_jobs WHERE job_id = %s",
            (fresh_job["job_id"],),
        )
        st, att, sc_val = cur.fetchone()
        assert st == "COMPLETED"
        assert int(att) == 3
        assert float(sc_val) == 88.5
        cur.execute(
            "SELECT COUNT(*) FROM grade_ledger WHERE submission_id = %s",
            (fresh_job["submission_id"],),
        )
        assert int(cur.fetchone()[0]) == 1

    # 2. Drain remaining queue concurrently with 16 workers (zero double-claims / zero errors).
    def _worker_drain(idx: int) -> dict[str, Any]:
        w_db = DatabaseClient()
        w_clk = VirtualClock(vclock.now_iso())
        try:
            return drain_queue(
                w_db, w_clk, worker_id=f"conc-worker-{idx:02d}", batch_size=12, sync_rollups=False
            )
        finally:
            w_db.close()

    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(_worker_drain, range(16)))

    total_completed = sum(r["completed"] for r in results) + 1  # +1 for fresh_job above
    total_dlq = sum(r["dead_lettered"] for r in results)
    assert total_completed == 982  # 64 zombies + 918 pending valid jobs
    assert total_dlq == 18

    metrics = independent_audit_metrics(db)
    assert metrics["completed"] == 2382
    assert metrics["dead_lettered"] == 18
    assert metrics["dlq_count"] == 18
    assert metrics["lag"] == 0
