BEGIN;

CREATE TABLE alembic_version (
    version_num VARCHAR(32) NOT NULL, 
    CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
);

-- Running upgrade  -> 001_g1_core_schema

CREATE EXTENSION IF NOT EXISTS "pgcrypto";;

CREATE TABLE tenants (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    name VARCHAR(255) NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, 
    PRIMARY KEY (id)
);

CREATE TABLE users (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    tenant_id UUID NOT NULL, 
    email VARCHAR(255) NOT NULL, 
    role VARCHAR(50) NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_users_tenant_email UNIQUE (tenant_id, email), 
    CONSTRAINT uq_users_tenant_id UNIQUE (tenant_id, id), 
    FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE CASCADE
);

CREATE TABLE submissions (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    tenant_id UUID NOT NULL, 
    student_id VARCHAR(100) NOT NULL, 
    student_identity_issuer VARCHAR(100) DEFAULT 'local_sis' NOT NULL, 
    status VARCHAR(50) DEFAULT 'UPLOADING' NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_submissions_tenant_id UNIQUE (tenant_id, id), 
    FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE CASCADE
);

CREATE INDEX idx_submissions_tenant_student ON submissions (tenant_id, student_identity_issuer, student_id);

CREATE TABLE upload_sessions (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    tenant_id UUID NOT NULL, 
    submission_id UUID NOT NULL, 
    object_key VARCHAR(512) NOT NULL, 
    expected_bytes BIGINT NOT NULL, 
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    status VARCHAR(50) DEFAULT 'INITIATED' NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT fk_upload_sessions_tenant_submission FOREIGN KEY(tenant_id, submission_id) REFERENCES submissions (tenant_id, id) ON DELETE CASCADE, 
    CONSTRAINT uq_upload_sessions_tenant_id UNIQUE (tenant_id, id)
);

CREATE TABLE audio_assets (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    tenant_id UUID NOT NULL, 
    submission_id UUID NOT NULL, 
    object_key VARCHAR(512) NOT NULL, 
    object_version VARCHAR(128) NOT NULL, 
    sha256 CHAR(64) NOT NULL, 
    byte_size BIGINT NOT NULL, 
    duration_ms INTEGER NOT NULL, 
    transform_revision INTEGER DEFAULT '1' NOT NULL, 
    source_asset_id UUID, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT fk_audio_assets_tenant_submission FOREIGN KEY(tenant_id, submission_id) REFERENCES submissions (tenant_id, id) ON DELETE CASCADE, 
    CONSTRAINT fk_audio_assets_tenant_source FOREIGN KEY(tenant_id, source_asset_id) REFERENCES audio_assets (tenant_id, id) ON DELETE RESTRICT, 
    CONSTRAINT uq_audio_assets_tenant_id UNIQUE (tenant_id, id)
);

CREATE TABLE pipeline_runs (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    tenant_id UUID NOT NULL, 
    submission_id UUID NOT NULL, 
    input_revision INTEGER DEFAULT '1' NOT NULL, 
    config_hash CHAR(64) NOT NULL, 
    rubric_revision INTEGER DEFAULT '1' NOT NULL, 
    status VARCHAR(50) DEFAULT 'PROCESSING' NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT fk_pipeline_runs_tenant_submission FOREIGN KEY(tenant_id, submission_id) REFERENCES submissions (tenant_id, id) ON DELETE CASCADE, 
    CONSTRAINT uq_pipeline_runs_tenant_id UNIQUE (tenant_id, id)
);

CREATE TABLE stage_executions (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    tenant_id UUID NOT NULL, 
    run_id UUID NOT NULL, 
    stage_name VARCHAR(50) NOT NULL, 
    status VARCHAR(50) DEFAULT 'PENDING' NOT NULL, 
    attempts INTEGER DEFAULT '0' NOT NULL, 
    fencing_token BIGINT DEFAULT '1' NOT NULL, 
    lease_until TIMESTAMP WITH TIME ZONE, 
    worker_id VARCHAR(128), 
    input_revision INTEGER DEFAULT '1' NOT NULL, 
    output_artifact_id VARCHAR(255), 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT fk_stage_executions_tenant_run FOREIGN KEY(tenant_id, run_id) REFERENCES pipeline_runs (tenant_id, id) ON DELETE CASCADE, 
    CONSTRAINT uq_stage_tenant_run_stage_revision UNIQUE (tenant_id, run_id, stage_name, input_revision), 
    CONSTRAINT uq_stage_executions_tenant_id UNIQUE (tenant_id, id)
);

CREATE INDEX idx_stage_claims ON stage_executions (tenant_id, status, lease_until);

CREATE TABLE outbox_events (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    tenant_id UUID NOT NULL, 
    event_type VARCHAR(100) NOT NULL, 
    aggregate_type VARCHAR(100) NOT NULL, 
    aggregate_id UUID NOT NULL, 
    payload JSONB NOT NULL, 
    schema_version VARCHAR(20) DEFAULT '1.0.0' NOT NULL, 
    published_at TIMESTAMP WITH TIME ZONE, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_outbox_events_tenant_id UNIQUE (tenant_id, id), 
    FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE CASCADE
);

CREATE INDEX idx_outbox_unpublished ON outbox_events (tenant_id, published_at, created_at);

CREATE TABLE inbox_events (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    tenant_id UUID NOT NULL, 
    consumer_name VARCHAR(100) NOT NULL, 
    event_id UUID NOT NULL, 
    consumed_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_inbox_tenant_consumer_event UNIQUE (tenant_id, consumer_name, event_id), 
    CONSTRAINT uq_inbox_events_tenant_id UNIQUE (tenant_id, id), 
    FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE CASCADE
);

CREATE TABLE audit_events (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    tenant_id UUID NOT NULL, 
    actor_id UUID NOT NULL, 
    resource_id UUID NOT NULL, 
    action VARCHAR(100) NOT NULL, 
    previous_revision INTEGER, 
    new_revision INTEGER NOT NULL, 
    trace_id VARCHAR(128) NOT NULL, 
    chain_hash CHAR(64), 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT fk_audit_events_tenant FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT, 
    CONSTRAINT fk_audit_events_tenant_actor FOREIGN KEY(tenant_id, actor_id) REFERENCES users (tenant_id, id) ON DELETE RESTRICT, 
    CONSTRAINT uq_audit_events_tenant_id UNIQUE (tenant_id, id)
);

DO $$
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'seap_app_role') THEN
            CREATE ROLE seap_app_role;
        END IF;
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'seap_audit_reader_role') THEN
            CREATE ROLE seap_audit_reader_role;
        END IF;
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'seap_app_user') THEN
            CREATE USER seap_app_user WITH PASSWORD 'seap_app_dev_password_only';
        END IF;
        GRANT seap_app_role TO seap_app_user;
    END
    $$;

    GRANT SELECT, INSERT, UPDATE, DELETE ON tenants, users, submissions, upload_sessions,
        audio_assets, pipeline_runs, stage_executions, outbox_events, inbox_events
        TO seap_app_role;

    REVOKE ALL ON audit_events FROM seap_app_role;
    GRANT SELECT, INSERT ON audit_events TO seap_app_role;
    REVOKE UPDATE, DELETE, TRUNCATE ON audit_events FROM seap_app_role;
    GRANT SELECT ON audit_events TO seap_audit_reader_role;;

INSERT INTO alembic_version (version_num) VALUES ('001_g1_core_schema') RETURNING alembic_version.version_num;

-- Running upgrade 001_g1_core_schema -> 002_g1_auth_identity_and_rls

ALTER TABLE users ADD COLUMN is_active BOOLEAN DEFAULT true NOT NULL;

CREATE TABLE user_identities (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    tenant_id UUID NOT NULL, 
    user_id UUID NOT NULL, 
    issuer VARCHAR(100) NOT NULL, 
    subject VARCHAR(255) NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT fk_user_identities_tenant_user FOREIGN KEY(tenant_id, user_id) REFERENCES users (tenant_id, id) ON DELETE CASCADE, 
    CONSTRAINT uq_user_identities_tenant_issuer_sub UNIQUE (tenant_id, issuer, subject), 
    CONSTRAINT uq_user_identities_tenant_id UNIQUE (tenant_id, id)
);

CREATE INDEX idx_user_identities_lookup ON user_identities (tenant_id, issuer, subject);

CREATE TABLE reviewer_assignments (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    tenant_id UUID NOT NULL, 
    submission_id UUID NOT NULL, 
    reviewer_user_id UUID NOT NULL, 
    assigned_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT fk_reviewer_assignments_tenant_submission FOREIGN KEY(tenant_id, submission_id) REFERENCES submissions (tenant_id, id) ON DELETE CASCADE, 
    CONSTRAINT fk_reviewer_assignments_tenant_user FOREIGN KEY(tenant_id, reviewer_user_id) REFERENCES users (tenant_id, id) ON DELETE CASCADE, 
    CONSTRAINT uq_reviewer_assignments_tenant_submission_user UNIQUE (tenant_id, submission_id, reviewer_user_id), 
    CONSTRAINT uq_reviewer_assignments_tenant_id UNIQUE (tenant_id, id)
);

CREATE INDEX idx_reviewer_assignments_lookup ON reviewer_assignments (tenant_id, submission_id, reviewer_user_id);

ALTER TABLE tenants ENABLE ROW LEVEL SECURITY;;

DROP POLICY IF EXISTS tenants_tenant_isolation ON tenants;;

CREATE POLICY tenants_tenant_isolation ON tenants FOR SELECT TO seap_app_role USING (id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);;

ALTER TABLE users ENABLE ROW LEVEL SECURITY;;

DROP POLICY IF EXISTS users_tenant_isolation ON users;;

CREATE POLICY users_tenant_isolation ON users FOR ALL TO seap_app_role USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);;

ALTER TABLE submissions ENABLE ROW LEVEL SECURITY;;

DROP POLICY IF EXISTS submissions_tenant_isolation ON submissions;;

CREATE POLICY submissions_tenant_isolation ON submissions FOR ALL TO seap_app_role USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);;

ALTER TABLE upload_sessions ENABLE ROW LEVEL SECURITY;;

DROP POLICY IF EXISTS upload_sessions_tenant_isolation ON upload_sessions;;

CREATE POLICY upload_sessions_tenant_isolation ON upload_sessions FOR ALL TO seap_app_role USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);;

ALTER TABLE audio_assets ENABLE ROW LEVEL SECURITY;;

DROP POLICY IF EXISTS audio_assets_tenant_isolation ON audio_assets;;

CREATE POLICY audio_assets_tenant_isolation ON audio_assets FOR ALL TO seap_app_role USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);;

ALTER TABLE pipeline_runs ENABLE ROW LEVEL SECURITY;;

DROP POLICY IF EXISTS pipeline_runs_tenant_isolation ON pipeline_runs;;

CREATE POLICY pipeline_runs_tenant_isolation ON pipeline_runs FOR ALL TO seap_app_role USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);;

ALTER TABLE stage_executions ENABLE ROW LEVEL SECURITY;;

DROP POLICY IF EXISTS stage_executions_tenant_isolation ON stage_executions;;

CREATE POLICY stage_executions_tenant_isolation ON stage_executions FOR ALL TO seap_app_role USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);;

ALTER TABLE user_identities ENABLE ROW LEVEL SECURITY;;

DROP POLICY IF EXISTS user_identities_tenant_isolation ON user_identities;;

CREATE POLICY user_identities_tenant_isolation ON user_identities FOR ALL TO seap_app_role USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);;

ALTER TABLE reviewer_assignments ENABLE ROW LEVEL SECURITY;;

DROP POLICY IF EXISTS reviewer_assignments_tenant_isolation ON reviewer_assignments;;

CREATE POLICY reviewer_assignments_tenant_isolation ON reviewer_assignments FOR ALL TO seap_app_role USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);;

ALTER TABLE audit_events ENABLE ROW LEVEL SECURITY;;

DROP POLICY IF EXISTS audit_events_tenant_isolation ON audit_events;;

CREATE POLICY audit_events_tenant_isolation ON audit_events FOR ALL TO seap_app_role USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);;

ALTER TABLE outbox_events ENABLE ROW LEVEL SECURITY;;

DROP POLICY IF EXISTS outbox_events_tenant_isolation ON outbox_events;;

CREATE POLICY outbox_events_tenant_isolation ON outbox_events FOR ALL TO seap_app_role USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);;

ALTER TABLE inbox_events ENABLE ROW LEVEL SECURITY;;

DROP POLICY IF EXISTS inbox_events_tenant_isolation ON inbox_events;;

CREATE POLICY inbox_events_tenant_isolation ON inbox_events FOR ALL TO seap_app_role USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);;

GRANT SELECT, INSERT, UPDATE, DELETE ON user_identities TO seap_app_role;;

GRANT SELECT, INSERT, UPDATE, DELETE ON reviewer_assignments TO seap_app_role;;

UPDATE alembic_version SET version_num='002_g1_auth_identity_and_rls' WHERE alembic_version.version_num = '001_g1_core_schema';

-- Running upgrade 002_g1_auth_identity_and_rls -> 003_flr_run01_hitl_foundation

CREATE TABLE rubric_revisions (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    tenant_id UUID NOT NULL, 
    rubric_key VARCHAR(100) NOT NULL, 
    revision INTEGER DEFAULT 1 NOT NULL, 
    title VARCHAR(255) NOT NULL, 
    status VARCHAR(50) DEFAULT 'PUBLISHED' NOT NULL, 
    content_hash CHAR(64) NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE CASCADE, 
    CONSTRAINT uq_rubric_revisions_tenant_key_rev UNIQUE (tenant_id, rubric_key, revision), 
    CONSTRAINT uq_rubric_revisions_tenant_id UNIQUE (tenant_id, id)
);

CREATE INDEX idx_rubric_revisions_tenant_key ON rubric_revisions (tenant_id, rubric_key, revision);

CREATE TABLE rubric_criteria (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    tenant_id UUID NOT NULL, 
    rubric_revision_id UUID NOT NULL, 
    criterion_key VARCHAR(100) NOT NULL, 
    title VARCHAR(255) NOT NULL, 
    description TEXT DEFAULT '' NOT NULL, 
    min_value NUMERIC(5, 2) DEFAULT 0.0 NOT NULL, 
    max_value NUMERIC(5, 2) DEFAULT 10.0 NOT NULL, 
    weight NUMERIC(5, 2) DEFAULT 1.0 NOT NULL, 
    ordinal_position INTEGER DEFAULT 0 NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT fk_rubric_criteria_tenant_revision FOREIGN KEY(tenant_id, rubric_revision_id) REFERENCES rubric_revisions (tenant_id, id) ON DELETE CASCADE, 
    CONSTRAINT uq_rubric_criteria_tenant_rev_key UNIQUE (tenant_id, rubric_revision_id, criterion_key), 
    CONSTRAINT uq_rubric_criteria_tenant_id UNIQUE (tenant_id, id), 
    CONSTRAINT uq_rubric_criteria_tenant_id_rubric_revision UNIQUE (tenant_id, id, rubric_revision_id), 
    CONSTRAINT chk_rubric_criteria_bounds CHECK (min_value <= max_value), 
    CONSTRAINT chk_rubric_criteria_weight CHECK (weight >= 0)
);

CREATE INDEX idx_rubric_criteria_lookup ON rubric_criteria (tenant_id, rubric_revision_id, ordinal_position);

ALTER TABLE pipeline_runs ADD COLUMN rubric_revision_id UUID;

ALTER TABLE pipeline_runs ADD CONSTRAINT uq_pipeline_runs_tenant_id_rubric_revision UNIQUE (tenant_id, id, rubric_revision_id);

ALTER TABLE pipeline_runs ADD CONSTRAINT fk_pipeline_runs_rubric_revision FOREIGN KEY(tenant_id, rubric_revision_id) REFERENCES rubric_revisions (tenant_id, id) ON DELETE RESTRICT;

CREATE TABLE evidence (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    tenant_id UUID NOT NULL, 
    run_id UUID NOT NULL, 
    criterion_id UUID NOT NULL, 
    rubric_revision_id UUID NOT NULL, 
    source_revision INTEGER DEFAULT 1 NOT NULL, 
    word_ids JSONB DEFAULT '[]'::jsonb NOT NULL, 
    audio_start_ms INTEGER, 
    audio_end_ms INTEGER, 
    method_revision VARCHAR(100) DEFAULT 'v1' NOT NULL, 
    status VARCHAR(50) DEFAULT 'VALID' NOT NULL, 
    evidence_type VARCHAR(50) DEFAULT 'SPAN_DIRECT' NOT NULL, 
    coverage_scope TEXT, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT fk_evidence_tenant_run_rubric FOREIGN KEY(tenant_id, run_id, rubric_revision_id) REFERENCES pipeline_runs (tenant_id, id, rubric_revision_id) ON DELETE CASCADE, 
    CONSTRAINT fk_evidence_tenant_criterion_rubric FOREIGN KEY(tenant_id, criterion_id, rubric_revision_id) REFERENCES rubric_criteria (tenant_id, id, rubric_revision_id) ON DELETE RESTRICT, 
    CONSTRAINT uq_evidence_tenant_id UNIQUE (tenant_id, id), 
    CONSTRAINT uq_evidence_lineage UNIQUE (tenant_id, id, run_id, criterion_id, rubric_revision_id), 
    CONSTRAINT chk_evidence_status CHECK (status IN ('VALID', 'STALE', 'INVALIDATED')), 
    CONSTRAINT chk_evidence_type CHECK (evidence_type IN ('SPAN_DIRECT', 'ABSENCE_OBSERVED')), 
    CONSTRAINT chk_evidence_audio_span CHECK ((audio_start_ms IS NULL AND audio_end_ms IS NULL) OR (audio_start_ms IS NOT NULL AND audio_end_ms IS NOT NULL AND audio_start_ms >= 0 AND audio_start_ms < audio_end_ms)), 
    CONSTRAINT chk_evidence_span_direct CHECK (evidence_type != 'SPAN_DIRECT' OR ((audio_start_ms IS NOT NULL AND audio_end_ms IS NOT NULL) OR (word_ids IS NOT NULL AND jsonb_array_length(word_ids) > 0))), 
    CONSTRAINT chk_evidence_absence_observed CHECK (evidence_type != 'ABSENCE_OBSERVED' OR (audio_start_ms IS NULL AND audio_end_ms IS NULL AND (word_ids IS NULL OR jsonb_array_length(word_ids) = 0) AND coverage_scope IS NOT NULL AND length(trim(coverage_scope)) > 0))
);

CREATE INDEX idx_evidence_tenant_run ON evidence (tenant_id, run_id, criterion_id);

CREATE TABLE score_proposals (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    tenant_id UUID NOT NULL, 
    run_id UUID NOT NULL, 
    criterion_id UUID NOT NULL, 
    rubric_revision_id UUID NOT NULL, 
    evidence_ids JSONB DEFAULT '[]'::jsonb NOT NULL, 
    proposed_value NUMERIC(5, 2), 
    rationale TEXT DEFAULT '' NOT NULL, 
    confidence NUMERIC(3, 2), 
    model_revision VARCHAR(100) NOT NULL, 
    prompt_revision VARCHAR(100), 
    proposal_revision INTEGER DEFAULT 1 NOT NULL, 
    status VARCHAR(50) DEFAULT 'PROPOSED' NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT fk_score_proposals_tenant_run_rubric FOREIGN KEY(tenant_id, run_id, rubric_revision_id) REFERENCES pipeline_runs (tenant_id, id, rubric_revision_id) ON DELETE CASCADE, 
    CONSTRAINT fk_score_proposals_tenant_criterion_rubric FOREIGN KEY(tenant_id, criterion_id, rubric_revision_id) REFERENCES rubric_criteria (tenant_id, id, rubric_revision_id) ON DELETE RESTRICT, 
    CONSTRAINT uq_score_proposals_tenant_id UNIQUE (tenant_id, id), 
    CONSTRAINT uq_score_proposals_tenant_run_crit_rev UNIQUE (tenant_id, run_id, criterion_id, proposal_revision), 
    CONSTRAINT uq_score_proposals_lineage UNIQUE (tenant_id, id, run_id, criterion_id, rubric_revision_id), 
    CONSTRAINT chk_score_proposals_confidence CHECK (confidence IS NULL OR (confidence >= 0.0 AND confidence <= 1.0))
);

CREATE INDEX idx_score_proposals_tenant_run ON score_proposals (tenant_id, run_id, criterion_id);

CREATE TABLE score_proposal_evidence (
    tenant_id UUID NOT NULL, 
    proposal_id UUID NOT NULL, 
    evidence_id UUID NOT NULL, 
    run_id UUID NOT NULL, 
    criterion_id UUID NOT NULL, 
    rubric_revision_id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, 
    CONSTRAINT pk_score_proposal_evidence PRIMARY KEY (tenant_id, proposal_id, evidence_id), 
    CONSTRAINT fk_spe_proposal FOREIGN KEY(tenant_id, proposal_id, run_id, criterion_id, rubric_revision_id) REFERENCES score_proposals (tenant_id, id, run_id, criterion_id, rubric_revision_id) ON DELETE CASCADE, 
    CONSTRAINT fk_spe_evidence FOREIGN KEY(tenant_id, evidence_id, run_id, criterion_id, rubric_revision_id) REFERENCES evidence (tenant_id, id, run_id, criterion_id, rubric_revision_id) ON DELETE RESTRICT
);

CREATE INDEX idx_spe_lookup ON score_proposal_evidence (tenant_id, proposal_id, evidence_id);

CREATE TABLE review_decisions (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    tenant_id UUID NOT NULL, 
    proposal_id UUID NOT NULL, 
    reviewer_id UUID NOT NULL, 
    expected_revision INTEGER NOT NULL, 
    decision_revision INTEGER DEFAULT 1 NOT NULL, 
    action VARCHAR(50) NOT NULL, 
    reason TEXT, 
    final_value NUMERIC(5, 2), 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT fk_review_decisions_tenant_proposal FOREIGN KEY(tenant_id, proposal_id) REFERENCES score_proposals (tenant_id, id) ON DELETE CASCADE, 
    CONSTRAINT fk_review_decisions_tenant_reviewer FOREIGN KEY(tenant_id, reviewer_id) REFERENCES users (tenant_id, id) ON DELETE RESTRICT, 
    CONSTRAINT uq_review_decisions_tenant_id UNIQUE (tenant_id, id), 
    CONSTRAINT uq_review_decisions_tenant_proposal_revision UNIQUE (tenant_id, proposal_id, decision_revision), 
    CONSTRAINT chk_review_decisions_expected_rev CHECK (expected_revision >= 0), 
    CONSTRAINT chk_review_decisions_revisions CHECK (decision_revision = expected_revision + 1), 
    CONSTRAINT chk_review_decisions_action CHECK (action IN ('ACCEPT', 'REJECT', 'OVERRIDE')), 
    CONSTRAINT chk_review_decisions_reject CHECK (action != 'REJECT' OR (final_value IS NULL AND reason IS NOT NULL AND length(trim(reason)) > 0)), 
    CONSTRAINT chk_review_decisions_override CHECK (action != 'OVERRIDE' OR (final_value IS NOT NULL AND reason IS NOT NULL AND length(trim(reason)) > 0))
);

CREATE INDEX idx_review_decisions_tenant_proposal ON review_decisions (tenant_id, proposal_id, decision_revision);

ALTER TABLE rubric_revisions ENABLE ROW LEVEL SECURITY;;

ALTER TABLE rubric_revisions FORCE ROW LEVEL SECURITY;;

DROP POLICY IF EXISTS rubric_revisions_tenant_isolation ON rubric_revisions;;

CREATE POLICY rubric_revisions_tenant_isolation ON rubric_revisions FOR ALL TO seap_app_role USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);;

ALTER TABLE rubric_criteria ENABLE ROW LEVEL SECURITY;;

ALTER TABLE rubric_criteria FORCE ROW LEVEL SECURITY;;

DROP POLICY IF EXISTS rubric_criteria_tenant_isolation ON rubric_criteria;;

CREATE POLICY rubric_criteria_tenant_isolation ON rubric_criteria FOR ALL TO seap_app_role USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);;

ALTER TABLE evidence ENABLE ROW LEVEL SECURITY;;

ALTER TABLE evidence FORCE ROW LEVEL SECURITY;;

DROP POLICY IF EXISTS evidence_tenant_isolation ON evidence;;

CREATE POLICY evidence_tenant_isolation ON evidence FOR ALL TO seap_app_role USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);;

ALTER TABLE score_proposals ENABLE ROW LEVEL SECURITY;;

ALTER TABLE score_proposals FORCE ROW LEVEL SECURITY;;

DROP POLICY IF EXISTS score_proposals_tenant_isolation ON score_proposals;;

CREATE POLICY score_proposals_tenant_isolation ON score_proposals FOR ALL TO seap_app_role USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);;

ALTER TABLE score_proposal_evidence ENABLE ROW LEVEL SECURITY;;

ALTER TABLE score_proposal_evidence FORCE ROW LEVEL SECURITY;;

DROP POLICY IF EXISTS score_proposal_evidence_tenant_isolation ON score_proposal_evidence;;

CREATE POLICY score_proposal_evidence_tenant_isolation ON score_proposal_evidence FOR ALL TO seap_app_role USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);;

ALTER TABLE review_decisions ENABLE ROW LEVEL SECURITY;;

ALTER TABLE review_decisions FORCE ROW LEVEL SECURITY;;

DROP POLICY IF EXISTS review_decisions_tenant_isolation ON review_decisions;;

CREATE POLICY review_decisions_tenant_isolation ON review_decisions FOR ALL TO seap_app_role USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);;

REVOKE ALL ON rubric_revisions FROM seap_app_role;;

GRANT SELECT, INSERT ON rubric_revisions TO seap_app_role;;

REVOKE UPDATE, DELETE, TRUNCATE ON rubric_revisions FROM seap_app_role;;

REVOKE ALL ON rubric_criteria FROM seap_app_role;;

GRANT SELECT, INSERT ON rubric_criteria TO seap_app_role;;

REVOKE UPDATE, DELETE, TRUNCATE ON rubric_criteria FROM seap_app_role;;

REVOKE ALL ON evidence FROM seap_app_role;;

GRANT SELECT, INSERT ON evidence TO seap_app_role;;

REVOKE UPDATE, DELETE, TRUNCATE ON evidence FROM seap_app_role;;

REVOKE ALL ON score_proposals FROM seap_app_role;;

GRANT SELECT, INSERT ON score_proposals TO seap_app_role;;

REVOKE UPDATE, DELETE, TRUNCATE ON score_proposals FROM seap_app_role;;

REVOKE ALL ON score_proposal_evidence FROM seap_app_role;;

GRANT SELECT, INSERT ON score_proposal_evidence TO seap_app_role;;

REVOKE UPDATE, DELETE, TRUNCATE ON score_proposal_evidence FROM seap_app_role;;

REVOKE ALL ON review_decisions FROM seap_app_role;;

GRANT SELECT, INSERT ON review_decisions TO seap_app_role;;

REVOKE UPDATE, DELETE, TRUNCATE ON review_decisions FROM seap_app_role;;

UPDATE alembic_version SET version_num='003_flr_run01_hitl_foundation' WHERE alembic_version.version_num = '002_g1_auth_identity_and_rls';

-- Running upgrade 003_flr_run01_hitl_foundation -> 004_flr_run02_feedback_ledger

CREATE TABLE feedback_events (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    tenant_id UUID NOT NULL, 
    submission_id UUID NOT NULL, 
    run_id UUID NOT NULL, 
    proposal_id UUID NOT NULL, 
    review_decision_id UUID NOT NULL, 
    criterion_id UUID NOT NULL, 
    rubric_revision_id UUID NOT NULL, 
    review_action VARCHAR(32) NOT NULL, 
    ai_value NUMERIC(5, 2), 
    human_value NUMERIC(5, 2), 
    ai_confidence NUMERIC(3, 2), 
    model_revision VARCHAR(100) NOT NULL, 
    prompt_revision VARCHAR(100), 
    input_revision VARCHAR(100) DEFAULT 'v1' NOT NULL, 
    proposal_revision INTEGER DEFAULT 1 NOT NULL, 
    decision_revision INTEGER NOT NULL, 
    config_hash CHAR(64) NOT NULL, 
    trace_id VARCHAR(128), 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT fk_feedback_events_tenant_decision FOREIGN KEY(tenant_id, review_decision_id) REFERENCES review_decisions (tenant_id, id) ON DELETE RESTRICT, 
    CONSTRAINT fk_feedback_events_tenant_proposal FOREIGN KEY(tenant_id, proposal_id, run_id, criterion_id, rubric_revision_id) REFERENCES score_proposals (tenant_id, id, run_id, criterion_id, rubric_revision_id) ON DELETE RESTRICT, 
    CONSTRAINT fk_feedback_events_tenant_submission FOREIGN KEY(tenant_id, submission_id) REFERENCES submissions (tenant_id, id) ON DELETE RESTRICT, 
    CONSTRAINT uq_feedback_events_tenant_id UNIQUE (tenant_id, id), 
    CONSTRAINT uq_feedback_events_tenant_decision UNIQUE (tenant_id, review_decision_id), 
    CONSTRAINT chk_feedback_events_action CHECK (review_action IN ('ACCEPT', 'REJECT', 'OVERRIDE')), 
    CONSTRAINT chk_feedback_events_confidence CHECK (ai_confidence IS NULL OR (ai_confidence >= 0.0 AND ai_confidence <= 1.0)), 
    CONSTRAINT chk_feedback_events_accept CHECK (review_action != 'ACCEPT' OR ((ai_value IS NULL AND human_value IS NULL) OR (ai_value IS NOT NULL AND human_value IS NOT NULL AND ai_value = human_value))), 
    CONSTRAINT chk_feedback_events_reject CHECK (review_action != 'REJECT' OR (human_value IS NULL)), 
    CONSTRAINT chk_feedback_events_override CHECK (review_action != 'OVERRIDE' OR (human_value IS NOT NULL))
);

CREATE INDEX idx_feedback_events_tenant_proposal ON feedback_events (tenant_id, proposal_id);

CREATE INDEX idx_feedback_events_tenant_run ON feedback_events (tenant_id, run_id);

CREATE INDEX idx_feedback_events_tenant_created ON feedback_events (tenant_id, created_at);

CREATE TABLE feedback_annotations (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    tenant_id UUID NOT NULL, 
    feedback_event_id UUID NOT NULL, 
    expected_revision INTEGER NOT NULL, 
    annotation_revision INTEGER NOT NULL, 
    stage VARCHAR(32), 
    error_type VARCHAR(32), 
    reason_code VARCHAR(64), 
    reviewer_comment TEXT, 
    verification_status VARCHAR(32) NOT NULL, 
    actor_id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT fk_feedback_annotations_tenant_event FOREIGN KEY(tenant_id, feedback_event_id) REFERENCES feedback_events (tenant_id, id) ON DELETE RESTRICT, 
    CONSTRAINT fk_feedback_annotations_tenant_actor FOREIGN KEY(tenant_id, actor_id) REFERENCES users (tenant_id, id) ON DELETE RESTRICT, 
    CONSTRAINT uq_feedback_annotations_tenant_id UNIQUE (tenant_id, id), 
    CONSTRAINT uq_feedback_annotations_tenant_event_rev UNIQUE (tenant_id, feedback_event_id, annotation_revision), 
    CONSTRAINT chk_feedback_annotations_expected_rev CHECK (expected_revision >= 0), 
    CONSTRAINT chk_feedback_annotations_revision CHECK (annotation_revision = expected_revision + 1), 
    CONSTRAINT chk_feedback_annotations_stage CHECK (stage IS NULL OR stage IN ('AUDIO_QA', 'ASR', 'ALIGNMENT', 'EVIDENCE', 'RETRIEVAL', 'RUBRIC_CONTEXT', 'SCORING', 'CONFIDENCE', 'SYSTEM', 'UNKNOWN')), 
    CONSTRAINT chk_feedback_annotations_error_type CHECK (error_type IS NULL OR error_type IN ('FALSE_POSITIVE', 'FALSE_NEGATIVE', 'WRONG_VALUE', 'WRONG_SPAN', 'WRONG_CRITERION', 'MISSING_CONTEXT', 'STALE_CONTEXT', 'UNSUPPORTED_GROUNDING', 'CALIBRATION_ERROR', 'OTHER')), 
    CONSTRAINT chk_feedback_annotations_status CHECK (verification_status IN ('RAW', 'REVIEWED', 'ADJUDICATED', 'EXCLUDED')), 
    CONSTRAINT chk_feedback_annotations_excluded_reason CHECK (verification_status != 'EXCLUDED' OR (reviewer_comment IS NOT NULL AND length(trim(reviewer_comment)) > 0))
);

CREATE INDEX idx_feedback_annotations_tenant_event ON feedback_annotations (tenant_id, feedback_event_id, annotation_revision);

CREATE INDEX idx_feedback_annotations_tenant_status ON feedback_annotations (tenant_id, verification_status);

ALTER TABLE feedback_events ENABLE ROW LEVEL SECURITY;;

ALTER TABLE feedback_events FORCE ROW LEVEL SECURITY;;

DROP POLICY IF EXISTS feedback_events_tenant_isolation ON feedback_events;;

CREATE POLICY feedback_events_tenant_isolation ON feedback_events FOR ALL TO seap_app_role USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);;

ALTER TABLE feedback_annotations ENABLE ROW LEVEL SECURITY;;

ALTER TABLE feedback_annotations FORCE ROW LEVEL SECURITY;;

DROP POLICY IF EXISTS feedback_annotations_tenant_isolation ON feedback_annotations;;

CREATE POLICY feedback_annotations_tenant_isolation ON feedback_annotations FOR ALL TO seap_app_role USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);;

REVOKE ALL ON feedback_events FROM seap_app_role;;

GRANT SELECT, INSERT ON feedback_events TO seap_app_role;;

REVOKE UPDATE, DELETE, TRUNCATE ON feedback_events FROM seap_app_role;;

REVOKE ALL ON feedback_annotations FROM seap_app_role;;

GRANT SELECT, INSERT ON feedback_annotations TO seap_app_role;;

REVOKE UPDATE, DELETE, TRUNCATE ON feedback_annotations FROM seap_app_role;;

UPDATE alembic_version SET version_num='004_flr_run02_feedback_ledger' WHERE alembic_version.version_num = '003_flr_run01_hitl_foundation';

-- Running upgrade 004_flr_run02_feedback_ledger -> 005_flr_run02b_integrity_fixes

ALTER TABLE feedback_events ALTER COLUMN input_revision DROP DEFAULT;
        ALTER TABLE feedback_events ALTER COLUMN input_revision TYPE INTEGER USING (
            CASE 
                WHEN input_revision ~ '^[0-9]+$' THEN input_revision::INTEGER
                WHEN input_revision ~ '^v[0-9]+$' THEN substring(input_revision from 2)::INTEGER
                ELSE 1
            END
        );
        ALTER TABLE feedback_events ALTER COLUMN input_revision SET DEFAULT 1;;

ALTER TABLE feedback_annotations DROP CONSTRAINT chk_feedback_annotations_status;

ALTER TABLE feedback_annotations ADD CONSTRAINT chk_feedback_annotations_status CHECK (verification_status IN ('REVIEWED', 'ADJUDICATED', 'EXCLUDED'));

ALTER TABLE feedback_annotations ADD CONSTRAINT chk_feedback_annotations_other_comment CHECK (error_type != 'OTHER' OR (reviewer_comment IS NOT NULL AND length(trim(reviewer_comment)) > 0));

UPDATE alembic_version SET version_num='005_flr_run02b_integrity_fixes' WHERE alembic_version.version_num = '004_flr_run02_feedback_ledger';

-- Running upgrade 005_flr_run02b_integrity_fixes -> 006_flr_run02c_provenance_hardening

ALTER TABLE "alembic_version" ALTER COLUMN version_num TYPE VARCHAR(64);;

DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM feedback_events WHERE input_revision < 1 OR input_revision IS NULL
            ) THEN
                RAISE EXCEPTION 'Preflight failed: feedback_events contains non-positive or null input_revision (< 1)';
            END IF;
        END $$;;

ALTER TABLE feedback_events ADD CONSTRAINT chk_feedback_events_input_revision CHECK (input_revision >= 1);

UPDATE alembic_version SET version_num='006_flr_run02c_provenance_hardening' WHERE alembic_version.version_num = '005_flr_run02b_integrity_fixes';

-- Running upgrade 006_flr_run02c_provenance_hardening -> 007_rubric_levels_rules_and_reports

CREATE TABLE rubric_levels (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    tenant_id UUID NOT NULL, 
    criterion_id UUID NOT NULL, 
    rubric_revision_id UUID NOT NULL, 
    level_name VARCHAR(50) NOT NULL, 
    score_min NUMERIC(5, 2) NOT NULL, 
    score_max NUMERIC(5, 2) NOT NULL, 
    score_points NUMERIC(5, 2) NOT NULL, 
    descriptor TEXT NOT NULL, 
    ordinal_position INTEGER NOT NULL, 
    CONSTRAINT pk_rubric_levels PRIMARY KEY (id), 
    CONSTRAINT uq_rubric_levels_tenant_id UNIQUE (tenant_id, id), 
    CONSTRAINT uq_rubric_levels_tenant_id_criterion_rubric_revision UNIQUE (tenant_id, id, criterion_id, rubric_revision_id), 
    CONSTRAINT uq_rubric_levels_tenant_criterion_rubric_level UNIQUE (tenant_id, criterion_id, rubric_revision_id, level_name), 
    CONSTRAINT uq_rubric_levels_tenant_criterion_rubric_ordinal UNIQUE (tenant_id, criterion_id, rubric_revision_id, ordinal_position), 
    CONSTRAINT fk_rubric_levels_tenant_criterion_rubric FOREIGN KEY(tenant_id, criterion_id, rubric_revision_id) REFERENCES rubric_criteria (tenant_id, id, rubric_revision_id) ON DELETE RESTRICT, 
    CONSTRAINT chk_rubric_levels_score_bounds CHECK (score_min <= score_max), 
    CONSTRAINT chk_rubric_levels_score_points CHECK (score_points >= score_min AND score_points <= score_max), 
    CONSTRAINT chk_rubric_levels_ordinal CHECK (ordinal_position >= 1), 
    CONSTRAINT chk_rubric_levels_name CHECK (level_name IN ('EXCELLENT','GOOD','SATISFACTORY','NEEDS_IMPROVEMENT'))
);

CREATE TABLE observable_rules (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    tenant_id UUID NOT NULL, 
    criterion_id UUID NOT NULL, 
    rubric_revision_id UUID NOT NULL, 
    level_id UUID, 
    rule_code VARCHAR(32) NOT NULL, 
    feature_type VARCHAR(100) NOT NULL, 
    threshold_condition TEXT NOT NULL, 
    parameters_json JSONB DEFAULT '{}'::jsonb NOT NULL, 
    rule_version VARCHAR(32) DEFAULT 'v1.0' NOT NULL, 
    CONSTRAINT pk_observable_rules PRIMARY KEY (id), 
    CONSTRAINT uq_observable_rules_tenant_id UNIQUE (tenant_id, id), 
    CONSTRAINT uq_observable_rules_tenant_rubric_criterion_code UNIQUE (tenant_id, rubric_revision_id, criterion_id, rule_code), 
    CONSTRAINT fk_observable_rules_tenant_criterion_rubric FOREIGN KEY(tenant_id, criterion_id, rubric_revision_id) REFERENCES rubric_criteria (tenant_id, id, rubric_revision_id) ON DELETE RESTRICT, 
    CONSTRAINT fk_observable_rules_tenant_level_lineage FOREIGN KEY(tenant_id, level_id, criterion_id, rubric_revision_id) REFERENCES rubric_levels (tenant_id, id, criterion_id, rubric_revision_id) ON DELETE RESTRICT, 
    CONSTRAINT chk_observable_rules_code CHECK (rule_code IN ('OBS-RULE-01','OBS-RULE-02','OBS-RULE-03','OBS-RULE-04','OBS-RULE-05','OBS-RULE-06','OBS-RULE-07','OBS-RULE-08')), 
    CONSTRAINT chk_observable_rules_parameters_object CHECK (jsonb_typeof(parameters_json) = 'object'), 
    CONSTRAINT chk_observable_rules_version CHECK (length(trim(rule_version)) > 0)
);

CREATE INDEX idx_observable_rules_tenant_criterion_rubric_code ON observable_rules (tenant_id, criterion_id, rubric_revision_id, rule_code);

CREATE TABLE assessment_reports (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    tenant_id UUID NOT NULL, 
    submission_id UUID NOT NULL, 
    run_id UUID NOT NULL, 
    report_version INTEGER NOT NULL, 
    is_latest BOOLEAN DEFAULT false NOT NULL, 
    content_sha256 CHAR(64) NOT NULL, 
    storage_ref VARCHAR(1024) NOT NULL, 
    provenance_json JSONB DEFAULT '{}'::jsonb NOT NULL, 
    published_by UUID NOT NULL, 
    published_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, 
    CONSTRAINT pk_assessment_reports PRIMARY KEY (id), 
    CONSTRAINT uq_assessment_reports_tenant_id UNIQUE (tenant_id, id), 
    CONSTRAINT uq_assessment_reports_tenant_submission_version UNIQUE (tenant_id, submission_id, report_version), 
    CONSTRAINT fk_assessment_reports_tenant_submission FOREIGN KEY(tenant_id, submission_id) REFERENCES submissions (tenant_id, id) ON DELETE RESTRICT, 
    CONSTRAINT fk_assessment_reports_tenant_run FOREIGN KEY(tenant_id, run_id) REFERENCES pipeline_runs (tenant_id, id) ON DELETE RESTRICT, 
    CONSTRAINT fk_assessment_reports_tenant_publisher FOREIGN KEY(tenant_id, published_by) REFERENCES users (tenant_id, id) ON DELETE RESTRICT, 
    CONSTRAINT chk_assessment_reports_version CHECK (report_version >= 1), 
    CONSTRAINT chk_assessment_reports_content_sha256_format CHECK (content_sha256 ~ '^[0-9a-f]{64}$'), 
    CONSTRAINT chk_assessment_reports_content_sha256_nonzero CHECK (content_sha256 <> repeat('0',64)), 
    CONSTRAINT chk_assessment_reports_provenance_object CHECK (jsonb_typeof(provenance_json) = 'object')
);

CREATE UNIQUE INDEX uq_assessment_reports_one_latest ON assessment_reports (tenant_id, submission_id) WHERE is_latest = true;

ALTER TABLE rubric_levels ENABLE ROW LEVEL SECURITY;

ALTER TABLE rubric_levels FORCE ROW LEVEL SECURITY;

CREATE POLICY rubric_levels_tenant_isolation ON rubric_levels FOR ALL TO seap_app_role USING (
tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid
) WITH CHECK (
tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid
);

ALTER TABLE observable_rules ENABLE ROW LEVEL SECURITY;

ALTER TABLE observable_rules FORCE ROW LEVEL SECURITY;

CREATE POLICY observable_rules_tenant_isolation ON observable_rules FOR ALL TO seap_app_role USING (
tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid
) WITH CHECK (
tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid
);

ALTER TABLE assessment_reports ENABLE ROW LEVEL SECURITY;

ALTER TABLE assessment_reports FORCE ROW LEVEL SECURITY;

CREATE POLICY assessment_reports_tenant_isolation ON assessment_reports FOR ALL TO seap_app_role USING (
tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid
) WITH CHECK (
tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid
);

REVOKE ALL ON rubric_levels FROM seap_app_role;

GRANT SELECT, INSERT ON rubric_levels TO seap_app_role;

REVOKE UPDATE, DELETE, TRUNCATE ON rubric_levels FROM seap_app_role;

REVOKE ALL ON observable_rules FROM seap_app_role;

GRANT SELECT, INSERT ON observable_rules TO seap_app_role;

REVOKE UPDATE, DELETE, TRUNCATE ON observable_rules FROM seap_app_role;

REVOKE ALL ON assessment_reports FROM seap_app_role;

GRANT SELECT, INSERT ON assessment_reports TO seap_app_role;

REVOKE UPDATE, DELETE, TRUNCATE ON assessment_reports FROM seap_app_role;

GRANT UPDATE (is_latest) ON assessment_reports TO seap_app_role;

CREATE OR REPLACE VIEW v_submission_latest_review
        WITH (security_invoker = true) AS
        WITH latest_runs AS (
            SELECT DISTINCT ON (pr.tenant_id, pr.submission_id)
                   pr.tenant_id, pr.submission_id, pr.id AS run_id,
                   pr.input_revision, pr.config_hash, pr.rubric_revision_id,
                   pr.status AS run_status, pr.created_at AS run_created_at
            FROM pipeline_runs pr
            ORDER BY pr.tenant_id, pr.submission_id,
                     pr.input_revision DESC, pr.created_at DESC
        ),
        latest_decisions AS (
            SELECT DISTINCT ON (rd.tenant_id, rd.proposal_id)
                   rd.tenant_id, rd.proposal_id, rd.action
            FROM review_decisions rd
            ORDER BY rd.tenant_id, rd.proposal_id, rd.decision_revision DESC
        ),
        decision_counts AS (
            SELECT sp.tenant_id, sp.run_id,
                   count(*) FILTER (WHERE ld.action = 'ACCEPT') AS accept_count,
                   count(*) FILTER (WHERE ld.action = 'OVERRIDE') AS override_count,
                   count(*) FILTER (WHERE ld.action = 'REJECT') AS reject_count
            FROM score_proposals sp
            JOIN latest_decisions ld
              ON ld.tenant_id = sp.tenant_id AND ld.proposal_id = sp.id
            GROUP BY sp.tenant_id, sp.run_id
        ),
        latest_reports AS (
            SELECT ar.tenant_id, ar.submission_id, ar.id AS latest_report_id,
                   ar.report_version, ar.content_sha256, ar.published_at
            FROM assessment_reports ar
            WHERE ar.is_latest = true
        )
        SELECT s.tenant_id, s.id AS submission_id, s.student_id,
               s.status AS submission_status, s.created_at AS submission_created_at,
               lr.run_id, lr.input_revision, lr.config_hash, lr.rubric_revision_id,
               lr.run_status, lr.run_created_at,
               COALESCE(dc.accept_count, 0) AS accept_count,
               COALESCE(dc.override_count, 0) AS override_count,
               COALESCE(dc.reject_count, 0) AS reject_count,
               rep.latest_report_id, rep.report_version, rep.content_sha256, rep.published_at
        FROM submissions s
        LEFT JOIN latest_runs lr
          ON lr.tenant_id = s.tenant_id AND lr.submission_id = s.id
        LEFT JOIN decision_counts dc
          ON dc.tenant_id = lr.tenant_id AND dc.run_id = lr.run_id
        LEFT JOIN latest_reports rep
          ON rep.tenant_id = s.tenant_id AND rep.submission_id = s.id;

GRANT SELECT ON v_submission_latest_review TO seap_app_role;

CREATE OR REPLACE VIEW v_override_rate_by_criterion
        WITH (security_invoker = true) AS
        WITH latest_decisions AS (
            SELECT DISTINCT ON (rd.tenant_id, rd.proposal_id)
                   rd.tenant_id, rd.proposal_id, rd.action
            FROM review_decisions rd
            ORDER BY rd.tenant_id, rd.proposal_id, rd.decision_revision DESC
        ),
        aggregates AS (
            SELECT sp.tenant_id, sp.rubric_revision_id, sp.criterion_id,
                   rc.criterion_key, rc.title,
                   count(*) AS total_proposals,
                   count(ld.action) AS reviewed_proposals,
                   count(*) FILTER (WHERE ld.action = 'ACCEPT') AS accept_count,
                   count(*) FILTER (WHERE ld.action = 'REJECT') AS reject_count,
                   count(*) FILTER (WHERE ld.action = 'OVERRIDE') AS override_count
            FROM score_proposals sp
            JOIN rubric_criteria rc
              ON rc.tenant_id = sp.tenant_id
             AND rc.id = sp.criterion_id
             AND rc.rubric_revision_id = sp.rubric_revision_id
            LEFT JOIN latest_decisions ld
              ON ld.tenant_id = sp.tenant_id AND ld.proposal_id = sp.id
            GROUP BY sp.tenant_id, sp.rubric_revision_id, sp.criterion_id,
                     rc.criterion_key, rc.title
        )
        SELECT tenant_id, rubric_revision_id, criterion_id, criterion_key, title,
               total_proposals, reviewed_proposals, accept_count, reject_count,
               override_count,
               override_count::numeric / NULLIF(reviewed_proposals, 0) AS override_rate,
               accept_count::numeric / NULLIF(reviewed_proposals, 0) AS accept_rate
        FROM aggregates;

GRANT SELECT ON v_override_rate_by_criterion TO seap_app_role;

CREATE OR REPLACE VIEW v_evidence_provenance_chain
        WITH (security_invoker = true) AS
        WITH latest_decisions AS (
            SELECT DISTINCT ON (rd.tenant_id, rd.proposal_id)
                   rd.tenant_id, rd.proposal_id, rd.id AS latest_decision_id,
                   rd.action AS review_action, rd.final_value
            FROM review_decisions rd
            ORDER BY rd.tenant_id, rd.proposal_id, rd.decision_revision DESC
        ),
        latest_reports AS (
            SELECT ar.tenant_id, ar.submission_id, ar.id AS latest_report_id,
                   ar.report_version, ar.content_sha256 AS report_content_sha256
            FROM assessment_reports ar
            WHERE ar.is_latest = true
        )
        SELECT s.tenant_id, s.id AS submission_id, pr.id AS run_id,
               pr.input_revision, pr.config_hash, sp.rubric_revision_id,
               sp.criterion_id, rc.criterion_key, sp.id AS proposal_id,
               sp.proposed_value, sp.status AS proposal_status,
               ev.id AS evidence_id, ev.evidence_type, ev.status AS evidence_status,
               ev.method_revision, ev.audio_start_ms, ev.audio_end_ms,
               ev.coverage_scope, ld.latest_decision_id, ld.review_action,
               ld.final_value, lr.latest_report_id, lr.report_version,
               lr.report_content_sha256
        FROM submissions s
        JOIN pipeline_runs pr
          ON pr.tenant_id = s.tenant_id AND pr.submission_id = s.id
        JOIN score_proposals sp
          ON sp.tenant_id = pr.tenant_id AND sp.run_id = pr.id
        JOIN rubric_criteria rc
          ON rc.tenant_id = sp.tenant_id
         AND rc.id = sp.criterion_id
         AND rc.rubric_revision_id = sp.rubric_revision_id
        JOIN score_proposal_evidence spe
          ON spe.tenant_id = sp.tenant_id
         AND spe.proposal_id = sp.id
         AND spe.run_id = sp.run_id
         AND spe.criterion_id = sp.criterion_id
         AND spe.rubric_revision_id = sp.rubric_revision_id
        JOIN evidence ev
          ON ev.tenant_id = spe.tenant_id
         AND ev.id = spe.evidence_id
         AND ev.run_id = spe.run_id
         AND ev.criterion_id = spe.criterion_id
         AND ev.rubric_revision_id = spe.rubric_revision_id
        LEFT JOIN latest_decisions ld
          ON ld.tenant_id = sp.tenant_id AND ld.proposal_id = sp.id
        LEFT JOIN latest_reports lr
          ON lr.tenant_id = s.tenant_id AND lr.submission_id = s.id;

GRANT SELECT ON v_evidence_provenance_chain TO seap_app_role;

UPDATE alembic_version SET version_num='007_rubric_levels_rules_and_reports' WHERE alembic_version.version_num = '006_flr_run02c_provenance_hardening';

COMMIT;

