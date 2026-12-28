# SPDX-License-Identifier: MIT
"""Deterministic outage seeder (seed=616996) for EdTech grading-queue recovery."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from datetime import timedelta
from typing import Any

from app.clock import parse_utc_iso
from app.config import DEFAULT_CLOCK_ISO, DEFAULT_SEED
from app.db import DatabaseClient, compute_raw_submissions_sha256
from seed_fixtures import (
    COURSE_CATALOG,
    INSERT_SQL,
    SCALE_CONFIGS,
    build_poison_payload,
    build_valid_rubric_payload,
)


def _bulk_insert(cur: Any, table: str, rows: list[tuple[Any, ...]], chunk: int = 400) -> None:
    if not rows:
        return
    sql_prefix = INSERT_SQL[table]
    ph = "(" + ",".join(["%s"] * len(rows[0])) + ")"
    for start in range(0, len(rows), chunk):
        batch = rows[start : start + chunk]
        cur.execute(
            f"{sql_prefix} VALUES {','.join([ph] * len(batch))}",
            tuple(v for row in batch for v in row),
        )


def compute_seed_digest(db: DatabaseClient) -> str:
    """Compute a deterministic SHA-256 across all seeded outage tables."""
    hasher = hashlib.sha256()
    queries = (
        (
            "courses",
            "SELECT course_id, code, passing_score, required_assessments "
            "FROM courses ORDER BY course_id",
        ),
        ("learners", "SELECT learner_id, handle, email FROM learners ORDER BY learner_id"),
        (
            "raw_submissions",
            "SELECT submission_id, course_id, learner_id, assessment_no, payload_sha256 "
            "FROM raw_submissions ORDER BY submission_id",
        ),
        (
            "grading_jobs",
            "SELECT job_id, submission_id, status, attempt_no, leased_by, final_score "
            "FROM grading_jobs ORDER BY job_id",
        ),
        (
            "grade_ledger",
            "SELECT submission_id, attempt_no, entry_type, score_delta, idempotency_key "
            "FROM grade_ledger ORDER BY idempotency_key",
        ),
        (
            "completion_awards",
            "SELECT course_id, learner_id, award_code, avg_score "
            "FROM completion_awards ORDER BY course_id, learner_id",
        ),
    )
    with db.cursor(commit=False) as cur:
        for table_name, sql in queries:
            cur.execute(sql)
            for row in cur.fetchall():
                rec = [table_name] + [str(v) for v in row]
                hasher.update((json.dumps(rec, separators=(",", ":")) + "\n").encode("utf-8"))
    return hasher.hexdigest()


def seed_database(
    db: DatabaseClient,
    seed: int = DEFAULT_SEED,
    scale: str = "full",
    base_iso: str = DEFAULT_CLOCK_ISO,
    include_digest: bool = True,
) -> dict[str, Any]:
    """Deterministically recreate and seed the degraded EdTech outage database."""
    rng, t0, cfg = random.Random(seed), parse_utc_iso(base_iso), SCALE_CONFIGS[scale]
    db.init_schema()
    db.reset_tables()

    ts_init = t0 - timedelta(hours=2)
    courses_rows = [
        (
            f"CRS-{i + 1:02d}", COURSE_CATALOG[i][0], COURSE_CATALOG[i][1],
            70.0, 5, 0, 0, 0.0, ts_init,
        )
        for i in range(cfg["courses"])
    ]
    learners_rows = [
        (
            f"LRN-{i + 1:04d}", f"learner_{i + 1:04d}",
            f"learner_{i + 1:04d}@edtech.example.test", 0, 0, 0.0, ts_init,
        )
        for i in range(cfg["learners"])
    ]
    n_c, n_l = cfg["courses"], cfg["learners"]
    enroll_pairs = [
        (
            f"CRS-{((idx % n_c) if idx < n_l else (((idx - n_l) + 1) % n_c)) + 1:02d}",
            f"LRN-{(idx if idx < n_l else (idx - n_l)) + 1:04d}",
        )
        for idx in range(cfg["enrollments"])
    ]
    enroll_rows = [
        (c, lr, t0 - timedelta(days=14) + timedelta(minutes=i))
        for i, (c, lr) in enumerate(enroll_pairs)
    ]

    b_awd = cfg["awarded_ok"]
    b_mcomp = b_awd + cfg["missing_completed"]
    b_mq = b_mcomp + cfg["missing_queued"]
    b_pois = b_mq + cfg["poison_enrollments"]

    raw_rows, job_rows, ledger_rows, award_rows = [], [], [], []
    completed_by_pair: dict[tuple[str, str], list[float]] = {}
    sub_seq = rest_seq = poison_seq = 0

    for e_idx, (cid, lid) in enumerate(enroll_pairs):
        for a_no in range(1, 6):
            sub_seq += 1
            sub_id, job_id = f"SUB-{sub_seq:05d}", f"JOB-{sub_seq:05d}"
            sub_at = t0 - timedelta(hours=6) + timedelta(seconds=sub_seq * 5)
            is_poison = b_mq <= e_idx < b_pois and a_no == 5

            if is_poison:
                payload, score = build_poison_payload(poison_seq, a_no), None
                poison_seq += 1
            elif e_idx < b_mq:
                payload, score = build_valid_rubric_payload(a_no, rng.uniform(75.0, 96.0), rng)
            elif e_idx < b_pois:
                payload, score = build_valid_rubric_payload(a_no, rng.uniform(62.0, 92.0), rng)
            else:
                tgt = rng.uniform(44.0, 66.0) if a_no == 5 else rng.uniform(60.0, 94.0)
                payload, score = build_valid_rubric_payload(a_no, tgt, rng)

            p_sha = hashlib.sha256(payload.encode("utf-8")).hexdigest()
            raw_rows.append((sub_id, cid, lid, a_no, payload, p_sha, sub_at))
            status, att, leased_by, leased_at, lease_exp = "PENDING", 0, None, None, None
            final_s, passed, comp_at, last_err = None, None, None, None

            if is_poison:
                last_err = "worker_crash_unhandled_payload"
            elif e_idx < b_mcomp:
                status = "COMPLETED"
            elif e_idx < b_mq:
                q_off = e_idx - b_mcomp
                if a_no <= 4:
                    status = "COMPLETED"
                elif q_off < cfg["missing_queued_zombies"]:
                    status, att, leased_by = "CLAIMED", 1, f"worker-crashed-{(q_off % 8) + 1:02d}"
                    leased_at = t0 - timedelta(seconds=360 + (q_off % 5) * 30)
                    lease_exp = leased_at + timedelta(seconds=30)
            elif e_idx < b_pois:
                status = "COMPLETED" if a_no <= 2 else "PENDING"
            else:
                if rest_seq < cfg["rest_completed"]:
                    status = "COMPLETED"
                elif rest_seq < cfg["rest_completed"] + cfg["rest_zombies"]:
                    z_i = rest_seq - cfg["rest_completed"]
                    status, att, leased_by = "CLAIMED", 1, f"worker-crashed-{(z_i % 8) + 1:02d}"
                    leased_at = t0 - timedelta(seconds=240 + (z_i % 6) * 30)
                    lease_exp = leased_at + timedelta(seconds=30)
                rest_seq += 1

            if status == "COMPLETED" and score is not None:
                att, final_s, passed = 1, score, score >= 70.0
                comp_at = sub_at + timedelta(seconds=12)
                ledger_rows.append((
                    sub_id, cid, lid, 1, "GRADE", score, passed,
                    "graded_submission", f"grade:{sub_id}:attempt:1", comp_at,
                ))
                completed_by_pair.setdefault((cid, lid), []).append(score)
                if b_awd <= e_idx < (b_awd + cfg["dup_grades"]) and a_no == 5:
                    ledger_rows.append((
                        sub_id, cid, lid, 2, "GRADE", score, passed,
                        "duplicate_retry_during_outage", f"grade:{sub_id}:dup_outage",
                        comp_at + timedelta(seconds=9),
                    ))
                    completed_by_pair[(cid, lid)].append(score)

            job_rows.append((
                job_id, sub_id, cid, lid, status, att, 3, leased_by, leased_at,
                lease_exp, None, last_err, final_s, passed, comp_at,
                comp_at or leased_at or sub_at,
            ))

        if e_idx < b_awd:
            sc = completed_by_pair[(cid, lid)]
            avg_awd = round(sum(sc) / len(sc), 2)
            award_rows.append((
                cid, lid, f"AWD-{cid}-{lid}", avg_awd,
                f"award:{cid}:{lid}", t0 - timedelta(hours=1),
            ))

    ts_rollup = t0 - timedelta(minutes=30)
    rollup_rows = []
    for cid, lid in enroll_pairs:
        sc = completed_by_pair.get((cid, lid), [])
        g_cnt, p_cnt = len(sc), sum(1 for x in sc if x >= 70.0)
        tot = round(sum(sc), 2)
        avg = round(tot / g_cnt, 2) if g_cnt else 0.0
        rollup_rows.append((cid, lid, g_cnt, p_cnt, tot, avg, False, ts_rollup))

    with db.cursor(commit=True) as cur:
        for table, rows in (
            ("courses", courses_rows), ("learners", learners_rows),
            ("enrollments", enroll_rows), ("raw_submissions", raw_rows),
            ("grading_jobs", job_rows), ("grade_ledger", ledger_rows),
            ("gradebook_rollups", rollup_rows), ("completion_awards", award_rows),
        ):
            _bulk_insert(cur, table, rows)

    return {
        "seed": seed, "scale": scale, "courses": len(courses_rows),
        "learners": len(learners_rows), "enrollments": len(enroll_rows),
        "raw_submissions": len(raw_rows), "poison_pills": poison_seq,
        "zombie_leases": cfg["missing_queued_zombies"] + cfg["rest_zombies"],
        "duplicate_grades": cfg["dup_grades"], "existing_awards": len(award_rows),
        "missed_awards": cfg["missing_completed"] + cfg["missing_queued"],
        "raw_submissions_sha256": compute_raw_submissions_sha256(db),
        "sha256": compute_seed_digest(db) if include_digest else "",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed deterministic EdTech outage database.")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--scale", choices=("full", "small"), default="full")
    args = parser.parse_args()
    db = DatabaseClient()
    try:
        summary = seed_database(db, seed=args.seed, scale=args.scale)
    finally:
        db.close()
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
