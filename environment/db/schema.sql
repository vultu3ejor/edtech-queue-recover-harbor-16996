-- SPDX-License-Identifier: MIT
-- PostgreSQL 16 schema for EdTech Grading-Queue and Credential Recovery (16996).

CREATE TABLE IF NOT EXISTS courses (
    course_id TEXT PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    passing_score NUMERIC(5, 2) NOT NULL DEFAULT 70.00,
    required_assessments INTEGER NOT NULL DEFAULT 5,
    graded_submissions INTEGER NOT NULL DEFAULT 0,
    passed_submissions INTEGER NOT NULL DEFAULT 0,
    avg_score NUMERIC(6, 2) NOT NULL DEFAULT 0.00,
    updated_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS learners (
    learner_id TEXT PRIMARY KEY,
    handle TEXT NOT NULL UNIQUE,
    email TEXT NOT NULL UNIQUE,
    graded_submissions INTEGER NOT NULL DEFAULT 0,
    completed_courses INTEGER NOT NULL DEFAULT 0,
    avg_score NUMERIC(6, 2) NOT NULL DEFAULT 0.00,
    updated_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS enrollments (
    course_id TEXT NOT NULL REFERENCES courses(course_id),
    learner_id TEXT NOT NULL REFERENCES learners(learner_id),
    enrolled_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (course_id, learner_id)
);

CREATE TABLE IF NOT EXISTS raw_submissions (
    submission_id TEXT PRIMARY KEY,
    course_id TEXT NOT NULL REFERENCES courses(course_id),
    learner_id TEXT NOT NULL REFERENCES learners(learner_id),
    assessment_no INTEGER NOT NULL,
    payload_text TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL,
    submitted_at TIMESTAMPTZ NOT NULL,
    UNIQUE (course_id, learner_id, assessment_no)
);

CREATE TABLE IF NOT EXISTS grading_jobs (
    job_id TEXT PRIMARY KEY,
    submission_id TEXT NOT NULL UNIQUE REFERENCES raw_submissions(submission_id),
    course_id TEXT NOT NULL REFERENCES courses(course_id),
    learner_id TEXT NOT NULL REFERENCES learners(learner_id),
    status TEXT NOT NULL CHECK (
        status IN ('PENDING', 'CLAIMED', 'RETRYING', 'COMPLETED', 'DEAD_LETTERED')
    ),
    attempt_no INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    leased_by TEXT,
    leased_at TIMESTAMPTZ,
    lease_expires_at TIMESTAMPTZ,
    next_attempt_at TIMESTAMPTZ,
    last_error TEXT,
    final_score NUMERIC(6, 2),
    passed BOOLEAN,
    completed_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_grading_jobs_status_next
    ON grading_jobs (status, next_attempt_at, job_id);

CREATE INDEX IF NOT EXISTS idx_grading_jobs_claimed_exp
    ON grading_jobs (status, lease_expires_at)
    WHERE status = 'CLAIMED';

CREATE TABLE IF NOT EXISTS grading_dlq (
    dlq_id BIGSERIAL PRIMARY KEY,
    job_id TEXT NOT NULL UNIQUE REFERENCES grading_jobs(job_id),
    submission_id TEXT NOT NULL UNIQUE REFERENCES raw_submissions(submission_id),
    course_id TEXT NOT NULL REFERENCES courses(course_id),
    learner_id TEXT NOT NULL REFERENCES learners(learner_id),
    error_code TEXT NOT NULL,
    error_detail TEXT NOT NULL,
    attempt_no INTEGER NOT NULL,
    backoff_seconds NUMERIC(8, 2) NOT NULL DEFAULT 0.00,
    payload_sha256 TEXT NOT NULL,
    dead_lettered_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS grade_ledger (
    ledger_id BIGSERIAL PRIMARY KEY,
    submission_id TEXT NOT NULL REFERENCES raw_submissions(submission_id),
    course_id TEXT NOT NULL REFERENCES courses(course_id),
    learner_id TEXT NOT NULL REFERENCES learners(learner_id),
    attempt_no INTEGER NOT NULL,
    entry_type TEXT NOT NULL CHECK (entry_type IN ('GRADE', 'CORRECTION')),
    score_delta NUMERIC(8, 2) NOT NULL,
    passed BOOLEAN NOT NULL,
    reason TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    recorded_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_grade_ledger_sub
    ON grade_ledger (submission_id, ledger_id);

CREATE INDEX IF NOT EXISTS idx_grade_ledger_cl
    ON grade_ledger (course_id, learner_id);

CREATE TABLE IF NOT EXISTS gradebook_rollups (
    course_id TEXT NOT NULL REFERENCES courses(course_id),
    learner_id TEXT NOT NULL REFERENCES learners(learner_id),
    graded_count INTEGER NOT NULL DEFAULT 0,
    passed_count INTEGER NOT NULL DEFAULT 0,
    total_score NUMERIC(10, 2) NOT NULL DEFAULT 0.00,
    avg_score NUMERIC(6, 2) NOT NULL DEFAULT 0.00,
    eligible_for_award BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (course_id, learner_id)
);

CREATE TABLE IF NOT EXISTS completion_awards (
    award_id BIGSERIAL PRIMARY KEY,
    course_id TEXT NOT NULL REFERENCES courses(course_id),
    learner_id TEXT NOT NULL REFERENCES learners(learner_id),
    award_code TEXT NOT NULL UNIQUE,
    avg_score NUMERIC(6, 2) NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    issued_at TIMESTAMPTZ NOT NULL,
    UNIQUE (course_id, learner_id)
);
