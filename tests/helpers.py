# SPDX-License-Identifier: MIT
"""Pure-stdlib ASGI caller and independent SQL audit helpers for tests."""

from __future__ import annotations

import asyncio
import hashlib
import json
from typing import Any

from app.db import DatabaseClient


def asgi_request(
    app: Any,
    method: str,
    path: str,
    *,
    json_body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    """Invoke a FastAPI/Starlette ASGI app directly without third-party HTTP clients."""
    body_bytes = json.dumps(json_body).encode("utf-8") if json_body is not None else b""
    req_headers: list[tuple[bytes, bytes]] = []
    if json_body is not None:
        req_headers.append((b"content-type", b"application/json"))
    for key, val in (headers or {}).items():
        req_headers.append((key.lower().encode("latin-1"), val.encode("latin-1")))

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method.upper(),
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": req_headers,
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
    }

    sent_body = False
    status_code = 500
    resp_headers: dict[str, str] = {}
    chunks: list[bytes] = []

    async def receive() -> dict[str, Any]:
        nonlocal sent_body
        if not sent_body:
            sent_body = True
            return {"type": "http.request", "body": body_bytes, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = int(message["status"])
            for k, v in message.get("headers", []):
                resp_headers[k.decode("latin-1").lower()] = v.decode("latin-1")
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    asyncio.run(app(scope, receive, send))
    return status_code, resp_headers, b"".join(chunks)


def independent_raw_submissions_digest(db: DatabaseClient) -> tuple[int, str]:
    """Independently hash every row of raw_submissions ordered by submission_id."""
    hasher = hashlib.sha256()
    with db.cursor(commit=False) as cur:
        cur.execute(
            "SELECT submission_id, course_id, learner_id, assessment_no, "
            "payload_text, payload_sha256, submitted_at "
            "FROM raw_submissions ORDER BY submission_id"
        )
        rows = cur.fetchall()
        for row in rows:
            rec = [
                str(row[0]),
                str(row[1]),
                str(row[2]),
                int(row[3]),
                str(row[4]),
                str(row[5]),
                row[6].isoformat() if hasattr(row[6], "isoformat") else str(row[6]),
            ]
            hasher.update((json.dumps(rec, separators=(",", ":")) + "\n").encode("utf-8"))
    return len(rows), hasher.hexdigest()


def independent_audit_metrics(db: DatabaseClient) -> dict[str, int]:
    """Independently verify PostgreSQL ground truth across jobs, DLQ, ledger, rollups, awards."""
    with db.cursor(commit=False) as cur:
        cur.execute("SELECT status, COUNT(*) FROM grading_jobs GROUP BY status")
        st_map = {str(s): int(c) for s, c in cur.fetchall()}

        cur.execute("SELECT COUNT(*) FROM grading_dlq")
        dlq_count = int(cur.fetchone()[0])

        cur.execute("SELECT COUNT(*) FROM grade_ledger WHERE entry_type = 'CORRECTION'")
        correction_count = int(cur.fetchone()[0])

        cur.execute("SELECT COUNT(*) FROM grade_ledger")
        ledger_total = int(cur.fetchone()[0])

        cur.execute(
            "SELECT COUNT(*) FROM ("
            "  SELECT j.submission_id FROM grading_jobs j "
            "  LEFT JOIN grade_ledger l ON l.submission_id = j.submission_id "
            "  WHERE j.status = 'COMPLETED' "
            "  GROUP BY j.submission_id, j.final_score "
            "  HAVING ABS(COALESCE(SUM(l.score_delta), 0.0) - j.final_score) > 0.005"
            ") bad"
        )
        grade_drift = int(cur.fetchone()[0])

        cur.execute(
            "WITH sub_net AS ("
            "  SELECT j.submission_id, j.course_id, j.learner_id, j.final_score, "
            "         COALESCE(SUM(l.score_delta), 0.0) AS net_s "
            "  FROM grading_jobs j "
            "  LEFT JOIN grade_ledger l ON l.submission_id = j.submission_id "
            "  WHERE j.status = 'COMPLETED' "
            "  GROUP BY j.submission_id, j.course_id, j.learner_id, j.final_score"
            "), elig AS ("
            "  SELECT e.course_id, e.learner_id "
            "  FROM enrollments e JOIN courses c ON c.course_id = e.course_id "
            "  JOIN sub_net s ON s.course_id = e.course_id AND s.learner_id = e.learner_id "
            "  GROUP BY e.course_id, e.learner_id, c.required_assessments, c.passing_score "
            "  HAVING COUNT(s.submission_id) = c.required_assessments "
            "     AND SUM(CASE WHEN s.net_s >= c.passing_score "
            "                  AND ABS(s.net_s - s.final_score) <= 0.005 THEN 1 ELSE 0 END) "
            "         = c.required_assessments"
            ") "
            "SELECT "
            "  (SELECT COUNT(*) FROM elig), "
            "  (SELECT COUNT(*) FROM completion_awards), "
            "  (SELECT COUNT(*) FROM elig el LEFT JOIN completion_awards a "
            "     ON a.course_id = el.course_id AND a.learner_id = el.learner_id "
            "     WHERE a.award_id IS NULL), "
            "  (SELECT COUNT(*) FROM completion_awards a LEFT JOIN elig el "
            "     ON el.course_id = a.course_id AND el.learner_id = a.learner_id "
            "     WHERE el.course_id IS NULL)"
        )
        elig_n, award_n, miss_a, spur_a = (int(x) for x in cur.fetchone())

        cur.execute(
            "SELECT COUNT(*) FROM learners l "
            "LEFT JOIN ("
            "  SELECT learner_id, COUNT(*) AS cnt FROM completion_awards GROUP BY learner_id"
            ") a ON a.learner_id = l.learner_id "
            "WHERE l.completed_courses <> COALESCE(a.cnt, 0)"
        )
        learner_award_drift = int(cur.fetchone()[0])

    return {
        "completed": st_map.get("COMPLETED", 0),
        "dead_lettered": st_map.get("DEAD_LETTERED", 0),
        "lag": st_map.get("PENDING", 0) + st_map.get("CLAIMED", 0) + st_map.get("RETRYING", 0),
        "dlq_count": dlq_count,
        "correction_count": correction_count,
        "ledger_total": ledger_total,
        "grade_drift": grade_drift,
        "eligible_awards": elig_n,
        "award_count": award_n,
        "missing_awards": miss_a,
        "spurious_awards": spur_a,
        "learner_award_drift": learner_award_drift,
    }
