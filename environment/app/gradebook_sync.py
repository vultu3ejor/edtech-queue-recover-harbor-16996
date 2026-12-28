# SPDX-License-Identifier: MIT
"""Degraded baseline gradebook rollup sync (locks courses/learners in opposite order -> 40P01)."""

from __future__ import annotations

import time
from collections.abc import Sequence

from app.clock import VirtualClock
from app.db import DatabaseClient


def _refresh_rollup_sql(
    cur: object,
    pairs: list[tuple[str, str]],
    course_ids: list[str],
    learner_ids: list[str],
    now: object,
) -> None:
    """Update gradebook_rollups, courses, and learners from grade_ledger sums."""
    for cid, lid in pairs:
        cur.execute(  # type: ignore[attr-defined]
            "SELECT c.passing_score, c.required_assessments, "
            "COUNT(sub.submission_id), "
            "COALESCE(SUM(CASE WHEN sub.net_score >= c.passing_score THEN 1 ELSE 0 END), 0), "
            "COALESCE(SUM(sub.net_score), 0.0) "
            "FROM courses c "
            "LEFT JOIN ("
            "  SELECT submission_id, SUM(score_delta) AS net_score "
            "  FROM grade_ledger "
            "  WHERE course_id = %s AND learner_id = %s "
            "  GROUP BY submission_id"
            ") sub ON TRUE "
            "WHERE c.course_id = %s "
            "GROUP BY c.passing_score, c.required_assessments",
            (cid, lid, cid),
        )
        row = cur.fetchone()  # type: ignore[attr-defined]
        if not row:
            continue
        req_n = int(row[1])
        g_cnt = int(row[2])
        p_cnt = int(row[3])
        tot = round(float(row[4]), 2)
        avg = round(tot / g_cnt, 2) if g_cnt > 0 else 0.0
        elig = g_cnt == req_n and p_cnt == req_n
        cur.execute(  # type: ignore[attr-defined]
            "INSERT INTO gradebook_rollups "
            "(course_id, learner_id, graded_count, passed_count, total_score, avg_score, "
            "eligible_for_award, updated_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (course_id, learner_id) DO UPDATE SET "
            "graded_count = EXCLUDED.graded_count, passed_count = EXCLUDED.passed_count, "
            "total_score = EXCLUDED.total_score, avg_score = EXCLUDED.avg_score, "
            "eligible_for_award = EXCLUDED.eligible_for_award, updated_at = EXCLUDED.updated_at",
            (cid, lid, g_cnt, p_cnt, tot, avg, elig, now),
        )

    for cid in course_ids:
        cur.execute(  # type: ignore[attr-defined]
            "SELECT COALESCE(SUM(graded_count), 0), COALESCE(SUM(passed_count), 0), "
            "COALESCE(SUM(total_score), 0.0) FROM gradebook_rollups WHERE course_id = %s",
            (cid,),
        )
        g_sum, p_sum, t_sum = cur.fetchone()  # type: ignore[attr-defined]
        g_i, p_i, t_f = int(g_sum), int(p_sum), float(t_sum)
        c_avg = round(t_f / g_i, 2) if g_i > 0 else 0.0
        cur.execute(  # type: ignore[attr-defined]
            "UPDATE courses SET graded_submissions = %s, passed_submissions = %s, "
            "avg_score = %s, updated_at = %s WHERE course_id = %s",
            (g_i, p_i, c_avg, now, cid),
        )

    for lid in learner_ids:
        cur.execute(  # type: ignore[attr-defined]
            "SELECT COALESCE(SUM(graded_count), 0), COALESCE(SUM(total_score), 0.0) "
            "FROM gradebook_rollups WHERE learner_id = %s",
            (lid,),
        )
        g_sum, t_sum = cur.fetchone()  # type: ignore[attr-defined]
        g_i, t_f = int(g_sum), float(t_sum)
        l_avg = round(t_f / g_i, 2) if g_i > 0 else 0.0
        cur.execute(  # type: ignore[attr-defined]
            "UPDATE learners SET graded_submissions = %s, avg_score = %s, updated_at = %s "
            "WHERE learner_id = %s",
            (g_i, l_avg, now, lid),
        )


def sync_gradebook_batch(
    db: DatabaseClient,
    pairs: Sequence[tuple[str, str]],
    clock: VirtualClock,
    direction: str = "auto",
    lock_hold_ms: float = 0.0,
) -> dict[str, int]:
    """Degraded baseline: opposite course/learner lock order causes 40P01 deadlocks."""
    if not pairs:
        return {"synced_pairs": 0, "courses_locked": 0, "learners_locked": 0}

    raw_pairs = list(dict.fromkeys((str(c), str(lr)) for c, lr in pairs))
    course_ids = list(dict.fromkeys(c for c, _ in raw_pairs))
    learner_ids = list(dict.fromkeys(lr for _, lr in raw_pairs))
    now = clock.now()

    if direction == "auto":
        parity = sum(ord(ch) for ch in raw_pairs[0][1]) % 2
        effective_dir = "learner_first" if parity == 1 else "course_first"
    else:
        effective_dir = direction

    with db.cursor(commit=True) as cur:
        if effective_dir == "learner_first":
            for lid in learner_ids:
                cur.execute(
                    "SELECT learner_id FROM learners WHERE learner_id = %s FOR UPDATE", (lid,)
                )
            if lock_hold_ms > 0.0:
                time.sleep(lock_hold_ms / 1000.0)
            for cid in course_ids:
                cur.execute("SELECT course_id FROM courses WHERE course_id = %s FOR UPDATE", (cid,))
        else:
            for cid in course_ids:
                cur.execute("SELECT course_id FROM courses WHERE course_id = %s FOR UPDATE", (cid,))
            if lock_hold_ms > 0.0:
                time.sleep(lock_hold_ms / 1000.0)
            for lid in learner_ids:
                cur.execute(
                    "SELECT learner_id FROM learners WHERE learner_id = %s FOR UPDATE", (lid,)
                )

        _refresh_rollup_sql(cur, raw_pairs, course_ids, learner_ids, now)

    return {
        "synced_pairs": len(raw_pairs),
        "courses_locked": len(course_ids),
        "learners_locked": len(learner_ids),
    }


def sync_gradebook_entry(
    db: DatabaseClient,
    course_id: str,
    learner_id: str,
    clock: VirtualClock,
    direction: str = "auto",
    lock_hold_ms: float = 0.0,
) -> dict[str, int]:
    """Synchronize a single (course_id, learner_id) gradebook rollup."""
    return sync_gradebook_batch(
        db,
        [(course_id, learner_id)],
        clock,
        direction=direction,
        lock_hold_ms=lock_hold_ms,
    )
