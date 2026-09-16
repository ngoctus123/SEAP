"""Auth Identity Mapping and Row-Level Security (RLS) Schema

Revision ID: 002_g1_auth_identity_and_rls
Revises: 001_g1_core_schema
Create Date: 2026-09-08 10:00:00.000000 UTC

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '002_g1_auth_identity_and_rls'
down_revision: Union[str, None] = '001_g1_core_schema'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 0. Add is_active column to users table for identity resolution
    op.add_column('users', sa.Column('is_active', sa.Boolean(), server_default=sa.text('true'), nullable=False))

    # 1. User Identities Table
    op.create_table(
        'user_identities',
        sa.Column('id', postgresql.UUID(as_uuid=True), server_default=sa.text('gen_random_uuid()'), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('issuer', sa.String(100), nullable=False),
        sa.Column('subject', sa.String(255), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.ForeignKeyConstraint(
            ['tenant_id', 'user_id'],
            ['users.tenant_id', 'users.id'],
            name='fk_user_identities_tenant_user',
            ondelete='CASCADE'
        ),
        sa.UniqueConstraint('tenant_id', 'issuer', 'subject', name='uq_user_identities_tenant_issuer_sub'),
        sa.UniqueConstraint('tenant_id', 'id', name='uq_user_identities_tenant_id'),
    )
    op.create_index('idx_user_identities_lookup', 'user_identities', ['tenant_id', 'issuer', 'subject'])

    # 2. Reviewer Assignments Table
    op.create_table(
        'reviewer_assignments',
        sa.Column('id', postgresql.UUID(as_uuid=True), server_default=sa.text('gen_random_uuid()'), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('submission_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('reviewer_user_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('assigned_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.ForeignKeyConstraint(
            ['tenant_id', 'submission_id'],
            ['submissions.tenant_id', 'submissions.id'],
            name='fk_reviewer_assignments_tenant_submission',
            ondelete='CASCADE'
        ),
        sa.ForeignKeyConstraint(
            ['tenant_id', 'reviewer_user_id'],
            ['users.tenant_id', 'users.id'],
            name='fk_reviewer_assignments_tenant_user',
            ondelete='CASCADE'
        ),
        sa.UniqueConstraint('tenant_id', 'submission_id', 'reviewer_user_id', name='uq_reviewer_assignments_tenant_submission_user'),
        sa.UniqueConstraint('tenant_id', 'id', name='uq_reviewer_assignments_tenant_id'),
    )
    op.create_index('idx_reviewer_assignments_lookup', 'reviewer_assignments', ['tenant_id', 'submission_id', 'reviewer_user_id'])

    # 3. Row-Level Security (RLS) Policies across all 12 tables
    # 3.1 Tenants table (isolated to current tenant id)
    op.execute('ALTER TABLE tenants ENABLE ROW LEVEL SECURITY;')
    op.execute('DROP POLICY IF EXISTS tenants_tenant_isolation ON tenants;')
    op.execute(
        "CREATE POLICY tenants_tenant_isolation ON tenants "
        "FOR SELECT TO seap_app_role "
        "USING (id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);"
    )

    # 3.2 Standard tenant_id tables
    rls_tables = [
        'users',
        'submissions',
        'upload_sessions',
        'audio_assets',
        'pipeline_runs',
        'stage_executions',
        'user_identities',
        'reviewer_assignments',
        'audit_events',
        'outbox_events',
        'inbox_events',
    ]
    for tbl in rls_tables:
        op.execute(f'ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;')
        op.execute(f'DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};')
        op.execute(
            f"CREATE POLICY {tbl}_tenant_isolation ON {tbl} "
            f"FOR ALL TO seap_app_role "
            f"USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid) "
            f"WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);"
        )

    # 4. Grants for seap_app_role on new tables
    op.execute('GRANT SELECT, INSERT, UPDATE, DELETE ON user_identities TO seap_app_role;')
    op.execute('GRANT SELECT, INSERT, UPDATE, DELETE ON reviewer_assignments TO seap_app_role;')


def downgrade() -> None:
    # 1. Drop RLS Policies & Disable RLS
    op.execute('DROP POLICY IF EXISTS tenants_tenant_isolation ON tenants;')
    op.execute('ALTER TABLE tenants DISABLE ROW LEVEL SECURITY;')

    rls_tables = [
        'users',
        'submissions',
        'upload_sessions',
        'audio_assets',
        'pipeline_runs',
        'stage_executions',
        'user_identities',
        'reviewer_assignments',
        'audit_events',
        'outbox_events',
        'inbox_events',
    ]
    for tbl in rls_tables:
        op.execute(f'DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};')
        op.execute(f'ALTER TABLE {tbl} DISABLE ROW LEVEL SECURITY;')

    # 2. Drop Tables
    op.drop_index('idx_reviewer_assignments_lookup', table_name='reviewer_assignments')
    op.drop_table('reviewer_assignments')
    op.drop_index('idx_user_identities_lookup', table_name='user_identities')
    op.drop_table('user_identities')

    # 3. Drop is_active column
    op.drop_column('users', 'is_active')
