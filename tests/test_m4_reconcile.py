# SPDX-License-Identifier: MIT
"""M4 verification: append-only ledger corrections, idempotent awards, drift==0, immutability."""

from __future__ import annotations

import json
from typing import Any

from app.api import create_app
from app.clock import VirtualClock
from app.config import DEFAULT_SEED
from app.db import DatabaseClient
from app.queue_worker import drain_queue
from app.reconcile_service import reconcile_recovery
from helpers import asgi_request, independent_audit_metrics, independent_raw_submissions_digest
from seed_outage import seed_database


def test_m4_append_only_reconcile_awards_immutability_and_idempotency(
    seeded_db: Any, vclock: VirtualClock
) -> None:
    """Reconcile posts 24 append-only corrections and 95 awards with drift==0 and raw intact."""
    db, summary = seeded_db
    raw_cnt_before, raw_sha_before = independent_raw_submissions_digest(db)
    assert raw_cnt_before == 2400
    assert raw_sha_before == summary["raw_submissions_sha256"]

    # Snapshot all initial grade_ledger rows to prove strictly append-only behavior.
    with db.cursor(commit=False) as cur:
        cur.execute(
            "SELECT ledger_id, submission_id, entry_type, score_delta "
            "FROM grade_ledger ORDER BY ledger_id"
        )
        initial_ledger_snapshot = [
            (int(r[0]), str(r[1]), str(r[2]), round(float(r[3]), 2)) for r in cur.fetchall()
        ]
    assert len(initial_ledger_snapshot) == 1424  # 1,400 completed + 24 duplicates

    app = create_app(clock=vclock)

    # 1. Drain queue completely first.
    sc_drain, _, drain_body = asgi_request(
        app,
        "POST",
        "/api/v1/queue/drain",
        json_body={"worker_id": "worker-recovery", "batch_size": 250},
    )
    assert sc_drain == 200
    drain_data = json.loads(drain_body.decode("utf-8"))
    assert drain_data["remaining_lag"] == 0
    assert drain_data["dlq_rows"] == 18

    # 2. First reconciliation pass: posts 24 append-only corrections + 95 awards -> drift == 0.
    sc_rec1, _, rec1_body = asgi_request(app, "POST", "/api/v1/recovery/reconcile")
    assert sc_rec1 == 200
    rec1 = json.loads(rec1_body.decode("utf-8"))
    assert rec1["corrections_posted"] == 24
    assert rec1["total_corrections"] == 24
    assert rec1["awards_issued"] == 95
    assert rec1["total_awards"] == 140
    assert rec1["grade_drift_count"] == 0
    assert rec1["missing_awards_count"] == 0
    assert rec1["spurious_awards_count"] == 0
    assert rec1["rollup_drift_count"] == 0
    assert rec1["drift"] == 0
    assert rec1["raw_submissions_sha256"] == raw_sha_before

    # 3. Independently verify ground-truth PostgreSQL state.
    metrics = independent_audit_metrics(db)
    assert metrics["completed"] == 2382
    assert metrics["dead_lettered"] == 18
    assert metrics["dlq_count"] == 18
    assert metrics["lag"] == 0
    assert metrics["correction_count"] == 24
    assert metrics["grade_drift"] == 0
    assert metrics["eligible_awards"] == 140
    assert metrics["award_count"] == 140
    assert metrics["missing_awards"] == 0
    assert metrics["spurious_awards"] == 0
    assert metrics["learner_award_drift"] == 0
    ledger_count_after_first = metrics["ledger_total"]
    assert ledger_count_after_first == 2382 + 24 + 24  # valid + dupes + corrections

    # Verify every original ledger row is completely untouched (append-only invariant).
    with db.cursor(commit=False) as cur:
        cur.execute(
            "SELECT ledger_id, submission_id, entry_type, score_delta "
            "FROM grade_ledger WHERE ledger_id <= %s ORDER BY ledger_id",
            (initial_ledger_snapshot[-1][0],),
        )
        preserved = [
            (int(r[0]), str(r[1]), str(r[2]), round(float(r[3]), 2)) for r in cur.fetchall()
        ]
    assert preserved == initial_ledger_snapshot

    # 4. Second reconciliation pass MUST be strictly idempotent (0 new rows).
    sc_rec2, _, rec2_body = asgi_request(app, "POST", "/api/v1/recovery/reconcile")
    assert sc_rec2 == 200
    rec2 = json.loads(rec2_body.decode("utf-8"))
    assert rec2["corrections_posted"] == 0
    assert rec2["awards_issued"] == 0
    assert rec2["total_corrections"] == 24
    assert rec2["total_awards"] == 140
    assert rec2["drift"] == 0
    assert rec2["raw_submissions_sha256"] == raw_sha_before

    metrics2 = independent_audit_metrics(db)
    assert metrics2["ledger_total"] == ledger_count_after_first

    # 5. Audit endpoint and independent raw_submissions SHA-256 confirm zero mutation.
    sc_aud, _, aud_body = asgi_request(app, "GET", "/api/v1/recovery/audit")
    assert sc_aud == 200
    aud = json.loads(aud_body.decode("utf-8"))
    assert aud["queue"]["lag"] == 0
    assert aud["queue"]["dlq_rows"] == 18
    assert aud["reconciliation"]["drift"] == 0

    raw_cnt_after, raw_sha_after = independent_raw_submissions_digest(db)
    assert raw_cnt_after == 2400
    assert raw_sha_after == raw_sha_before


def test_m4_reconcile_small_scale_invariants(
    db_client: DatabaseClient, vclock: VirtualClock
) -> None:
    """Verify append-only corrections, award thresholds, and learner counts on small scale."""
    summary = seed_database(db_client, seed=DEFAULT_SEED, scale="small", include_digest=False)
    raw_sha_before = summary["raw_submissions_sha256"]

    drain_res = drain_queue(
        db_client, vclock, worker_id="worker-small", batch_size=100, sync_rollups=False
    )
    assert drain_res["remaining_lag"] == 0
    assert drain_res["dlq_rows"] == 3

    rec1 = reconcile_recovery(db_client, vclock)
    assert rec1["corrections_posted"] == 4
    assert rec1["total_corrections"] == 4
    assert rec1["awards_issued"] == 8
    assert rec1["total_awards"] == 12
    assert rec1["grade_drift_count"] == 0
    assert rec1["missing_awards_count"] == 0
    assert rec1["spurious_awards_count"] == 0
    assert rec1["rollup_drift_count"] == 0
    assert rec1["drift"] == 0
    assert rec1["raw_submissions_sha256"] == raw_sha_before

    metrics = independent_audit_metrics(db_client)
    assert metrics["correction_count"] == 4
    assert metrics["grade_drift"] == 0
    assert metrics["award_count"] == 12
    assert metrics["spurious_awards"] == 0
    assert metrics["learner_award_drift"] == 0

    rec2 = reconcile_recovery(db_client, vclock)
    assert rec2["corrections_posted"] == 0
    assert rec2["awards_issued"] == 0
    assert rec2["drift"] == 0

    raw_cnt_after, raw_sha_after = independent_raw_submissions_digest(db_client)
    assert raw_cnt_after == 140
    assert raw_sha_after == raw_sha_before
