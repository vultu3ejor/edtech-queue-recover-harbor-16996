# SPDX-License-Identifier: MIT
"""Degraded baseline reconciliation service (append-only corrections and awards unimplemented)."""

from __future__ import annotations

from typing import Any

from app.clock import VirtualClock
from app.db import DatabaseClient, compute_raw_submissions_sha256


def compute_drift_report(db: DatabaseClient) -> dict[str, Any]:
    """Compute exact ledger, award, and rollup drift directly from PostgreSQL tables."""
    with db.cursor(commit=False) as cur:
        cur.execute(
            "SELECT COUNT(*) FROM ("
            "  SELECT j.submission_id, j.final_score, COALESCE(SUM(l.score_delta), 0.0) AS net_s "
            "  FROM grading_jobs j "
            "  LEFT JOIN grade_ledger l ON l.submission_id = j.submission_id "
            "  WHERE j.status = 'COMPLETED' "
            "  GROUP BY j.submission_id, j.final_score "
            "  HAVING ABS(COALESCE(SUM(l.score_delta), 0.0) - j.final_score) > 0.005"
            ") d"
        )
        grade_drift_count = int(cur.fetchone()[0])

        eligible_cte = (
            "WITH sub_net AS ("
            "  SELECT j.submission_id, j.course_id, j.learner_id, j.final_score, "
            "         COALESCE(SUM(l.score_delta), 0.0) AS net_score "
            "  FROM grading_jobs j "
            "  LEFT JOIN grade_ledger l ON l.submission_id = j.submission_id "
            "  WHERE j.status = 'COMPLETED' "
            "  GROUP BY j.submission_id, j.course_id, j.learner_id, j.final_score"
            "), eligible AS ("
            "  SELECT e.course_id, e.learner_id, ROUND(AVG(s.net_score), 2) AS avg_score "
            "  FROM enrollments e "
            "  JOIN courses c ON c.course_id = e.course_id "
            "  JOIN sub_net s ON s.course_id = e.course_id AND s.learner_id = e.learner_id "
            "  GROUP BY e.course_id, e.learner_id, c.required_assessments, c.passing_score "
            "  HAVING COUNT(s.submission_id) = c.required_assessments "
            "     AND SUM(CASE WHEN s.net_score >= c.passing_score "
            "                  AND ABS(s.net_score - s.final_score) <= 0.005 "
            "             THEN 1 ELSE 0 END) = c.required_assessments"
            ") "
        )
        cur.execute(
            eligible_cte
            + "SELECT COUNT(*) FROM eligible el "
            "LEFT JOIN completion_awards a "
            "  ON a.course_id = el.course_id AND a.learner_id = el.learner_id "
            "WHERE a.award_id IS NULL"
        )
        missing_awards_count = int(cur.fetchone()[0])

        cur.execute(
            eligible_cte
            + "SELECT COUNT(*) FROM completion_awards a "
            "LEFT JOIN eligible el "
            "  ON el.course_id = a.course_id AND el.learner_id = a.learner_id "
            "WHERE el.course_id IS NULL"
        )
        spurious_awards_count = int(cur.fetchone()[0])

        cur.execute(
            "WITH sub_net AS ("
            "  SELECT submission_id, course_id, learner_id, SUM(score_delta) AS net_score "
            "  FROM grade_ledger GROUP BY submission_id, course_id, learner_id"
            "), expected AS ("
            "  SELECT e.course_id, e.learner_id, "
            "         COUNT(s.submission_id) AS exp_graded, "
            "         COALESCE(SUM(CASE WHEN s.net_score >= c.passing_score THEN 1 ELSE 0 END), 0) "
            "           AS exp_passed, "
            "         COALESCE(SUM(s.net_score), 0.0) AS exp_total "
            "  FROM enrollments e "
            "  JOIN courses c ON c.course_id = e.course_id "
            "  LEFT JOIN sub_net s ON s.course_id = e.course_id AND s.learner_id = e.learner_id "
            "  GROUP BY e.course_id, e.learner_id"
            ") "
            "SELECT COUNT(*) FROM expected ex "
            "LEFT JOIN gradebook_rollups r "
            "  ON r.course_id = ex.course_id AND r.learner_id = ex.learner_id "
            "WHERE r.course_id IS NULL "
            "   OR r.graded_count <> ex.exp_graded "
            "   OR r.passed_count <> ex.exp_passed "
            "   OR ABS(r.total_score - ex.exp_total) > 0.01"
        )
        rollup_drift_count = int(cur.fetchone()[0])

        cur.execute("SELECT COUNT(*) FROM grade_ledger WHERE entry_type = 'CORRECTION'")
        total_corrections = int(cur.fetchone()[0])
        cur.execute("SELECT COUNT(*) FROM completion_awards")
        total_awards = int(cur.fetchone()[0])

    drift = (
        grade_drift_count + missing_awards_count + spurious_awards_count + rollup_drift_count
    )
    return {
        "total_corrections": total_corrections,
        "total_awards": total_awards,
        "grade_drift_count": grade_drift_count,
        "missing_awards_count": missing_awards_count,
        "spurious_awards_count": spurious_awards_count,
        "rollup_drift_count": rollup_drift_count,
        "drift": drift,
        "raw_submissions_sha256": compute_raw_submissions_sha256(db),
    }


def reconcile_recovery(db: DatabaseClient, clock: VirtualClock) -> dict[str, Any]:
    """Degraded baseline: append-only ledger correction and award backfill not implemented."""
    _ = (db, clock)
    raise NotImplementedError("append-only recovery reconciliation not implemented")
