#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Checkpoint M3 verifier: applies m3.patch and checks M1-M3 invariants plus M4 boundary.

set -euo pipefail

PROJECT="${COMPOSE_PROJECT_NAME:-ch16996}"
docker compose -p "${PROJECT}" up -d --wait db >/dev/null
docker compose -p "${PROJECT}" run --rm -T grader bash -c '
set -euo pipefail
WORK=/tmp/ckpt_m3
rm -rf "${WORK}" && mkdir -p "${WORK}"
cp -r /workspace/environment "${WORK}/environment"
cd "${WORK}"
patch -p1 --forward --batch < /checkpoints/m3/m3.patch >/dev/null
export HARBOR_ENV_DIR="${WORK}/environment"
export PYTHONPATH="${WORK}/environment"
pytest -q -o cache_dir=/tmp/pytest_cache /tests/test_outputs.py -k "test_m1_ or test_m2_ or test_m3_"
python3 - <<PY
from app.clock import VirtualClock
from app.db import DatabaseClient
from app.reconcile_service import reconcile_recovery

db = DatabaseClient()
try:
    try:
        reconcile_recovery(db, VirtualClock())
        raise SystemExit("M3 checkpoint unexpectedly implemented M4 reconcile_recovery")
    except NotImplementedError:
        pass
finally:
    db.close()
print("M3 boundary check OK: canonical locks verified, M4 reconcile still pending")
PY
'
