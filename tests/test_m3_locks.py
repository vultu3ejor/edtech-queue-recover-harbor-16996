# SPDX-License-Identifier: MIT
"""M3 verification: canonical lock ordering and 0-deadlock 16-worker gradebook rollups."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pg8000.dbapi
import pytest

from app import api as api_module
from app.api import create_app
from app.clock import VirtualClock
from app.config import DEFAULT_SEED
from app.db import DatabaseClient
from app.gradebook_sync import sync_gradebook_batch
from helpers import asgi_request
from seed_outage import seed_database


def test_m3_canonical_locks_16_workers_zero_deadlocks(
    seeded_db: Any, vclock: VirtualClock
) -> None:
    """16 concurrent workers syncing overlapping pairs produce 0 40P01 deadlocks and 0 HTTP 503s."""
    _db, _ = seeded_db
    hot_courses = ["CRS-01", "CRS-02", "CRS-03", "CRS-04"]
    hot_learners = ["LRN-0001", "LRN-0002", "LRN-0003", "LRN-0004", "LRN-0005", "LRN-0006"]
    app = create_app(clock=vclock)

    def _run_worker(worker_idx: int) -> list[int]:
        statuses: list[int] = []
        w_db = DatabaseClient()
        w_clk = VirtualClock(vclock.now_iso())
        try:
            for step in range(3):
                c1 = hot_courses[(worker_idx + step) % len(hot_courses)]
                c2 = hot_courses[(worker_idx + step + 1) % len(hot_courses)]
                l1 = hot_learners[(worker_idx + step) % len(hot_learners)]
                l2 = hot_learners[(worker_idx + step + 2) % len(hot_learners)]
                pairs = [(c2, l2), (c1, l1)] if worker_idx % 2 else [(c1, l1), (c2, l2)]
                direction = "learner_first" if worker_idx % 2 else "course_first"
                if step % 2 == 0:
                    sc, _, body = asgi_request(
                        app,
                        "POST",
                        "/api/v1/gradebook/sync",
                        json_body={
                            "pairs": [{"course_id": c, "learner_id": lr} for c, lr in pairs],
                            "direction": direction,
                            "lock_hold_ms": 5.0,
                        },
                    )
                    statuses.append(sc)
                    if sc == 200:
                        data = json.loads(body.decode("utf-8"))
                        assert data["synced_pairs"] == len(set(pairs))
                else:
                    res = sync_gradebook_batch(
                        w_db, pairs, w_clk, direction=direction, lock_hold_ms=5.0
                    )
                    assert res["synced_pairs"] == len(set(pairs))
                    statuses.append(200)
        finally:
            w_db.close()
        return statuses

    with ThreadPoolExecutor(max_workers=16) as pool:
        all_statuses = [st for worker_res in pool.map(_run_worker, range(16)) for st in worker_res]

    assert len(all_statuses) == 48
    assert all(st == 200 for st in all_statuses), f"Deadlock/503 detected: {all_statuses}"


def test_m3_rollup_accuracy_boundary_and_503_mapping(
    db_client: DatabaseClient, vclock: VirtualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify >= passing_score boundary, SUM(score_delta) net rollups, and 40P01->503 mapping."""
    seed_database(db_client, seed=DEFAULT_SEED, scale="small", include_digest=False)
    app = create_app(clock=vclock)

    with db_client.cursor(commit=True) as cur:
        cur.execute(
            "SELECT submission_id, course_id, learner_id FROM raw_submissions "
            "WHERE course_id = 'CRS-01' AND learner_id = 'LRN-0001' ORDER BY assessment_no LIMIT 1"
        )
        sub_id, cid, lid = cur.fetchone()
        cur.execute("SELECT SUM(score_delta) FROM grade_ledger WHERE submission_id = %s", (sub_id,))
        cur_net = float(cur.fetchone()[0])
        adj = round(70.00 - cur_net, 2)
        cur.execute(
            "INSERT INTO grade_ledger (submission_id, course_id, learner_id, attempt_no, "
            "entry_type, score_delta, passed, reason, idempotency_key, recorded_at) "
            "VALUES (%s, %s, %s, 99, 'CORRECTION', %s, TRUE, 'boundary_probe', %s, %s)",
            (sub_id, cid, lid, adj, f"probe:boundary:{sub_id}", vclock.now()),
        )

    sync_gradebook_batch(db_client, [("CRS-01", "LRN-0001")], vclock)
    with db_client.cursor(commit=False) as cur:
        cur.execute(
            "SELECT graded_count, passed_count, total_score FROM gradebook_rollups "
            "WHERE course_id = 'CRS-01' AND learner_id = 'LRN-0001'"
        )
        g_cnt, p_cnt, tot_s = cur.fetchone()
        assert int(g_cnt) == 5
        assert int(p_cnt) == 5  # score == 70.00 must count as passed (>= 70.00)
        cur.execute(
            "SELECT COALESCE(SUM(net_s), 0.0) FROM ("
            "  SELECT submission_id, SUM(score_delta) AS net_s FROM grade_ledger "
            "  WHERE course_id = 'CRS-01' AND learner_id = 'LRN-0001' GROUP BY submission_id"
            ") t"
        )
        exp_tot = round(float(cur.fetchone()[0]), 2)
        assert abs(float(tot_s) - exp_tot) <= 0.01

        cur.execute(
            "SELECT graded_submissions, avg_score FROM courses WHERE course_id = 'CRS-01'"
        )
        c_graded, c_avg = cur.fetchone()
        assert int(c_graded) > 0
        assert float(c_avg) > 0.0

    # Verify API maps PostgreSQL SQLSTATE 40P01 to HTTP 503 Service Unavailable.
    def _raise_40p01(*_args: Any, **_kwargs: Any) -> dict[str, int]:
        raise pg8000.dbapi.DatabaseError({"C": "40P01", "M": "deadlock detected"})

    monkeypatch.setattr(api_module, "sync_gradebook_batch", _raise_40p01)
    sc_err, _, body_err = asgi_request(
        app,
        "POST",
        "/api/v1/gradebook/sync",
        json_body={"pairs": [{"course_id": "CRS-01", "learner_id": "LRN-0001"}]},
    )
    assert sc_err == 503
    assert "40P01" in body_err.decode("utf-8")
