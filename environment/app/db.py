# SPDX-License-Identifier: MIT
"""PostgreSQL 16 database client built on pure-Python BSD-3-Clause pg8000."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pg8000.dbapi

from app.config import DEFAULT_DATABASE_URL, SCHEMA_PATH


def parse_database_url(url: str) -> dict[str, Any]:
    """Parse PostgreSQL DSN into pg8000 connection kwargs."""
    cleaned = url.replace("postgresql+pg8000://", "postgresql://").replace(
        "postgresql+psycopg://", "postgresql://"
    )
    parsed = urlparse(cleaned)
    return {
        "user": parsed.username or "edtech_user",
        "password": parsed.password or "edtech_offline_dev",
        "host": parsed.hostname or "db",
        "port": parsed.port or 5432,
        "database": (parsed.path or "/edtech_recover_lab").lstrip("/"),
    }


def _split_sql_statements(sql_text: str) -> list[str]:
    """Split schema SQL into executable statements stripping comment lines."""
    lines = [
        line for line in sql_text.splitlines() if line.strip() and not line.strip().startswith("--")
    ]
    joined = "\n".join(lines)
    return [stmt.strip() for stmt in joined.split(";") if stmt.strip()]


def extract_pg_sqlstate(exc: BaseException) -> str | None:
    """Extract a PostgreSQL SQLSTATE code (such as 40P01) from pg8000 exceptions."""
    for arg in getattr(exc, "args", ()):
        if isinstance(arg, dict) and "C" in arg:
            return str(arg["C"])
    text = str(exc)
    if "40P01" in text or "deadlock detected" in text.lower():
        return "40P01"
    return None


class DatabaseClient:
    """Thin persistent-connection PostgreSQL 16 client for the EdTech recovery service."""

    def __init__(self, database_url: str | None = None) -> None:
        self.database_url = database_url or os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)
        self._conn_params = parse_database_url(self.database_url)
        self._conn: pg8000.dbapi.Connection | None = None

    def _ensure_connection(self) -> pg8000.dbapi.Connection:
        if self._conn is None:
            self._conn = pg8000.dbapi.connect(**self._conn_params)
            self._conn.autocommit = False
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            finally:
                self._conn = None

    @contextmanager
    def cursor(self, commit: bool = False) -> Iterator[pg8000.dbapi.Cursor]:
        conn = self._ensure_connection()
        cur = conn.cursor()
        try:
            yield cur
            if commit:
                conn.commit()
        except Exception:
            try:
                conn.rollback()
            except Exception:
                self.close()
            raise
        finally:
            cur.close()

    def init_schema(self, schema_path: Path | None = None) -> None:
        if schema_path is None:
            with self.cursor(commit=False) as cur:
                cur.execute("SELECT to_regclass('public.completion_awards')")
                if cur.fetchone()[0] is not None:
                    return
        path = schema_path or SCHEMA_PATH
        statements = _split_sql_statements(path.read_text(encoding="utf-8"))
        with self.cursor(commit=True) as cur:
            for stmt in statements:
                cur.execute(stmt)

    def reset_tables(self) -> None:
        with self.cursor(commit=True) as cur:
            cur.execute(
                "TRUNCATE TABLE completion_awards, gradebook_rollups, grade_ledger, "
                "grading_dlq, grading_jobs, raw_submissions, enrollments, learners, courses "
                "RESTART IDENTITY CASCADE"
            )


def compute_raw_submissions_sha256(db: DatabaseClient) -> str:
    """Compute a deterministic SHA-256 over the immutable raw_submissions table."""
    hasher = hashlib.sha256()
    with db.cursor(commit=False) as cur:
        cur.execute(
            "SELECT submission_id, course_id, learner_id, assessment_no, "
            "payload_text, payload_sha256, submitted_at "
            "FROM raw_submissions ORDER BY submission_id"
        )
        for row in cur.fetchall():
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
    return hasher.hexdigest()
