# SPDX-License-Identifier: MIT
"""FastAPI HTTP entrypoint for the offline EdTech grading-queue recovery service."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pg8000.dbapi
from fastapi import FastAPI, HTTPException

from app.clock import VirtualClock
from app.config import load_config
from app.db import DatabaseClient, extract_pg_sqlstate
from app.gradebook_sync import sync_gradebook_batch
from app.lease_manager import get_queue_status
from app.models import (
    DrainRequest,
    DrainResponse,
    GradebookSyncRequest,
    GradebookSyncResponse,
    QueueStatusResponse,
    ReconcileResponse,
)
from app.queue_worker import drain_queue
from app.reconcile_service import compute_drift_report, reconcile_recovery


def create_app(
    database_url: str | None = None,
    clock: VirtualClock | None = None,
) -> FastAPI:
    """Build a FastAPI application backed by PostgreSQL 16 and VirtualClock."""
    cfg = load_config()
    db_url = database_url or cfg.database_url
    active_clock = clock or VirtualClock(cfg.clock_iso)

    @contextmanager
    def _request_db() -> Iterator[DatabaseClient]:
        client = DatabaseClient(database_url=db_url)
        try:
            yield client
        finally:
            client.close()

    api = FastAPI(title="EdTech Grading-Queue Recovery Service", version="1.0.0")
    api.state.clock = active_clock
    api.state.database_url = db_url

    @api.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "edtech-queue-recover"}

    @api.get("/api/v1/queue/status", response_model=QueueStatusResponse)
    def queue_status() -> QueueStatusResponse:
        with _request_db() as db:
            return QueueStatusResponse(**get_queue_status(db, active_clock))

    @api.post("/api/v1/queue/drain", response_model=DrainResponse)
    def queue_drain(req: DrainRequest) -> DrainResponse:
        with _request_db() as db:
            res = drain_queue(
                db,
                active_clock,
                worker_id=req.worker_id,
                batch_size=req.batch_size,
                max_rounds=req.max_rounds,
                lease_ttl_seconds=req.lease_ttl_seconds,
            )
            return DrainResponse(**res)

    @api.post("/api/v1/gradebook/sync", response_model=GradebookSyncResponse)
    def gradebook_sync(req: GradebookSyncRequest) -> GradebookSyncResponse:
        pairs = [(p.course_id, p.learner_id) for p in req.pairs]
        with _request_db() as db:
            try:
                res = sync_gradebook_batch(
                    db,
                    pairs,
                    active_clock,
                    direction=req.direction,
                    lock_hold_ms=req.lock_hold_ms,
                )
            except pg8000.dbapi.DatabaseError as exc:
                if extract_pg_sqlstate(exc) == "40P01":
                    raise HTTPException(
                        status_code=503,
                        detail="database_deadlock_40P01",
                    ) from exc
                raise
            return GradebookSyncResponse(**res)

    @api.post("/api/v1/recovery/reconcile", response_model=ReconcileResponse)
    def recovery_reconcile() -> ReconcileResponse:
        with _request_db() as db:
            try:
                res = reconcile_recovery(db, active_clock)
            except NotImplementedError as exc:
                raise HTTPException(status_code=501, detail=str(exc)) from exc
            return ReconcileResponse(**res)

    @api.get("/api/v1/recovery/audit")
    def recovery_audit() -> dict[str, Any]:
        with _request_db() as db:
            return {
                "queue": get_queue_status(db, active_clock),
                "reconciliation": compute_drift_report(db),
            }

    return api


app = create_app()
