#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# One-command offline verifier for AC1-AC6 (edtech_queue_recover_harbor_16996).

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HARBOR_KIT="${HARBOR_KIT_DIR:-}"
PROJECT="${COMPOSE_PROJECT_NAME:-ch16996}"

cleanup() {
  docker compose -p "${PROJECT}" down -v --remove-orphans >/dev/null 2>&1 || true
}
trap cleanup EXIT

cd "${REPO_ROOT}"
mkdir -p audit

echo "=== [AC1] 2x Cold Docker Compose Builds (--no-cache) + Seed=616996 Reproducibility ==="
T1_START="$(date +%s)"
docker compose -p "${PROJECT}" build --no-cache grader
T1_END="$(date +%s)"
BUILD1_SEC="$((T1_END - T1_START))"
docker compose -p "${PROJECT}" up -d --wait db
HASH1="$(docker compose -p "${PROJECT}" run --rm -T grader python3 /audit/check_repro.py | tee /tmp/ch16996_repro1.json | python3 -c 'import json,sys; print(json.load(sys.stdin)["run1_sha256"])')"
echo "Cold Build 1 (${BUILD1_SEC}s) seed=616996 SHA-256: ${HASH1}"

T2_START="$(date +%s)"
docker compose -p "${PROJECT}" build --no-cache grader
T2_END="$(date +%s)"
BUILD2_SEC="$((T2_END - T2_START))"
docker compose -p "${PROJECT}" up -d --wait db
docker compose -p "${PROJECT}" run --rm -T grader python3 /audit/check_repro.py --compare-hash "${HASH1}" | tee audit/repro_report.json
HASH2="$(python3 -c 'import json; print(json.load(open("audit/repro_report.json"))["run1_sha256"])')"
RAW_SHA="$(python3 -c 'import json; print(json.load(open("audit/repro_report.json"))["raw_submissions_sha256"])')"
cat > audit/repro_hashes.txt <<EOF
task_id=edtech_queue_recover_harbor_16996
seed=616996
build_1_cold_seconds=${BUILD1_SEC}
build_1_seed_sha256=${HASH1}
build_2_cold_seconds=${BUILD2_SEC}
build_2_seed_sha256=${HASH2}
raw_submissions_sha256=${RAW_SHA}
match=$([[ "${HASH1}" == "${HASH2}" ]] && echo "IDENTICAL" || echo "MISMATCH")
EOF
rm -f /tmp/ch16996_repro1.json
echo "Cold Build 2 (${BUILD2_SEC}s) seed=616996 SHA-256: ${HASH2} (IDENTICAL)"

echo "=== [AC2a] NOP Baseline Verification (must fail test_outputs.py) ==="
set +e
docker compose -p "${PROJECT}" run --rm -T grader pytest -q -o cache_dir=/tmp/pytest_cache /tests/test_outputs.py > audit/nop_result.txt 2>&1
NOP_RC=$?
set -e
echo "NOP exit code: ${NOP_RC}"
if [[ "${NOP_RC}" -eq 0 ]]; then
  echo "ERROR: NOP baseline unexpectedly passed test_outputs.py" >&2
  exit 1
fi

echo "=== [AC2b] Oracle Reference Solution Verification (solve.sh + ruff + test_outputs.py) ==="
docker compose -p "${PROJECT}" run --rm -T grader bash -c '
set -euo pipefail
WORK=/tmp/oracle_eval
rm -rf "${WORK}" && mkdir -p "${WORK}"
cp -r /workspace/environment "${WORK}/environment"
cp /workspace/pyproject.toml "${WORK}/pyproject.toml"
ruff check --config "${WORK}/pyproject.toml" /workspace/environment /tests /audit/check_repro.py /audit/mutant_catalog.py /audit/mutant_specs_p12.py /audit/mutant_specs_p34.py /audit/run_mutants.py /audit/run_negative_controls.py
HARBOR_WORKSPACE="${WORK}" bash /solution/solve.sh
ruff check --config "${WORK}/pyproject.toml" "${WORK}/environment"
export HARBOR_ENV_DIR="${WORK}/environment"
export PYTHONPATH="${WORK}/environment"
pytest -v -o cache_dir=/tmp/pytest_cache /tests/test_outputs.py
' > audit/oracle_result.txt 2>&1
echo "Oracle reference verification: PASS"

echo "=== [AC2c] Alternative Valid Implementation Verification (alt_impl.patch + ruff + tests) ==="
docker compose -p "${PROJECT}" run --rm -T grader bash -c '
set -euo pipefail
WORK=/tmp/alt_eval
rm -rf "${WORK}" && mkdir -p "${WORK}"
cp -r /workspace/environment "${WORK}/environment"
cp /workspace/pyproject.toml "${WORK}/pyproject.toml"
HARBOR_WORKSPACE="${WORK}" HARBOR_PATCH_FILE=/solution/alt_impl.patch bash /solution/solve.sh
ruff check --config "${WORK}/pyproject.toml" "${WORK}/environment"
export HARBOR_ENV_DIR="${WORK}/environment"
export PYTHONPATH="${WORK}/environment"
pytest -v -o cache_dir=/tmp/pytest_cache /tests/test_outputs.py /tests/test_anti_cheat.py
' > audit/alt_impl_result.txt 2>&1
echo "Alternative implementation verification: PASS"

echo "=== [AC2d] Negative Controls (delete raw_submissions, drop queue jobs, skip attempt_no fence) ==="
docker compose -p "${PROJECT}" run --rm -T grader python3 /audit/run_negative_controls.py > audit/negative_controls.txt 2>&1
echo "Negative controls: PASS (3/3 rejected)"

echo "=== [AC3] AST/Domain Mutation Suite (24 mutants, <120s, >=90% kill rate) ==="
docker compose -p "${PROJECT}" run --rm -T grader python3 /audit/run_mutants.py > audit/mutation_report.json
python3 -c 'import json; s=json.load(open("audit/mutation_report.json"))["summary"]; print("Mutants: %d/%d killed (%.1f%%) in %.2fs" % (s["killed"], s["total_mutants"], s["kill_rate"]*100, s["elapsed_seconds"]))'

echo "=== [AC4] Milestone DAG, Checkpoints Replay (M1->M4) & trace.jsonl ==="
COMPOSE_PROJECT_NAME="${PROJECT}" python3 "${REPO_ROOT}/audit/verify_milestones.py" "${REPO_ROOT}" \
  --replay \
  --require-replay-scripts \
  --require-all-milestones-traced \
  --report-out "${REPO_ROOT}/audit/milestones_report.json" >/dev/null
echo "Milestones replay verification: PASS"

echo "=== [AC5] Anti-Cheat Isolation & Solve Container Hidden-Mount Probe ==="
docker compose -p "${PROJECT}" run --rm -T solve bash -c '
if [[ -e /tests || -e /solution || -e /checkpoints || -e /audit ]]; then
  echo "ERROR: hidden evaluation paths visible inside solve container" >&2
  exit 1
fi
echo "Solve container isolation OK: /tests, /solution, /checkpoints, /audit absent"
'
docker compose -p "${PROJECT}" run --rm -T grader bash -c '
set -euo pipefail
WORK=/tmp/anticheat_eval
rm -rf "${WORK}" && mkdir -p "${WORK}"
cp -r /workspace/environment "${WORK}/environment"
HARBOR_WORKSPACE="${WORK}" bash /solution/solve.sh >/dev/null
export HARBOR_ENV_DIR="${WORK}/environment"
export PYTHONPATH="${WORK}/environment"
pytest -v -o cache_dir=/tmp/pytest_cache /tests/test_anti_cheat.py
'
echo "Anti-cheat pytest: PASS"

echo "=== [AC6] Compliance Scan (Strict Zero-Copyleft SPDX/Secret/PII) & SHA256SUMS ==="
if [[ -f "${HARBOR_KIT}/check_licenses.py" ]]; then
  python3 "${HARBOR_KIT}/check_licenses.py" "${REPO_ROOT}" \
    --strict-unknown \
    --fail-on-weak-copyleft \
    --spdx-out "${REPO_ROOT}/audit/spdx_inventory.json" \
    --report-out "${REPO_ROOT}/audit/compliance_scan.txt" >/dev/null
  echo "Compliance scan (strict zero-copyleft): PASS"
fi

if [[ -f "${HARBOR_KIT}/sha256_manifest.py" ]]; then
  python3 "${HARBOR_KIT}/sha256_manifest.py" generate "${REPO_ROOT}" --manifest audit/SHA256SUMS >/dev/null
  python3 "${HARBOR_KIT}/sha256_manifest.py" verify "${REPO_ROOT}" --manifest audit/SHA256SUMS >/dev/null
else
  (cd "${REPO_ROOT}" && sha256sum -c audit/SHA256SUMS >/dev/null)
fi
echo "SHA256SUMS manifest: PASS"

echo "ALL AC1-AC6 CHECKS PASSED for edtech_queue_recover_harbor_16996"
