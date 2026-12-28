# SPDX-License-Identifier: MIT
"""AST-verified domain mutants M01-M13 covering Pillar 1 (DLQ) and Pillar 2 (Leases)."""

from __future__ import annotations

from mutant_catalog import MutantSpec

P12_MUTANTS: tuple[MutantSpec, ...] = (
    MutantSpec(
        mutant_id="M01",
        module="queue_worker",
        rel_path="app/queue_worker.py",
        ast_category="Call",
        description="Accept non-finite NaN/Infinity JSON constants in rubric parser",
        old_snippet="data = json.loads(payload_text, parse_constant=_reject_nonfinite)",
        new_snippet="data = json.loads(payload_text)",
        pytest_expr="test_m1_rubric_validator",
    ),
    MutantSpec(
        mutant_id="M02",
        module="queue_worker",
        rel_path="app/queue_worker.py",
        ast_category="Call",
        description="Allow unpaired UTF-16 surrogates via surrogatepass instead of strict UTF-8",
        old_snippet='value.encode("utf-8", errors="strict")',
        new_snippet='value.encode("utf-8", errors="surrogatepass")',
        pytest_expr="test_m1_rubric_validator",
    ),
    MutantSpec(
        mutant_id="M03",
        module="queue_worker",
        rel_path="app/queue_worker.py",
        ast_category="If",
        description="Bypass NUL byte rejection inside rubric UTF-8 check",
        old_snippet='if "\\x00" in value:',
        new_snippet="if False:",
        pytest_expr="test_m1_rubric_validator",
    ),
    MutantSpec(
        mutant_id="M04",
        module="queue_worker",
        rel_path="app/queue_worker.py",
        ast_category="If",
        description="Accept rubric weights whose sum deviates from 1.0",
        old_snippet="if abs(total_weight - 1.0) > 1e-3:",
        new_snippet="if False:",
        pytest_expr="test_m1_rubric_validator",
    ),
    MutantSpec(
        mutant_id="M05",
        module="queue_worker",
        rel_path="app/queue_worker.py",
        ast_category="Compare",
        description="Accept negative or >max earned rubric points",
        old_snippet="if ef < 0.0 or ef > mf:",
        new_snippet="if ef < -100.0 or ef > mf + 100.0:",
        pytest_expr="test_m1_rubric_validator",
    ),
    MutantSpec(
        mutant_id="M06",
        module="queue_worker",
        rel_path="app/queue_worker.py",
        ast_category="BinOp",
        description="Flatten exponential backoff to constant base delay",
        old_snippet="delay = float(base) * (2 ** (n - 1))",
        new_snippet="delay = float(base)",
        pytest_expr="test_m1_rubric_validator",
    ),
    MutantSpec(
        mutant_id="M07",
        module="queue_worker",
        rel_path="app/queue_worker.py",
        ast_category="Compare",
        description="Invert rowcount check in route_to_dlq so grading_dlq insert is skipped",
        old_snippet=(
            "if cur.rowcount != 1:\n"
            "            return False\n"
            "        cur.execute(\n"
            '            "INSERT INTO grading_dlq'
        ),
        new_snippet=(
            "if cur.rowcount == 1:\n"
            "            return False\n"
            "        cur.execute(\n"
            '            "INSERT INTO grading_dlq'
        ),
        pytest_expr="test_m1_dlq_small_scale",
    ),
    MutantSpec(
        mutant_id="M08",
        module="lease_manager",
        rel_path="app/lease_manager.py",
        ast_category="Constant",
        description="Break VirtualClock TTL predicate in reclaim_expired_leases",
        old_snippet=(
            '"WHERE status = \'CLAIMED\' AND lease_expires_at IS NOT NULL '
            'AND lease_expires_at <= %s",'
        ),
        new_snippet=(
            '"WHERE status = \'CLAIMED\' AND lease_expires_at IS NOT NULL '
            "AND lease_expires_at < '1970-01-01'::timestamptz AND %s IS NOT NULL\","
        ),
        pytest_expr="test_m2_zombie",
    ),
    MutantSpec(
        mutant_id="M09",
        module="lease_manager",
        rel_path="app/lease_manager.py",
        ast_category="Constant",
        description="Reset attempt_no to 0 during zombie lease reclamation",
        old_snippet='"SET status = \'PENDING\', leased_by = NULL, leased_at = NULL, "',
        new_snippet=(
            '"SET status = \'PENDING\', attempt_no = 0, '
            'leased_by = NULL, leased_at = NULL, "'
        ),
        pytest_expr="test_m2_zombie",
    ),
    MutantSpec(
        mutant_id="M10",
        module="lease_manager",
        rel_path="app/lease_manager.py",
        ast_category="Constant",
        description="Ignore VirtualClock next_attempt_at backoff gate on RETRYING jobs",
        old_snippet='"AND (j.next_attempt_at IS NULL OR j.next_attempt_at <= %s)) "',
        new_snippet='"AND (%s IS NOT NULL OR j.next_attempt_at IS NULL)) "',
        pytest_expr="test_m2_zombie",
    ),
    MutantSpec(
        mutant_id="M11",
        module="lease_manager",
        rel_path="app/lease_manager.py",
        ast_category="Constant",
        description="Bypass attempt_no monotonic fence in complete_job_fenced",
        old_snippet='"  AND attempt_no = %s "',
        new_snippet='"  AND (%s >= 0) "',
        pytest_expr="test_m2_concurrent",
    ),
    MutantSpec(
        mutant_id="M12",
        module="lease_manager",
        rel_path="app/lease_manager.py",
        ast_category="Constant",
        description="Bypass leased_by worker ownership check in complete_job_fenced",
        old_snippet='"  AND leased_by = %s",',
        new_snippet='"  AND (%s IS NOT NULL)",',
        pytest_expr="test_m2_concurrent",
    ),
    MutantSpec(
        mutant_id="M13",
        module="lease_manager",
        rel_path="app/lease_manager.py",
        ast_category="Constant",
        description="Pin attempt_no to 1 instead of monotonic increment in claim_batch",
        old_snippet='"SET status = \'CLAIMED\', attempt_no = attempt_no + 1, leased_by = %s, "',
        new_snippet='"SET status = \'CLAIMED\', attempt_no = 1, leased_by = %s, "',
        pytest_expr="test_m2_concurrent",
    ),
)
