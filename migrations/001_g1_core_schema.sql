-- ==============================================================================
-- SEAP Initial Core Database Schema (Gate 1 Baseline)
-- Revision: 001_g1_core_schema
-- Target Database: PostgreSQL 16.x
-- Constraints: Multi-Tenant Composite Foreign Keys, Outbox, Inbox Dedup, Lease/Fencing
-- ==============================================================================

-- Enable UUID Extension
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- 1. Tenants Table
CREATE TABLE IF NOT EXISTS tenants (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 2. Users Table
CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    email VARCHAR(255) NOT NULL,
    role VARCHAR(50) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_users_tenant_email UNIQUE (tenant_id, email),
    CONSTRAINT uq_users_tenant_id UNIQUE (tenant_id, id)
);

-- 3. Submissions Table
-- Contract: student_id is an external identifier issued by student_identity_issuer
-- (e.g., local_sis, canvas_lms), scoped per tenant_id.
-- It is NOT a foreign key to users because students do not have direct DB user accounts.
CREATE TABLE IF NOT EXISTS submissions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    student_id VARCHAR(100) NOT NULL,
    student_identity_issuer VARCHAR(100) NOT NULL DEFAULT 'local_sis',
    status VARCHAR(50) NOT NULL DEFAULT 'UPLOADING',
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_submissions_tenant_id UNIQUE (tenant_id, id)
);

CREATE INDEX IF NOT EXISTS idx_submissions_tenant_student ON submissions (tenant_id, student_identity_issuer, student_id);

-- 4. Upload Sessions Table
CREATE TABLE IF NOT EXISTS upload_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    submission_id UUID NOT NULL,
    object_key VARCHAR(512) NOT NULL,
    expected_bytes BIGINT NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    status VARCHAR(50) NOT NULL DEFAULT 'INITIATED',
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_upload_sessions_tenant_submission FOREIGN KEY (tenant_id, submission_id)
        REFERENCES submissions(tenant_id, id) ON DELETE CASCADE,
    CONSTRAINT uq_upload_sessions_tenant_id UNIQUE (tenant_id, id)
);

-- 5. Audio Assets Table
CREATE TABLE IF NOT EXISTS audio_assets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    submission_id UUID NOT NULL,
    object_key VARCHAR(512) NOT NULL,
    object_version VARCHAR(128) NOT NULL,
    sha256 CHAR(64) NOT NULL,
    byte_size BIGINT NOT NULL,
    duration_ms INTEGER NOT NULL,
    transform_revision INTEGER NOT NULL DEFAULT 1,
    source_asset_id UUID NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_audio_assets_tenant_submission FOREIGN KEY (tenant_id, submission_id)
        REFERENCES submissions(tenant_id, id) ON DELETE CASCADE,
    CONSTRAINT fk_audio_assets_tenant_source FOREIGN KEY (tenant_id, source_asset_id)
        REFERENCES audio_assets(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT uq_audio_assets_tenant_id UNIQUE (tenant_id, id)
);

-- 6. Pipeline Runs Table
CREATE TABLE IF NOT EXISTS pipeline_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    submission_id UUID NOT NULL,
    input_revision INTEGER NOT NULL DEFAULT 1,
    config_hash CHAR(64) NOT NULL,
    rubric_revision INTEGER NOT NULL DEFAULT 1,
    status VARCHAR(50) NOT NULL DEFAULT 'PROCESSING',
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_pipeline_runs_tenant_submission FOREIGN KEY (tenant_id, submission_id)
        REFERENCES submissions(tenant_id, id) ON DELETE CASCADE,
    CONSTRAINT uq_pipeline_runs_tenant_id UNIQUE (tenant_id, id)
);

-- 7. Stage Executions Table (with lease & fencing token)
CREATE TABLE IF NOT EXISTS stage_executions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    run_id UUID NOT NULL,
    stage_name VARCHAR(50) NOT NULL,
    status VARCHAR(50) NOT NULL DEFAULT 'PENDING',
    attempts INTEGER NOT NULL DEFAULT 0,
    fencing_token BIGINT NOT NULL DEFAULT 1,
    lease_until TIMESTAMPTZ NULL,
    worker_id VARCHAR(128) NULL,
    input_revision INTEGER NOT NULL DEFAULT 1,
    output_artifact_id VARCHAR(255) NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_stage_executions_tenant_run FOREIGN KEY (tenant_id, run_id)
        REFERENCES pipeline_runs(tenant_id, id) ON DELETE CASCADE,
    -- Critical Invariant: Exactly one execution record per tenant/run/stage/input_revision
    CONSTRAINT uq_stage_tenant_run_stage_revision UNIQUE (tenant_id, run_id, stage_name, input_revision),
    CONSTRAINT uq_stage_executions_tenant_id UNIQUE (tenant_id, id)
);

CREATE INDEX IF NOT EXISTS idx_stage_claims ON stage_executions (tenant_id, status, lease_until);

-- 8. Outbox Events Table
CREATE TABLE IF NOT EXISTS outbox_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    event_type VARCHAR(100) NOT NULL,
    aggregate_type VARCHAR(100) NOT NULL,
    aggregate_id UUID NOT NULL,
    payload JSONB NOT NULL,
    schema_version VARCHAR(20) NOT NULL DEFAULT '1.0.0',
    published_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_outbox_events_tenant_id UNIQUE (tenant_id, id)
);

CREATE INDEX IF NOT EXISTS idx_outbox_unpublished ON outbox_events (tenant_id, published_at, created_at);

-- 9. Inbox Events Table (Consumer Deduplication)
CREATE TABLE IF NOT EXISTS inbox_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    consumer_name VARCHAR(100) NOT NULL,
    event_id UUID NOT NULL,
    consumed_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    -- Critical Invariant: Unique per tenant + consumer + event_id
    CONSTRAINT uq_inbox_tenant_consumer_event UNIQUE (tenant_id, consumer_name, event_id),
    CONSTRAINT uq_inbox_events_tenant_id UNIQUE (tenant_id, id)
);

-- 10. Audit Events Table (Append-Only, Immutable Audit Trail)
CREATE TABLE IF NOT EXISTS audit_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    actor_id UUID NOT NULL,
    resource_id UUID NOT NULL,
    action VARCHAR(100) NOT NULL,
    previous_revision INTEGER NULL,
    new_revision INTEGER NOT NULL,
    trace_id VARCHAR(128) NOT NULL,
    chain_hash CHAR(64) NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_audit_events_tenant FOREIGN KEY (tenant_id)
        REFERENCES tenants(id) ON DELETE RESTRICT,
    CONSTRAINT fk_audit_events_tenant_actor FOREIGN KEY (tenant_id, actor_id)
        REFERENCES users(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT uq_audit_events_tenant_id UNIQUE (tenant_id, id)
);

-- ==============================================================================
-- Database Roles & Least-Privilege Grants
-- Audit log immutability: seap_app_role has SELECT and INSERT only on audit_events
-- seap_app_user is the operational runtime user assigned to seap_app_role
-- ==============================================================================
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

-- Grant operational DML to seap_app_role
GRANT SELECT, INSERT, UPDATE, DELETE ON tenants, users, submissions, upload_sessions,
    audio_assets, pipeline_runs, stage_executions, outbox_events, inbox_events
    TO seap_app_role;

-- Enforce immutability on audit_events: strictly SELECT and INSERT (NO UPDATE, NO DELETE, NO TRUNCATE)
REVOKE ALL ON audit_events FROM seap_app_role;
GRANT SELECT, INSERT ON audit_events TO seap_app_role;
REVOKE UPDATE, DELETE, TRUNCATE ON audit_events FROM seap_app_role;

-- Grant read-only to seap_audit_reader_role
GRANT SELECT ON audit_events TO seap_audit_reader_role;
