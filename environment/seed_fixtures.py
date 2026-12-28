# SPDX-License-Identifier: MIT
"""Synthetic course catalog, rubric payload builders, and SQL templates for outage seeding."""

from __future__ import annotations

import json
import random

COURSE_CATALOG: tuple[tuple[str, str], ...] = (
    ("CS101", "Foundations of Algorithms"),
    ("CS102", "Distributed Systems Engineering"),
    ("DS201", "Applied Statistical Modeling"),
    ("DS204", "Data Pipelines and Reliability"),
    ("SE210", "Database Concurrency Control"),
    ("SE220", "Cloud Incident Operations"),
    ("ML301", "Supervised Learning Lab"),
    ("ML310", "Evaluation and Benchmarking"),
    ("NET215", "Network Protocols and Tracing"),
    ("SEC240", "Application Security Fundamentals"),
    ("WEB150", "Modern API Design"),
    ("SYS305", "Storage Engines and Transactions"),
)

SCALE_CONFIGS: dict[str, dict[str, int]] = {
    "full": {
        "courses": 12,
        "learners": 420,
        "enrollments": 480,
        "awarded_ok": 45,
        "missing_completed": 60,
        "dup_grades": 24,
        "missing_queued": 35,
        "missing_queued_zombies": 20,
        "poison_enrollments": 18,
        "rest_completed": 699,
        "rest_zombies": 44,
    },
    "small": {
        "courses": 4,
        "learners": 24,
        "enrollments": 28,
        "awarded_ok": 4,
        "missing_completed": 5,
        "dup_grades": 4,
        "missing_queued": 3,
        "missing_queued_zombies": 2,
        "poison_enrollments": 3,
        "rest_completed": 35,
        "rest_zombies": 4,
    },
}

INSERT_SQL: dict[str, str] = {
    "courses": (
        "INSERT INTO courses (course_id, code, title, passing_score, required_assessments, "
        "graded_submissions, passed_submissions, avg_score, updated_at)"
    ),
    "learners": (
        "INSERT INTO learners (learner_id, handle, email, graded_submissions, "
        "completed_courses, avg_score, updated_at)"
    ),
    "enrollments": "INSERT INTO enrollments (course_id, learner_id, enrolled_at)",
    "raw_submissions": (
        "INSERT INTO raw_submissions (submission_id, course_id, learner_id, "
        "assessment_no, payload_text, payload_sha256, submitted_at)"
    ),
    "grading_jobs": (
        "INSERT INTO grading_jobs (job_id, submission_id, course_id, learner_id, status, "
        "attempt_no, max_attempts, leased_by, leased_at, lease_expires_at, next_attempt_at, "
        "last_error, final_score, passed, completed_at, updated_at)"
    ),
    "grade_ledger": (
        "INSERT INTO grade_ledger (submission_id, course_id, learner_id, attempt_no, "
        "entry_type, score_delta, passed, reason, idempotency_key, recorded_at)"
    ),
    "gradebook_rollups": (
        "INSERT INTO gradebook_rollups (course_id, learner_id, graded_count, passed_count, "
        "total_score, avg_score, eligible_for_award, updated_at)"
    ),
    "completion_awards": (
        "INSERT INTO completion_awards (course_id, learner_id, award_code, avg_score, "
        "idempotency_key, issued_at)"
    ),
}


def build_valid_rubric_payload(a_no: int, target: float, rng: random.Random) -> tuple[str, float]:
    """Generate a valid weighted rubric JSON payload and its exact percentage score."""
    s1 = max(0.0, min(100.0, target + rng.uniform(-2.0, 2.0)))
    s2 = max(0.0, min(100.0, (target - 0.4 * s1) / 0.6))
    e1, e2 = round((s1 / 100.0) * 40.0, 2), round((s2 / 100.0) * 60.0, 2)
    obj = {
        "rubric_version": 1,
        "assessment_no": a_no,
        "note": f"grading_submission_a{a_no}",
        "items": [
            {"id": "q1", "weight": 0.4, "earned": e1, "max": 40.0},
            {"id": "q2", "weight": 0.6, "earned": e2, "max": 60.0},
        ],
    }
    score = round(0.4 * (e1 / 40.0) * 100.0 + 0.6 * (e2 / 60.0) * 100.0, 2)
    return json.dumps(obj, separators=(",", ":"), sort_keys=True), score


def build_poison_payload(idx: int, a_no: int) -> str:
    """Generate deterministic malformed JSON, invalid UTF-8 surrogate, or broken rubric payloads."""
    if idx % 3 == 0:
        return (
            f'{{"rubric_version":1,"assessment_no":{a_no},'
            f'"note":"truncated_{idx}","items":[{{"weight":0.5'
        )
    if idx % 3 == 1:
        sur = "\\ud800" if idx % 2 == 0 else "\\udfff"
        return (
            f'{{"rubric_version":1,"assessment_no":{a_no},"note":"corrupt_{sur}_utf8_{idx}",'
            f'"items":[{{"id":"q1","weight":1.0,"earned":82.0,"max":100.0}}]}}'
        )
    variants = (
        {"rubric_version": 1, "assessment_no": a_no, "items": []},
        {
            "rubric_version": 1,
            "assessment_no": a_no,
            "note": "bad_w",
            "items": [{"id": "q1", "weight": 0.4, "earned": 30.0, "max": 40.0}],
        },
        {
            "rubric_version": 1,
            "assessment_no": a_no,
            "note": "neg",
            "items": [{"id": "q1", "weight": 1.0, "earned": -10.0, "max": 100.0}],
        },
        {
            "rubric_version": 1,
            "assessment_no": a_no,
            "note": "zero_m",
            "items": [{"id": "q1", "weight": 1.0, "earned": 0.0, "max": 0.0}],
        },
        {
            "rubric_version": 1,
            "assessment_no": a_no,
            "note": "over_m",
            "items": [{"id": "q1", "weight": 1.0, "earned": 125.0, "max": 100.0}],
        },
    )
    var = (idx // 3) % 6
    if var < 5:
        return json.dumps(variants[var], separators=(",", ":"), sort_keys=True)
    return (
        f'{{"rubric_version":1,"assessment_no":{a_no},"note":"nan",'
        f'"items":[{{"id":"q1","weight":1.0,"earned":NaN,"max":100.0}}]}}'
    )
