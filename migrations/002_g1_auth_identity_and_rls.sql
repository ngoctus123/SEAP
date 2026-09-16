-- ==============================================================================
-- SEAP Auth Identity Mapping and Row-Level Security (RLS) Schema
-- Revision: 002_g1_auth_identity_and_rls
-- Target Database: PostgreSQL 16.x
-- Constraints: Multi-Tenant Identity Mapping, Reviewer Scopes, Full RLS Protection
-- ==============================================================================

-- 0. Users Table Extension
-- Contract: is_active column is required by IdentityResolver for active-user checking.
ALTER TABLE users ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE;

-- 1. User Identities Table
-- Maps external authentication principal (issuer, subject) to internal tenant user account.
CREATE TABLE IF NOT EXISTS user_identities (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    user_id UUID NOT NULL,
    issuer VARCHAR(100) NOT NULL,
    subject VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_user_identities_tenant_user FOREIGN KEY (tenant_id, user_id)
        REFERENCES users(tenant_id, id) ON DELETE CASCADE,
    CONSTRAINT uq_user_identities_tenant_issuer_sub UNIQUE (tenant_id, issuer, subject),
    CONSTRAINT uq_user_identities_tenant_id UNIQUE (tenant_id, id)
);

CREATE INDEX IF NOT EXISTS idx_user_identities_lookup ON user_identities (tenant_id, issuer, subject);

-- 2. Reviewer Assignments Table
-- Explicitly grants a reviewer (instructor) scope to review a specific student submission.
CREATE TABLE IF NOT EXISTS reviewer_assignments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    submission_id UUID NOT NULL,
    reviewer_user_id UUID NOT NULL,
    assigned_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_reviewer_assignments_tenant_submission FOREIGN KEY (tenant_id, submission_id)
        REFERENCES submissions(tenant_id, id) ON DELETE CASCADE,
    CONSTRAINT fk_reviewer_assignments_tenant_user FOREIGN KEY (tenant_id, reviewer_user_id)
        REFERENCES users(tenant_id, id) ON DELETE CASCADE,
    CONSTRAINT uq_reviewer_assignments_tenant_submission_user UNIQUE (tenant_id, submission_id, reviewer_user_id),
    CONSTRAINT uq_reviewer_assignments_tenant_id UNIQUE (tenant_id, id)
);

CREATE INDEX IF NOT EXISTS idx_reviewer_assignments_lookup ON reviewer_assignments (tenant_id, submission_id, reviewer_user_id);

-- 3. Row-Level Security (RLS) Policies for seap_app_role across ALL 12 Sensitive Tables
-- Guarantees that even if an application query forgets WHERE tenant_id = ...,
-- the PostgreSQL engine strictly enforces tenant isolation at the kernel level.
-- Fail-closed: If seap.current_tenant_id is not set, NULLIF returns NULL,
-- evaluating to false for all rows (0 rows visible / returned).

-- 3.1 Tenants Table (App role can only see its current tenant row)
ALTER TABLE tenants ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenants_tenant_isolation ON tenants;
CREATE POLICY tenants_tenant_isolation ON tenants
    FOR SELECT
    TO seap_app_role
    USING (id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);

-- 3.2 Users Table (Isolated to current tenant)
ALTER TABLE users ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS users_tenant_isolation ON users;
CREATE POLICY users_tenant_isolation ON users
    FOR ALL
    TO seap_app_role
    USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);

-- 3.3 Submissions Table
ALTER TABLE submissions ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS submissions_tenant_isolation ON submissions;
CREATE POLICY submissions_tenant_isolation ON submissions
    FOR ALL
    TO seap_app_role
    USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);

-- 3.4 Upload Sessions Table
ALTER TABLE upload_sessions ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS upload_sessions_tenant_isolation ON upload_sessions;
CREATE POLICY upload_sessions_tenant_isolation ON upload_sessions
    FOR ALL
    TO seap_app_role
    USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);

-- 3.5 Audio Assets Table
ALTER TABLE audio_assets ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS audio_assets_tenant_isolation ON audio_assets;
CREATE POLICY audio_assets_tenant_isolation ON audio_assets
    FOR ALL
    TO seap_app_role
    USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);

-- 3.6 Pipeline Runs Table
ALTER TABLE pipeline_runs ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS pipeline_runs_tenant_isolation ON pipeline_runs;
CREATE POLICY pipeline_runs_tenant_isolation ON pipeline_runs
    FOR ALL
    TO seap_app_role
    USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);

-- 3.7 Stage Executions Table
ALTER TABLE stage_executions ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS stage_executions_tenant_isolation ON stage_executions;
CREATE POLICY stage_executions_tenant_isolation ON stage_executions
    FOR ALL
    TO seap_app_role
    USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);

-- 3.8 User Identities Table
ALTER TABLE user_identities ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS user_identities_tenant_isolation ON user_identities;
CREATE POLICY user_identities_tenant_isolation ON user_identities
    FOR ALL
    TO seap_app_role
    USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);

-- 3.9 Reviewer Assignments Table
ALTER TABLE reviewer_assignments ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS reviewer_assignments_tenant_isolation ON reviewer_assignments;
CREATE POLICY reviewer_assignments_tenant_isolation ON reviewer_assignments
    FOR ALL
    TO seap_app_role
    USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);

-- 3.10 Audit Events Table (Append-Only with Tenant Read & Insert Isolation)
ALTER TABLE audit_events ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS audit_events_tenant_isolation ON audit_events;
CREATE POLICY audit_events_tenant_isolation ON audit_events
    FOR ALL
    TO seap_app_role
    USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);

-- 3.11 Outbox Events Table (Tenant Isolation)
ALTER TABLE outbox_events ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS outbox_events_tenant_isolation ON outbox_events;
CREATE POLICY outbox_events_tenant_isolation ON outbox_events
    FOR ALL
    TO seap_app_role
    USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);

-- 3.12 Inbox Events Table (Tenant Isolation)
ALTER TABLE inbox_events ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS inbox_events_tenant_isolation ON inbox_events;
CREATE POLICY inbox_events_tenant_isolation ON inbox_events
    FOR ALL
    TO seap_app_role
    USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);

-- 4. Permissions Grants for seap_app_role on New Tables
GRANT SELECT, INSERT, UPDATE, DELETE ON user_identities TO seap_app_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON reviewer_assignments TO seap_app_role;
