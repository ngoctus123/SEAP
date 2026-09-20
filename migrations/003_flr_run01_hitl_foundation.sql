-- ==============================================================================
-- SEAP Human-in-the-Loop Review Foundation (FLR-RUN01B)
-- Revision: 003_flr_run01_hitl_foundation
-- Target Database: PostgreSQL 16.x
-- Constraints: Multi-Tenant Composite FKs, Concrete Lineage, RLS, Optimistic Concurrency, Immutability
-- ==============================================================================

-- 1. Rubric Revisions Table (Immutable, versioned rubric snapshots)
CREATE TABLE IF NOT EXISTS rubric_revisions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    rubric_key VARCHAR(100) NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    title VARCHAR(255) NOT NULL,
    status VARCHAR(50) NOT NULL DEFAULT 'PUBLISHED',
    content_hash CHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_rubric_revisions_tenant_key_rev UNIQUE (tenant_id, rubric_key, revision),
    CONSTRAINT uq_rubric_revisions_tenant_id UNIQUE (tenant_id, id)
);

CREATE INDEX IF NOT EXISTS idx_rubric_revisions_tenant_key ON rubric_revisions (tenant_id, rubric_key, revision);

-- 2. Rubric Criteria Table
CREATE TABLE IF NOT EXISTS rubric_criteria (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    rubric_revision_id UUID NOT NULL,
    criterion_key VARCHAR(100) NOT NULL,
    title VARCHAR(255) NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    min_value NUMERIC(5,2) NOT NULL DEFAULT 0.0,
    max_value NUMERIC(5,2) NOT NULL DEFAULT 10.0,
    weight NUMERIC(5,2) NOT NULL DEFAULT 1.0,
    ordinal_position INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_rubric_criteria_tenant_revision FOREIGN KEY (tenant_id, rubric_revision_id)
        REFERENCES rubric_revisions(tenant_id, id) ON DELETE CASCADE,
    CONSTRAINT uq_rubric_criteria_tenant_rev_key UNIQUE (tenant_id, rubric_revision_id, criterion_key),
    CONSTRAINT uq_rubric_criteria_tenant_id UNIQUE (tenant_id, id),
    CONSTRAINT uq_rubric_criteria_tenant_id_rubric_revision UNIQUE (tenant_id, id, rubric_revision_id),
    CONSTRAINT chk_rubric_criteria_bounds CHECK (min_value <= max_value),
    CONSTRAINT chk_rubric_criteria_weight CHECK (weight >= 0)
);

CREATE INDEX IF NOT EXISTS idx_rubric_criteria_lookup ON rubric_criteria (tenant_id, rubric_revision_id, ordinal_position);

-- 3. Pipeline Runs - Add rubric_revision_id and composite constraints (P0-01, P0-02)
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns 
        WHERE table_name = 'pipeline_runs' AND column_name = 'rubric_revision_id'
    ) THEN
        ALTER TABLE pipeline_runs ADD COLUMN rubric_revision_id UUID NULL;
    END IF;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'uq_pipeline_runs_tenant_id_rubric_revision'
    ) THEN
        ALTER TABLE pipeline_runs ADD CONSTRAINT uq_pipeline_runs_tenant_id_rubric_revision 
            UNIQUE (tenant_id, id, rubric_revision_id);
    END IF;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'fk_pipeline_runs_rubric_revision'
    ) THEN
        ALTER TABLE pipeline_runs ADD CONSTRAINT fk_pipeline_runs_rubric_revision 
            FOREIGN KEY (tenant_id, rubric_revision_id) 
            REFERENCES rubric_revisions(tenant_id, id) ON DELETE RESTRICT;
    END IF;
END $$;

-- 4. Evidence Table (P1-03, P0-03)
CREATE TABLE IF NOT EXISTS evidence (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    run_id UUID NOT NULL,
    criterion_id UUID NOT NULL,
    rubric_revision_id UUID NOT NULL,
    source_revision INTEGER NOT NULL DEFAULT 1,
    word_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    audio_start_ms INTEGER NULL,
    audio_end_ms INTEGER NULL,
    method_revision VARCHAR(100) NOT NULL DEFAULT 'v1',
    status VARCHAR(50) NOT NULL DEFAULT 'VALID',
    evidence_type VARCHAR(50) NOT NULL DEFAULT 'SPAN_DIRECT',
    coverage_scope TEXT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_evidence_tenant_run_rubric FOREIGN KEY (tenant_id, run_id, rubric_revision_id)
        REFERENCES pipeline_runs(tenant_id, id, rubric_revision_id) ON DELETE CASCADE,
    CONSTRAINT fk_evidence_tenant_criterion_rubric FOREIGN KEY (tenant_id, criterion_id, rubric_revision_id)
        REFERENCES rubric_criteria(tenant_id, id, rubric_revision_id) ON DELETE RESTRICT,
    CONSTRAINT uq_evidence_tenant_id UNIQUE (tenant_id, id),
    CONSTRAINT uq_evidence_lineage UNIQUE (tenant_id, id, run_id, criterion_id, rubric_revision_id),
    CONSTRAINT chk_evidence_status CHECK (status IN ('VALID', 'STALE', 'INVALIDATED')),
    CONSTRAINT chk_evidence_type CHECK (evidence_type IN ('SPAN_DIRECT', 'ABSENCE_OBSERVED')),
    CONSTRAINT chk_evidence_audio_span CHECK (
        (audio_start_ms IS NULL AND audio_end_ms IS NULL) OR
        (audio_start_ms IS NOT NULL AND audio_end_ms IS NOT NULL AND audio_start_ms >= 0 AND audio_start_ms < audio_end_ms)
    ),
    CONSTRAINT chk_evidence_span_direct CHECK (
        evidence_type != 'SPAN_DIRECT' OR (
            (audio_start_ms IS NOT NULL AND audio_end_ms IS NOT NULL) OR
            (word_ids IS NOT NULL AND jsonb_array_length(word_ids) > 0)
        )
    ),
    CONSTRAINT chk_evidence_absence_observed CHECK (
        evidence_type != 'ABSENCE_OBSERVED' OR (
            audio_start_ms IS NULL AND audio_end_ms IS NULL AND
            (word_ids IS NULL OR jsonb_array_length(word_ids) = 0) AND
            coverage_scope IS NOT NULL AND length(trim(coverage_scope)) > 0
        )
    )
);

CREATE INDEX IF NOT EXISTS idx_evidence_tenant_run ON evidence (tenant_id, run_id, criterion_id);

-- 5. Score Proposals Table (P0-02, P0-05)
CREATE TABLE IF NOT EXISTS score_proposals (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    run_id UUID NOT NULL,
    criterion_id UUID NOT NULL,
    rubric_revision_id UUID NOT NULL,
    evidence_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    proposed_value NUMERIC(5,2) NULL,
    rationale TEXT NOT NULL DEFAULT '',
    confidence NUMERIC(3,2) NULL,
    model_revision VARCHAR(100) NOT NULL,
    prompt_revision VARCHAR(100) NULL,
    proposal_revision INTEGER NOT NULL DEFAULT 1,
    status VARCHAR(50) NOT NULL DEFAULT 'PROPOSED',
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_score_proposals_tenant_run_rubric FOREIGN KEY (tenant_id, run_id, rubric_revision_id)
        REFERENCES pipeline_runs(tenant_id, id, rubric_revision_id) ON DELETE CASCADE,
    CONSTRAINT fk_score_proposals_tenant_criterion_rubric FOREIGN KEY (tenant_id, criterion_id, rubric_revision_id)
        REFERENCES rubric_criteria(tenant_id, id, rubric_revision_id) ON DELETE RESTRICT,
    CONSTRAINT uq_score_proposals_tenant_id UNIQUE (tenant_id, id),
    CONSTRAINT uq_score_proposals_tenant_run_crit_rev UNIQUE (tenant_id, run_id, criterion_id, proposal_revision),
    CONSTRAINT uq_score_proposals_lineage UNIQUE (tenant_id, id, run_id, criterion_id, rubric_revision_id),
    CONSTRAINT chk_score_proposals_confidence CHECK (confidence IS NULL OR (confidence >= 0.0 AND confidence <= 1.0))
);

CREATE INDEX IF NOT EXISTS idx_score_proposals_tenant_run ON score_proposals (tenant_id, run_id, criterion_id);

-- 6. Score Proposal Evidence Association Table (P0-03 Relational Integrity)
CREATE TABLE IF NOT EXISTS score_proposal_evidence (
    tenant_id UUID NOT NULL,
    proposal_id UUID NOT NULL,
    evidence_id UUID NOT NULL,
    run_id UUID NOT NULL,
    criterion_id UUID NOT NULL,
    rubric_revision_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT pk_score_proposal_evidence PRIMARY KEY (tenant_id, proposal_id, evidence_id),
    CONSTRAINT fk_spe_proposal FOREIGN KEY (tenant_id, proposal_id, run_id, criterion_id, rubric_revision_id)
        REFERENCES score_proposals(tenant_id, id, run_id, criterion_id, rubric_revision_id) ON DELETE CASCADE,
    CONSTRAINT fk_spe_evidence FOREIGN KEY (tenant_id, evidence_id, run_id, criterion_id, rubric_revision_id)
        REFERENCES evidence(tenant_id, id, run_id, criterion_id, rubric_revision_id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_spe_lookup ON score_proposal_evidence (tenant_id, proposal_id, evidence_id);

-- 7. Review Decisions Table (Optimistic Concurrency & Immutability, P1-02)
CREATE TABLE IF NOT EXISTS review_decisions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    proposal_id UUID NOT NULL,
    reviewer_id UUID NOT NULL,
    expected_revision INTEGER NOT NULL,
    decision_revision INTEGER NOT NULL DEFAULT 1,
    action VARCHAR(50) NOT NULL,
    reason TEXT NULL,
    final_value NUMERIC(5,2) NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_review_decisions_tenant_proposal FOREIGN KEY (tenant_id, proposal_id)
        REFERENCES score_proposals(tenant_id, id) ON DELETE CASCADE,
    CONSTRAINT fk_review_decisions_tenant_reviewer FOREIGN KEY (tenant_id, reviewer_id)
        REFERENCES users(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT uq_review_decisions_tenant_id UNIQUE (tenant_id, id),
    CONSTRAINT uq_review_decisions_tenant_proposal_revision UNIQUE (tenant_id, proposal_id, decision_revision),
    CONSTRAINT chk_review_decisions_expected_rev CHECK (expected_revision >= 0),
    CONSTRAINT chk_review_decisions_revisions CHECK (decision_revision = expected_revision + 1),
    CONSTRAINT chk_review_decisions_action CHECK (action IN ('ACCEPT', 'REJECT', 'OVERRIDE')),
    CONSTRAINT chk_review_decisions_reject CHECK (
        action != 'REJECT' OR (final_value IS NULL AND reason IS NOT NULL AND length(trim(reason)) > 0)
    ),
    CONSTRAINT chk_review_decisions_override CHECK (
        action != 'OVERRIDE' OR (final_value IS NOT NULL AND reason IS NOT NULL AND length(trim(reason)) > 0)
    )
);

CREATE INDEX IF NOT EXISTS idx_review_decisions_tenant_proposal ON review_decisions (tenant_id, proposal_id, decision_revision);

-- ==============================================================================
-- Row-Level Security (RLS) Policies for seap_app_role
-- Fail-closed tenant isolation at database kernel level.
-- ==============================================================================

ALTER TABLE rubric_revisions ENABLE ROW LEVEL SECURITY;
ALTER TABLE rubric_revisions FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rubric_revisions_tenant_isolation ON rubric_revisions;
CREATE POLICY rubric_revisions_tenant_isolation ON rubric_revisions
    FOR ALL TO seap_app_role
    USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);

ALTER TABLE rubric_criteria ENABLE ROW LEVEL SECURITY;
ALTER TABLE rubric_criteria FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rubric_criteria_tenant_isolation ON rubric_criteria;
CREATE POLICY rubric_criteria_tenant_isolation ON rubric_criteria
    FOR ALL TO seap_app_role
    USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);

ALTER TABLE evidence ENABLE ROW LEVEL SECURITY;
ALTER TABLE evidence FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS evidence_tenant_isolation ON evidence;
CREATE POLICY evidence_tenant_isolation ON evidence
    FOR ALL TO seap_app_role
    USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);

ALTER TABLE score_proposals ENABLE ROW LEVEL SECURITY;
ALTER TABLE score_proposals FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS score_proposals_tenant_isolation ON score_proposals;
CREATE POLICY score_proposals_tenant_isolation ON score_proposals
    FOR ALL TO seap_app_role
    USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);

ALTER TABLE score_proposal_evidence ENABLE ROW LEVEL SECURITY;
ALTER TABLE score_proposal_evidence FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS score_proposal_evidence_tenant_isolation ON score_proposal_evidence;
CREATE POLICY score_proposal_evidence_tenant_isolation ON score_proposal_evidence
    FOR ALL TO seap_app_role
    USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);

ALTER TABLE review_decisions ENABLE ROW LEVEL SECURITY;
ALTER TABLE review_decisions FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS review_decisions_tenant_isolation ON review_decisions;
CREATE POLICY review_decisions_tenant_isolation ON review_decisions
    FOR ALL TO seap_app_role
    USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);

-- ==============================================================================
-- Database Grants for seap_app_role
-- Kernel-Level Immutability: SELECT and INSERT only. NO UPDATE, NO DELETE, NO TRUNCATE.
-- ==============================================================================

REVOKE ALL ON rubric_revisions FROM seap_app_role;
GRANT SELECT, INSERT ON rubric_revisions TO seap_app_role;
REVOKE UPDATE, DELETE, TRUNCATE ON rubric_revisions FROM seap_app_role;

REVOKE ALL ON rubric_criteria FROM seap_app_role;
GRANT SELECT, INSERT ON rubric_criteria TO seap_app_role;
REVOKE UPDATE, DELETE, TRUNCATE ON rubric_criteria FROM seap_app_role;

REVOKE ALL ON evidence FROM seap_app_role;
GRANT SELECT, INSERT ON evidence TO seap_app_role;
REVOKE UPDATE, DELETE, TRUNCATE ON evidence FROM seap_app_role;

REVOKE ALL ON score_proposals FROM seap_app_role;
GRANT SELECT, INSERT ON score_proposals TO seap_app_role;
REVOKE UPDATE, DELETE, TRUNCATE ON score_proposals FROM seap_app_role;

REVOKE ALL ON score_proposal_evidence FROM seap_app_role;
GRANT SELECT, INSERT ON score_proposal_evidence TO seap_app_role;
REVOKE UPDATE, DELETE, TRUNCATE ON score_proposal_evidence FROM seap_app_role;

REVOKE ALL ON review_decisions FROM seap_app_role;
GRANT SELECT, INSERT ON review_decisions TO seap_app_role;
REVOKE UPDATE, DELETE, TRUNCATE ON review_decisions FROM seap_app_role;
