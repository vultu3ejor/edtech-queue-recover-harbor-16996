#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Checkpoint M4 verifier: applies full m4.patch and runs complete test_outputs.py suite.

set -euo pipefail

PROJECT="${COMPOSE_PROJECT_NAME:-ch16996}"
docker compose -p "${PROJECT}" up -d --wait db >/dev/null
docker compose -p "${PROJECT}" run --rm -T grader bash -c '
set -euo pipefail
WORK=/tmp/ckpt_m4
rm -rf "${WORK}" && mkdir -p "${WORK}"
cp -r /workspace/environment "${WORK}/environment"
cd "${WORK}"
patch -p1 --forward --batch < /checkpoints/m4/m4.patch >/dev/null
export HARBOR_ENV_DIR="${WORK}/environment"
export PYTHONPATH="${WORK}/environment"
pytest -q -o cache_dir=/tmp/pytest_cache /tests/test_outputs.py
'
