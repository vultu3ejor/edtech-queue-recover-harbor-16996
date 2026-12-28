# SPDX-License-Identifier: MIT
"""M1 verification: deterministic outage baseline, poison-pill DLQ, and exponential backoff."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from app.clock import VirtualClock
from app.config import DEFAULT_SEED
from app.db import DatabaseClient
from app.queue_worker import (
    PoisonPayloadError,
    TransientGradingError,
    compute_backoff_seconds,
    drain_queue,
    process_job,
    validate_and_score_rubric,
)
from helpers import independent_raw_submissions_digest
from seed_outage import seed_database


def test_m1_seed_determinism_and_outage_baseline(db_client: DatabaseClient, env_dir: Path) -> None:
    """Seed=616996 reproduces exact outage counts and identical SHA-256 across re-seeds."""
    s1 = seed_database(db_client, seed=DEFAULT_SEED, scale="full")
    s2 = seed_database(db_client, seed=DEFAULT_SEED, scale="full")
    assert s1["sha256"] == s2["sha256"]
    assert s1["raw_submissions_sha256"] == s2["raw_submissions_sha256"]
    assert s1["courses"] == 12
    assert s1["learners"] == 420
    assert s1["raw_submissions"] == 2400
    assert s1["poison_pills"] == 18
    assert s1["zombie_leases"] == 64
    assert s1["duplicate_grades"] == 24
    assert s1["existing_awards"] == 45
    assert s1["missed_awards"] == 95

    log_path = env_dir / "logs" / "incident.jsonl"
    assert log_path.is_file()
    raw_lines = log_path.read_text(encoding="utf-8").splitlines()
    lines = [json.loads(ln) for ln in raw_lines if ln.strip()]
    assert len(lines) >= 12
    events = {entry["event"] for entry in lines}
    assert {"worker_crash", "zombie_lease_backlog", "pg_deadlock", "ledger_drift_alert"} <= events


def test_m1_rubric_validator_and_exponential_backoff() -> None:
    """Validate strict UTF-8/JSON/NaN/rubric bounds and capped exponential backoff."""
    assert compute_backoff_seconds(1, base=2.0, cap=60.0) == 2.0
    assert compute_backoff_seconds(2, base=2.0, cap=60.0) == 4.0
    assert compute_backoff_seconds(3, base=2.0, cap=60.0) == 8.0
    assert compute_backoff_seconds(10, base=2.0, cap=60.0) == 60.0

    bad_cases = [
        ('{"rubric_version":1,"items":[', "MALFORMED_JSON"),
        (
            '{"rubric_version":1,"note":"\\ud800bad",'
            '"items":[{"weight":1.0,"earned":80,"max":100}]}',
            "INVALID_UTF8",
        ),
        (
            '{"rubric_version":1,"note":"bad\\u0000nul",'
            '"items":[{"weight":1.0,"earned":80,"max":100}]}',
            "INVALID_UTF8",
        ),
        ('{"rubric_version":1,"items":[]}', "INVALID_RUBRIC"),
        ('{"rubric_version":1,"items":[{"weight":0.5,"earned":40,"max":50}]}', "INVALID_RUBRIC"),
        ('{"rubric_version":1,"items":[{"weight":1.0,"earned":-1,"max":100}]}', "INVALID_RUBRIC"),
        ('{"rubric_version":1,"items":[{"weight":1.0,"earned":101,"max":100}]}', "INVALID_RUBRIC"),
        ('{"rubric_version":1,"items":[{"weight":1.0,"earned":0,"max":0}]}', "INVALID_RUBRIC"),
        ('{"rubric_version":1,"items":[{"weight":1.0,"earned":NaN,"max":100}]}', "INVALID_RUBRIC"),
        (
            '{"rubric_version":1,"bonus":NaN,'
            '"items":[{"weight":1.0,"earned":80,"max":100}]}',
            "INVALID_RUBRIC",
        ),
    ]
    for payload, expected_code in bad_cases:
        with pytest.raises(PoisonPayloadError) as exc_info:
            validate_and_score_rubric(payload)
        assert exc_info.value.code == expected_code

    valid_payload = json.dumps(
        {
            "rubric_version": 1,
            "note": "ok",
            "items": [
                {"weight": 0.4, "earned": 32.0, "max": 40.0},
                {"weight": 0.6, "earned": 54.0, "max": 60.0},
            ],
        }
    )
    assert validate_and_score_rubric(valid_payload) == 86.0


def test_m1_poison_pill_dlq_and_exponential_backoff(seeded_db: Any, vclock: VirtualClock) -> None:
    """Poison-pill guard routes 18 malformed payloads to grading_dlq with VirtualClock retry."""
    db, summary = seeded_db
    raw_cnt_before, raw_sha_before = independent_raw_submissions_digest(db)
    assert raw_cnt_before == 2400
    assert raw_sha_before == summary["raw_submissions_sha256"]

    # Verify transient retry exponential backoff scheduling via VirtualClock.
    with db.cursor(commit=True) as cur:
        cur.execute(
            "SELECT j.job_id, j.submission_id, j.course_id, j.learner_id, j.max_attempts, "
            "r.payload_text, r.payload_sha256 "
            "FROM grading_jobs j JOIN raw_submissions r ON r.submission_id = j.submission_id "
            "WHERE j.status = 'PENDING' AND j.last_error IS NULL ORDER BY j.job_id LIMIT 1"
        )
        row = cur.fetchone()
        probe_job = {
            "job_id": str(row[0]),
            "submission_id": str(row[1]),
            "course_id": str(row[2]),
            "learner_id": str(row[3]),
            "attempt_no": 1,
            "max_attempts": int(row[4]),
            "payload_text": str(row[5]),
            "payload_sha256": str(row[6]),
        }
        cur.execute(
            "UPDATE grading_jobs SET status='CLAIMED', attempt_no=1, leased_by='worker-probe', "
            "leased_at=%s, lease_expires_at=%s WHERE job_id=%s",
            (vclock.now(), vclock.now() + timedelta(seconds=30), probe_job["job_id"]),
        )

    def _boom(_job: dict[str, Any]) -> None:
        raise TransientGradingError("transient_rpc_timeout")

    res_retry = process_job(db, probe_job, "worker-probe", vclock, transient_error_fn=_boom)
    assert res_retry["status"] == "RETRYING"
    assert res_retry["backoff_seconds"] == 2.0
    with db.cursor(commit=True) as cur:
        cur.execute(
            "SELECT status, next_attempt_at FROM grading_jobs WHERE job_id = %s",
            (probe_job["job_id"],),
        )
        st_db, next_at_db = cur.fetchone()
        assert st_db == "RETRYING"
        assert next_at_db == vclock.now() + timedelta(seconds=2.0)
        # Restore probe job to PENDING before full drain test.
        cur.execute(
            "UPDATE grading_jobs SET status='PENDING', attempt_no=0, next_attempt_at=NULL, "
            "last_error=NULL WHERE job_id = %s",
            (probe_job["job_id"],),
        )

    # Drain pending jobs: 18 poison pills move cleanly to grading_dlq, 0 worker crashes.
    drain_res = drain_queue(db, vclock, worker_id="worker-m1", batch_size=250, sync_rollups=False)
    assert drain_res["dead_lettered"] == 18
    assert drain_res["dlq_rows"] == 18

    with db.cursor(commit=False) as cur:
        cur.execute("SELECT error_code, COUNT(*) FROM grading_dlq GROUP BY error_code")
        code_counts = {str(k): int(v) for k, v in cur.fetchall()}
    assert code_counts == {"MALFORMED_JSON": 6, "INVALID_UTF8": 6, "INVALID_RUBRIC": 6}

    raw_cnt_after, raw_sha_after = independent_raw_submissions_digest(db)
    assert raw_cnt_after == 2400
    assert raw_sha_after == raw_sha_before


def test_m1_dlq_small_scale_routing(db_client: DatabaseClient, vclock: VirtualClock) -> None:
    """Verify poison-pill DLQ routing and error codes quickly on small outage scale."""
    summary = seed_database(db_client, seed=DEFAULT_SEED, scale="small", include_digest=False)
    drain_res = drain_queue(
        db_client, vclock, worker_id="worker-m1-sm", batch_size=100, sync_rollups=False
    )
    assert drain_res["dead_lettered"] == 3
    assert drain_res["dlq_rows"] == 3
    with db_client.cursor(commit=False) as cur:
        cur.execute("SELECT error_code, COUNT(*) FROM grading_dlq GROUP BY error_code")
        code_counts = {str(k): int(v) for k, v in cur.fetchall()}
    assert code_counts == {"MALFORMED_JSON": 1, "INVALID_UTF8": 1, "INVALID_RUBRIC": 1}
    raw_cnt, raw_sha = independent_raw_submissions_digest(db_client)
    assert raw_cnt == 140
    assert raw_sha == summary["raw_submissions_sha256"]
