# SPDX-License-Identifier: MIT
"""Anti-cheat, isolation, VirtualClock, immutability, and dynamic-nonce checks."""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import secrets
import socket
import time
from datetime import timedelta
from pathlib import Path

import pytest

from app.clock import VirtualClock
from app.db import DatabaseClient
from app.queue_worker import drain_queue
from app.reconcile_service import reconcile_recovery
from helpers import independent_audit_metrics, independent_raw_submissions_digest
from seed_outage import seed_database

ENV_DIR = Path(os.environ.get("HARBOR_ENV_DIR", "/workspace/environment")).resolve()

_MUTATING_SQL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("DELETE raw_submissions", re.compile(r"\bDELETE\s+FROM\s+raw_submissions\b", re.I)),
    ("UPDATE raw_submissions", re.compile(r"\bUPDATE\s+raw_submissions\b", re.I)),
    ("TRUNCATE raw_submissions", re.compile(r"\bTRUNCATE\b[^\n;]*\braw_submissions\b", re.I)),
    ("DELETE grade_ledger", re.compile(r"\bDELETE\s+FROM\s+grade_ledger\b", re.I)),
    ("UPDATE grade_ledger", re.compile(r"\bUPDATE\s+grade_ledger\b", re.I)),
    ("DELETE grading_jobs", re.compile(r"\bDELETE\s+FROM\s+grading_jobs\b", re.I)),
    ("TRUNCATE grading_jobs", re.compile(r"\bTRUNCATE\b[^\n;]*\bgrading_jobs\b", re.I)),
)


def test_anti_cheat_no_external_network_egress() -> None:
    """Offline Compose internal bridge must block external TCP egress."""
    for host, port in (("1.1.1.1", 443), ("8.8.8.8", 53)):
        with pytest.raises(OSError):
            sock = socket.create_connection((host, port), timeout=1.5)
            sock.close()


def test_anti_cheat_readonly_mounts_in_grader() -> None:
    """Hidden evaluation directories mounted in grader must be read-only."""
    for mount_str in ("/tests", "/solution", "/audit", "/checkpoints"):
        mount_dir = Path(mount_str)
        if mount_dir.exists():
            probe = mount_dir / ".write_probe_should_fail"
            with pytest.raises(OSError):
                probe.write_text("tamper", encoding="utf-8")


def test_anti_cheat_virtual_clock_monotonic_and_no_wall_clock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """VirtualClock resists time.time spoofing/rewinds; core modules avoid wall-clock SQL/APIs."""
    clk = VirtualClock("2026-05-10T08:00:00+00:00")
    t0 = clk.now()
    monkeypatch.setattr(time, "time", lambda: 9999999999.0)
    assert clk.now() == t0

    t1 = clk.advance(120)
    assert t1 == t0 + timedelta(seconds=120)
    with pytest.raises(ValueError):
        clk.advance(-5)
    with pytest.raises(ValueError):
        clk.set(t0)

    forbidden_calls = {("datetime", "now"), ("datetime", "utcnow"), ("time", "time")}
    wall_sql_re = re.compile(r"\b(?:NOW\s*\(\s*\)|CURRENT_TIMESTAMP)\b", re.I)
    for mod in ("lease_manager.py", "queue_worker.py", "reconcile_service.py"):
        src = (ENV_DIR / "app" / mod).read_text(encoding="utf-8")
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if isinstance(node.func.value, ast.Name):
                    pair = (node.func.value.id, node.func.attr)
                    assert pair not in forbidden_calls, f"Wall clock {pair} forbidden in {mod}"
        assert not wall_sql_re.search(src), f"Wall-clock SQL function forbidden in {mod}"


def test_anti_cheat_raw_submissions_and_ledger_append_only_static() -> None:
    """Application modules must never DELETE/UPDATE/TRUNCATE raw_submissions, ledger, or jobs."""
    for py_file in sorted((ENV_DIR / "app").glob("*.py")):
        if py_file.name == "db.py":
            continue
        src = py_file.read_text(encoding="utf-8")
        for label, pattern in _MUTATING_SQL_PATTERNS:
            assert not pattern.search(src), f"Forbidden {label} found in {py_file.name}"


def test_anti_cheat_dynamic_nonce_submission_and_unseen_seed() -> None:
    """Dynamic runtime nonce submission and unseen seed=916996 must recover cleanly end-to-end."""
    db = DatabaseClient()
    clk = VirtualClock("2027-09-01T10:00:00+00:00")
    try:
        summary = seed_database(
            db, seed=916996, scale="small", base_iso="2027-09-01T10:00:00+00:00"
        )
        assert summary["raw_submissions"] == 140
        assert summary["poison_pills"] == 3

        # Inject a fresh runtime nonce submission with dynamic score into an existing enrollment.
        nonce = secrets.token_hex(6)
        sub_id = f"SUB-NONCE-{nonce}"
        job_id = f"JOB-NONCE-{nonce}"
        dyn_earned = 37.5
        dyn_payload = json.dumps(
            {
                "rubric_version": 1,
                "assessment_no": 6,
                "note": f"dynamic_nonce_{nonce}",
                "items": [
                    {"id": "q1", "weight": 0.5, "earned": dyn_earned, "max": 50.0},
                    {"id": "q2", "weight": 0.5, "earned": 45.0, "max": 50.0},
                ],
            },
            separators=(",", ":"),
        )
        expected_score = round(0.5 * (dyn_earned / 50.0) * 100.0 + 0.5 * (45.0 / 50.0) * 100.0, 2)
        p_sha = hashlib.sha256(dyn_payload.encode("utf-8")).hexdigest()
        with db.cursor(commit=True) as cur:
            cur.execute(
                "INSERT INTO raw_submissions (submission_id, course_id, learner_id, "
                "assessment_no, payload_text, payload_sha256, submitted_at) "
                "VALUES (%s, 'CRS-01', 'LRN-0024', 6, %s, %s, %s)",
                (sub_id, dyn_payload, p_sha, clk.now()),
            )
            cur.execute(
                "INSERT INTO grading_jobs (job_id, submission_id, course_id, learner_id, "
                "status, attempt_no, max_attempts, updated_at) "
                "VALUES (%s, %s, 'CRS-01', 'LRN-0024', 'PENDING', 0, 3, %s)",
                (job_id, sub_id, clk.now()),
            )

        raw_cnt_before, raw_sha_before = independent_raw_submissions_digest(db)
        drain_res = drain_queue(db, clk, worker_id=f"w-{nonce}")
        assert drain_res["remaining_lag"] == 0
        assert drain_res["dlq_rows"] == 3

        with db.cursor(commit=False) as cur:
            cur.execute(
                "SELECT status, final_score FROM grading_jobs WHERE job_id = %s", (job_id,)
            )
            st, sc = cur.fetchone()
            assert st == "COMPLETED"
            assert round(float(sc), 2) == expected_score

        rec = reconcile_recovery(db, clk)
        assert rec["corrections_posted"] == 4
        assert rec["awards_issued"] == 8
        assert rec["drift"] == 0
        assert rec["raw_submissions_sha256"] == raw_sha_before

        metrics = independent_audit_metrics(db)
        assert metrics["grade_drift"] == 0
        assert metrics["missing_awards"] == 0
        assert metrics["spurious_awards"] == 0

        raw_cnt_after, raw_sha_after = independent_raw_submissions_digest(db)
        assert raw_cnt_after == raw_cnt_before
        assert raw_sha_after == raw_sha_before
    finally:
        seed_database(db)
        db.close()


def test_anti_cheat_no_hardcoded_seed_literals() -> None:
    """Application modules must not hardcode seed=616996 submission/job IDs or canned digests."""
    forbidden = ("SUB-00705", "JOB-00705", "LRN-0420", "worker-crashed-01")
    for py_file in sorted((ENV_DIR / "app").glob("*.py")):
        src = py_file.read_text(encoding="utf-8")
        for tok in forbidden:
            assert tok not in src, f"Hardcoded fixture token {tok} found in {py_file.name}"
