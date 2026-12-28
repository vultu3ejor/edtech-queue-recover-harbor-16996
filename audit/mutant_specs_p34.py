# SPDX-License-Identifier: MIT
"""AST-verified domain mutants M14-M24 covering Pillar 3 (Locks) and Pillar 4 (Reconcile)."""

from __future__ import annotations

from mutant_catalog import MutantSpec

P34_MUTANTS: tuple[MutantSpec, ...] = (
    MutantSpec(
        mutant_id="M14",
        module="gradebook_sync",
        rel_path="app/gradebook_sync.py",
        ast_category="If",
        description="Re-introduce opposite learner_first lock order causing 40P01 deadlocks",
        old_snippet=(
            '        cur.execute(\n'
            '            f"SELECT course_id FROM courses WHERE course_id IN ({c_ph}) "\n'
            '            "ORDER BY course_id FOR UPDATE",\n'
            '            tuple(course_ids),\n'
            '        )\n'
            '        if lock_hold_ms > 0.0:\n'
            '            time.sleep(lock_hold_ms / 1000.0)\n'
            '        cur.execute(\n'
            '            f"SELECT learner_id FROM learners WHERE learner_id IN ({l_ph}) "\n'
            '            "ORDER BY learner_id FOR UPDATE",\n'
            '            tuple(learner_ids),\n'
            '        )'
        ),
        new_snippet=(
            '        if direction == "learner_first":\n'
            '            cur.execute(\n'
            '                f"SELECT learner_id FROM learners WHERE learner_id IN ({l_ph}) "\n'
            '                "ORDER BY learner_id FOR UPDATE",\n'
            '                tuple(learner_ids),\n'
            '            )\n'
            '            if lock_hold_ms > 0.0:\n'
            '                time.sleep(lock_hold_ms / 1000.0)\n'
            '            cur.execute(\n'
            '                f"SELECT course_id FROM courses WHERE course_id IN ({c_ph}) "\n'
            '                "ORDER BY course_id FOR UPDATE",\n'
            '                tuple(course_ids),\n'
            '            )\n'
            '        else:\n'
            '            cur.execute(\n'
            '                f"SELECT course_id FROM courses WHERE course_id IN ({c_ph}) "\n'
            '                "ORDER BY course_id FOR UPDATE",\n'
            '                tuple(course_ids),\n'
            '            )\n'
            '            if lock_hold_ms > 0.0:\n'
            '                time.sleep(lock_hold_ms / 1000.0)\n'
            '            cur.execute(\n'
            '                f"SELECT learner_id FROM learners WHERE learner_id IN ({l_ph}) "\n'
            '                "ORDER BY learner_id FOR UPDATE",\n'
            '                tuple(learner_ids),\n'
            '            )'
        ),
        pytest_expr="test_m3_canonical_locks",
    ),
    MutantSpec(
        mutant_id="M15",
        module="gradebook_sync",
        rel_path="app/gradebook_sync.py",
        ast_category="Compare",
        description="Use strict > instead of >= passing_score boundary in rollup passed_count",
        old_snippet=(
            '"COALESCE(SUM(CASE WHEN sub.net_score >= c.passing_score '
            'THEN 1 ELSE 0 END), 0), "'
        ),
        new_snippet=(
            '"COALESCE(SUM(CASE WHEN sub.net_score > c.passing_score '
            'THEN 1 ELSE 0 END), 0), "'
        ),
        pytest_expr="test_m3_rollup_accuracy",
    ),
    MutantSpec(
        mutant_id="M16",
        module="gradebook_sync",
        rel_path="app/gradebook_sync.py",
        ast_category="Call",
        description="Aggregate submission score via MAX instead of SUM hiding negative corrections",
        old_snippet='"  SELECT submission_id, SUM(score_delta) AS net_score "',
        new_snippet='"  SELECT submission_id, MAX(score_delta) AS net_score "',
        pytest_expr="test_m3_rollup_accuracy",
    ),
    MutantSpec(
        mutant_id="M17",
        module="gradebook_sync",
        rel_path="app/gradebook_sync.py",
        ast_category="BinOp",
        description="Zero out courses.graded_submissions during rollup refresh",
        old_snippet='"UPDATE courses SET graded_submissions = %s, passed_submissions = %s, "',
        new_snippet='"UPDATE courses SET graded_submissions = 0 * %s, passed_submissions = %s, "',
        pytest_expr="test_m3_rollup_accuracy",
    ),
    MutantSpec(
        mutant_id="M18",
        module="gradebook_sync",
        rel_path="app/gradebook_sync.py",
        ast_category="Subscript",
        description="Truncate batch rollup pair list to first element only",
        old_snippet="ordered_pairs = sorted({(str(c), str(lr)) for c, lr in pairs})",
        new_snippet="ordered_pairs = sorted({(str(c), str(lr)) for c, lr in pairs})[:1]",
        pytest_expr="test_m3_canonical_locks",
    ),
    MutantSpec(
        mutant_id="M19",
        module="reconcile_service",
        rel_path="app/reconcile_service.py",
        ast_category="BinOp",
        description="Invert append-only CORRECTION delta sign worsening duplicate grade drift",
        old_snippet="delta = round(final_score - net_score, 2)",
        new_snippet="delta = round(net_score - final_score, 2)",
        pytest_expr="test_m4_reconcile_small_scale",
    ),
    MutantSpec(
        mutant_id="M20",
        module="reconcile_service",
        rel_path="app/reconcile_service.py",
        ast_category="Compare",
        description="Raise drift threshold so duplicate grades never receive CORRECTION rows",
        old_snippet="if abs(delta) > 0.005:",
        new_snippet="if abs(delta) > 5000.0:",
        pytest_expr="test_m4_reconcile_small_scale",
    ),
    MutantSpec(
        mutant_id="M21",
        module="reconcile_service",
        rel_path="app/reconcile_service.py",
        ast_category="Constant",
        description="Write GRADE instead of CORRECTION entry_type for reversal rows",
        old_snippet=(
            "\"VALUES (%s, %s, %s, %s, 'CORRECTION', %s, %s, "
            "'duplicate_grade_reversal', \""
        ),
        new_snippet=(
            "\"VALUES (%s, %s, %s, %s, 'GRADE', %s, %s, "
            "'duplicate_grade_reversal', \""
        ),
        pytest_expr="test_m4_reconcile_small_scale",
    ),
    MutantSpec(
        mutant_id="M22",
        module="reconcile_service",
        rel_path="app/reconcile_service.py",
        ast_category="BinOp",
        description="Lower required_assessments threshold by 1 issuing spurious awards",
        old_snippet=(
            '            "WHERE a.award_id IS NULL "\n'
            '            "GROUP BY e.course_id, e.learner_id, '
            'c.required_assessments, c.passing_score "\n'
            '            "HAVING COUNT(s.submission_id) = c.required_assessments "\n'
            '            "   AND SUM(CASE WHEN s.net_score >= c.passing_score "\n'
            '            "                AND ABS(s.net_score - s.final_score) <= 0.005 "\n'
            '            "           THEN 1 ELSE 0 END) = c.required_assessments "'
        ),
        new_snippet=(
            '            "WHERE a.award_id IS NULL "\n'
            '            "GROUP BY e.course_id, e.learner_id, '
            'c.required_assessments, c.passing_score "\n'
            '            "HAVING COUNT(s.submission_id) >= c.required_assessments - 1 "\n'
            '            "   AND SUM(CASE WHEN s.net_score >= c.passing_score "\n'
            '            "                AND ABS(s.net_score - s.final_score) <= 0.005 "\n'
            '            "           THEN 1 ELSE 0 END) >= c.required_assessments - 1 "'
        ),
        pytest_expr="test_m4_reconcile_small_scale",
    ),
    MutantSpec(
        mutant_id="M23",
        module="reconcile_service",
        rel_path="app/reconcile_service.py",
        ast_category="Constant",
        description="Reset learners.completed_courses to 0 during award backfill",
        old_snippet='"SET completed_courses = COALESCE(a.cnt, 0), updated_at = %s "',
        new_snippet='"SET completed_courses = 0, updated_at = %s "',
        pytest_expr="test_m4_reconcile_small_scale",
    ),
    MutantSpec(
        mutant_id="M24",
        module="api",
        rel_path="app/api.py",
        ast_category="If",
        description="Disable SQLSTATE 40P01 -> HTTP 503 mapping on /api/v1/gradebook/sync",
        old_snippet='if extract_pg_sqlstate(exc) == "40P01":',
        new_snippet="if False:",
        pytest_expr="test_m3_rollup_accuracy",
    ),
)
