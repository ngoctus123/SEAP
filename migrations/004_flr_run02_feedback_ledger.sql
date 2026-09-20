-- =============================================================================
-- Migration 004: FLR-RUN02 Feedback Ledger & Error Taxonomy
--
-- Introduces:
-- 1. feedback_events: Immutable raw human feedback captured atomically with ReviewDecision.
-- 2. feedback_annotations: Append-only error classification revisions with optimistic concurrency.
--
-- Security & Invariants:
-- - Strict tenant isolation via (tenant_id, ...) composite foreign keys.
-- - Row-Level Security (RLS) enabled and enforced with tenant_isolation_policy.
-- - Append-only immutability: seap_app_role has strictly SELECT, INSERT. UPDATE/DELETE revoked.
-- =============================================================================

-- 1. Feedback Events Table (Workstream A & B)
CREATE TABLE IF NOT EXISTS feedback_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    submission_id UUID NOT NULL,
    run_id UUID NOT NULL,
    proposal_id UUID NOT NULL,
    review_decision_id UUID NOT NULL,
    criterion_id UUID NOT NULL,
    rubric_revision_id UUID NOT NULL,
    review_action VARCHAR(32) NOT NULL,
    ai_value NUMERIC(5,2) NULL,
    human_value NUMERIC(5,2) NULL,
    ai_confidence NUMERIC(3,2) NULL,
    model_revision VARCHAR(100) NOT NULL,
    prompt_revision VARCHAR(100) NULL,
    input_revision VARCHAR(100) NOT NULL DEFAULT 'v1',
    proposal_revision INTEGER NOT NULL DEFAULT 1,
    decision_revision INTEGER NOT NULL,
    config_hash CHAR(64) NOT NULL,
    trace_id VARCHAR(128) NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    -- Multi-tenant composite foreign keys
    CONSTRAINT fk_feedback_events_tenant_decision FOREIGN KEY (tenant_id, review_decision_id)
        REFERENCES review_decisions(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_feedback_events_tenant_proposal FOREIGN KEY (tenant_id, proposal_id, run_id, criterion_id, rubric_revision_id)
        REFERENCES score_proposals(tenant_id, id, run_id, criterion_id, rubric_revision_id) ON DELETE RESTRICT,
    CONSTRAINT fk_feedback_events_tenant_submission FOREIGN KEY (tenant_id, submission_id)
        REFERENCES submissions(tenant_id, id) ON DELETE RESTRICT,

    -- Invariants: exactly one feedback event per review decision
    CONSTRAINT uq_feedback_events_tenant_id UNIQUE (tenant_id, id),
    CONSTRAINT uq_feedback_events_tenant_decision UNIQUE (tenant_id, review_decision_id),

    -- Value & Action check constraints
    CONSTRAINT chk_feedback_events_action CHECK (review_action IN ('ACCEPT', 'REJECT', 'OVERRIDE')),
    CONSTRAINT chk_feedback_events_confidence CHECK (ai_confidence IS NULL OR (ai_confidence >= 0.0 AND ai_confidence <= 1.0)),
    CONSTRAINT chk_feedback_events_accept CHECK (
        review_action != 'ACCEPT' OR (
            (ai_value IS NULL AND human_value IS NULL) OR
            (ai_value IS NOT NULL AND human_value IS NOT NULL AND ai_value = human_value)
        )
    ),
    CONSTRAINT chk_feedback_events_reject CHECK (
        review_action != 'REJECT' OR (human_value IS NULL)
    ),
    CONSTRAINT chk_feedback_events_override CHECK (
        review_action != 'OVERRIDE' OR (human_value IS NOT NULL)
    )
);

CREATE INDEX IF NOT EXISTS idx_feedback_events_tenant_proposal ON feedback_events (tenant_id, proposal_id);
CREATE INDEX IF NOT EXISTS idx_feedback_events_tenant_run ON feedback_events (tenant_id, run_id);
CREATE INDEX IF NOT EXISTS idx_feedback_events_tenant_created ON feedback_events (tenant_id, created_at DESC);

-- 2. Feedback Annotations Table (Workstream C & D)
CREATE TABLE IF NOT EXISTS feedback_annotations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    feedback_event_id UUID NOT NULL,
    expected_revision INTEGER NOT NULL,
    annotation_revision INTEGER NOT NULL,
    stage VARCHAR(32) NULL,
    error_type VARCHAR(32) NULL,
    reason_code VARCHAR(64) NULL,
    reviewer_comment TEXT NULL,
    verification_status VARCHAR(32) NOT NULL,
    actor_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    -- Multi-tenant composite foreign keys
    CONSTRAINT fk_feedback_annotations_tenant_event FOREIGN KEY (tenant_id, feedback_event_id)
        REFERENCES feedback_events(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_feedback_annotations_tenant_actor FOREIGN KEY (tenant_id, actor_id)
        REFERENCES users(tenant_id, id) ON DELETE RESTRICT,

    -- Invariants & Optimistic Concurrency
    CONSTRAINT uq_feedback_annotations_tenant_id UNIQUE (tenant_id, id),
    CONSTRAINT uq_feedback_annotations_tenant_event_rev UNIQUE (tenant_id, feedback_event_id, annotation_revision),
    CONSTRAINT chk_feedback_annotations_expected_rev CHECK (expected_revision >= 0),
    CONSTRAINT chk_feedback_annotations_revision CHECK (annotation_revision = expected_revision + 1),

    -- Canonical Taxonomies
    CONSTRAINT chk_feedback_annotations_stage CHECK (
        stage IS NULL OR stage IN (
            'AUDIO_QA', 'ASR', 'ALIGNMENT', 'EVIDENCE', 'RETRIEVAL',
            'RUBRIC_CONTEXT', 'SCORING', 'CONFIDENCE', 'SYSTEM', 'UNKNOWN'
        )
    ),
    CONSTRAINT chk_feedback_annotations_error_type CHECK (
        error_type IS NULL OR error_type IN (
            'FALSE_POSITIVE', 'FALSE_NEGATIVE', 'WRONG_VALUE', 'WRONG_SPAN',
            'WRONG_CRITERION', 'MISSING_CONTEXT', 'STALE_CONTEXT',
            'UNSUPPORTED_GROUNDING', 'CALIBRATION_ERROR', 'OTHER'
        )
    ),
    CONSTRAINT chk_feedback_annotations_status CHECK (
        verification_status IN ('RAW', 'REVIEWED', 'ADJUDICATED', 'EXCLUDED')
    ),

    -- EXCLUDED requires non-empty comment/reason
    CONSTRAINT chk_feedback_annotations_excluded_reason CHECK (
        verification_status != 'EXCLUDED' OR (reviewer_comment IS NOT NULL AND length(trim(reviewer_comment)) > 0)
    )
);

CREATE INDEX IF NOT EXISTS idx_feedback_annotations_tenant_event ON feedback_annotations (tenant_id, feedback_event_id, annotation_revision);
CREATE INDEX IF NOT EXISTS idx_feedback_annotations_tenant_status ON feedback_annotations (tenant_id, verification_status);

-- 3. Row-Level Security (RLS) Enablement
ALTER TABLE feedback_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE feedback_events FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS feedback_events_isolation_policy ON feedback_events;
CREATE POLICY feedback_events_isolation_policy ON feedback_events
    FOR ALL
    TO seap_app_role
    USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);

ALTER TABLE feedback_annotations ENABLE ROW LEVEL SECURITY;
ALTER TABLE feedback_annotations FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS feedback_annotations_isolation_policy ON feedback_annotations;
CREATE POLICY feedback_annotations_isolation_policy ON feedback_annotations
    FOR ALL
    TO seap_app_role
    USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);

-- 4. Kernel-Level Append-Only Immutability Grants
REVOKE ALL ON feedback_events FROM seap_app_role;
GRANT SELECT, INSERT ON feedback_events TO seap_app_role;
REVOKE UPDATE, DELETE, TRUNCATE ON feedback_events FROM seap_app_role;

REVOKE ALL ON feedback_annotations FROM seap_app_role;
GRANT SELECT, INSERT ON feedback_annotations TO seap_app_role;
REVOKE UPDATE, DELETE, TRUNCATE ON feedback_annotations FROM seap_app_role;
