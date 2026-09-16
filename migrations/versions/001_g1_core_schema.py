"""Initial Core Schema with Multi-Tenant Constraints and Outbox/Inbox

Revision ID: 001_g1_core_schema
Revises: 
Create Date: 2026-09-08 07:00:00.000000 UTC

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '001_g1_core_schema'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 0. Enable UUID Extension
    op.execute('CREATE EXTENSION IF NOT EXISTS "pgcrypto";')

    # 1. Tenants Table
    op.create_table(
        'tenants',
        sa.Column('id', postgresql.UUID(as_uuid=True), server_default=sa.text('gen_random_uuid()'), primary_key=True),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
    )

    # 2. Users Table
    op.create_table(
        'users',
        sa.Column('id', postgresql.UUID(as_uuid=True), server_default=sa.text('gen_random_uuid()'), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('tenants.id', ondelete='CASCADE'), nullable=False),
        sa.Column('email', sa.String(255), nullable=False),
        sa.Column('role', sa.String(50), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.UniqueConstraint('tenant_id', 'email', name='uq_users_tenant_email'),
        sa.UniqueConstraint('tenant_id', 'id', name='uq_users_tenant_id'),
    )

    # 3. Submissions Table
    op.create_table(
        'submissions',
        sa.Column('id', postgresql.UUID(as_uuid=True), server_default=sa.text('gen_random_uuid()'), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('tenants.id', ondelete='CASCADE'), nullable=False),
        sa.Column('student_id', sa.String(100), nullable=False),
        sa.Column('student_identity_issuer', sa.String(100), server_default='local_sis', nullable=False),
        sa.Column('status', sa.String(50), server_default='UPLOADING', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.UniqueConstraint('tenant_id', 'id', name='uq_submissions_tenant_id'),
    )
    op.create_index('idx_submissions_tenant_student', 'submissions', ['tenant_id', 'student_identity_issuer', 'student_id'])

    # 4. Upload Sessions Table
    op.create_table(
        'upload_sessions',
        sa.Column('id', postgresql.UUID(as_uuid=True), server_default=sa.text('gen_random_uuid()'), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('submission_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('object_key', sa.String(512), nullable=False),
        sa.Column('expected_bytes', sa.BigInteger(), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('status', sa.String(50), server_default='INITIATED', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.ForeignKeyConstraint(
            ['tenant_id', 'submission_id'],
            ['submissions.tenant_id', 'submissions.id'],
            name='fk_upload_sessions_tenant_submission',
            ondelete='CASCADE'
        ),
        sa.UniqueConstraint('tenant_id', 'id', name='uq_upload_sessions_tenant_id'),
    )

    # 5. Audio Assets Table
    op.create_table(
        'audio_assets',
        sa.Column('id', postgresql.UUID(as_uuid=True), server_default=sa.text('gen_random_uuid()'), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('submission_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('object_key', sa.String(512), nullable=False),
        sa.Column('object_version', sa.String(128), nullable=False),
        sa.Column('sha256', sa.CHAR(64), nullable=False),
        sa.Column('byte_size', sa.BigInteger(), nullable=False),
        sa.Column('duration_ms', sa.Integer(), nullable=False),
        sa.Column('transform_revision', sa.Integer(), server_default='1', nullable=False),
        sa.Column('source_asset_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.ForeignKeyConstraint(
            ['tenant_id', 'submission_id'],
            ['submissions.tenant_id', 'submissions.id'],
            name='fk_audio_assets_tenant_submission',
            ondelete='CASCADE'
        ),
        sa.ForeignKeyConstraint(
            ['tenant_id', 'source_asset_id'],
            ['audio_assets.tenant_id', 'audio_assets.id'],
            name='fk_audio_assets_tenant_source',
            ondelete='RESTRICT'
        ),
        sa.UniqueConstraint('tenant_id', 'id', name='uq_audio_assets_tenant_id'),
    )

    # 6. Pipeline Runs Table
    op.create_table(
        'pipeline_runs',
        sa.Column('id', postgresql.UUID(as_uuid=True), server_default=sa.text('gen_random_uuid()'), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('submission_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('input_revision', sa.Integer(), server_default='1', nullable=False),
        sa.Column('config_hash', sa.CHAR(64), nullable=False),
        sa.Column('rubric_revision', sa.Integer(), server_default='1', nullable=False),
        sa.Column('status', sa.String(50), server_default='PROCESSING', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.ForeignKeyConstraint(
            ['tenant_id', 'submission_id'],
            ['submissions.tenant_id', 'submissions.id'],
            name='fk_pipeline_runs_tenant_submission',
            ondelete='CASCADE'
        ),
        sa.UniqueConstraint('tenant_id', 'id', name='uq_pipeline_runs_tenant_id'),
    )

    # 7. Stage Executions Table (with lease & fencing token)
    op.create_table(
        'stage_executions',
        sa.Column('id', postgresql.UUID(as_uuid=True), server_default=sa.text('gen_random_uuid()'), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('run_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('stage_name', sa.String(50), nullable=False),
        sa.Column('status', sa.String(50), server_default='PENDING', nullable=False),
        sa.Column('attempts', sa.Integer(), server_default='0', nullable=False),
        sa.Column('fencing_token', sa.BigInteger(), server_default='1', nullable=False),
        sa.Column('lease_until', sa.DateTime(timezone=True), nullable=True),
        sa.Column('worker_id', sa.String(128), nullable=True),
        sa.Column('input_revision', sa.Integer(), server_default='1', nullable=False),
        sa.Column('output_artifact_id', sa.String(255), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.ForeignKeyConstraint(
            ['tenant_id', 'run_id'],
            ['pipeline_runs.tenant_id', 'pipeline_runs.id'],
            name='fk_stage_executions_tenant_run',
            ondelete='CASCADE'
        ),
        # Critical Invariant: Exactly one execution record per tenant/run/stage/input_revision
        sa.UniqueConstraint('tenant_id', 'run_id', 'stage_name', 'input_revision', name='uq_stage_tenant_run_stage_revision'),
        sa.UniqueConstraint('tenant_id', 'id', name='uq_stage_executions_tenant_id'),
    )
    op.create_index('idx_stage_claims', 'stage_executions', ['tenant_id', 'status', 'lease_until'])

    # 8. Outbox Events Table
    op.create_table(
        'outbox_events',
        sa.Column('id', postgresql.UUID(as_uuid=True), server_default=sa.text('gen_random_uuid()'), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('tenants.id', ondelete='CASCADE'), nullable=False),
        sa.Column('event_type', sa.String(100), nullable=False),
        sa.Column('aggregate_type', sa.String(100), nullable=False),
        sa.Column('aggregate_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('payload', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('schema_version', sa.String(20), server_default='1.0.0', nullable=False),
        sa.Column('published_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.UniqueConstraint('tenant_id', 'id', name='uq_outbox_events_tenant_id'),
    )
    op.create_index('idx_outbox_unpublished', 'outbox_events', ['tenant_id', 'published_at', 'created_at'])

    # 9. Inbox Events Table (Consumer Deduplication)
    op.create_table(
        'inbox_events',
        sa.Column('id', postgresql.UUID(as_uuid=True), server_default=sa.text('gen_random_uuid()'), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('tenants.id', ondelete='CASCADE'), nullable=False),
        sa.Column('consumer_name', sa.String(100), nullable=False),
        sa.Column('event_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('consumed_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        # Critical Invariant: Unique per tenant + consumer + event_id
        sa.UniqueConstraint('tenant_id', 'consumer_name', 'event_id', name='uq_inbox_tenant_consumer_event'),
        sa.UniqueConstraint('tenant_id', 'id', name='uq_inbox_events_tenant_id'),
    )

    # 10. Audit Events Table (Append-Only, Immutable Audit Trail)
    op.create_table(
        'audit_events',
        sa.Column('id', postgresql.UUID(as_uuid=True), server_default=sa.text('gen_random_uuid()'), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('actor_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('resource_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('action', sa.String(100), nullable=False),
        sa.Column('previous_revision', sa.Integer(), nullable=True),
        sa.Column('new_revision', sa.Integer(), nullable=False),
        sa.Column('trace_id', sa.String(128), nullable=False),
        sa.Column('chain_hash', sa.CHAR(64), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.ForeignKeyConstraint(
            ['tenant_id'],
            ['tenants.id'],
            name='fk_audit_events_tenant',
            ondelete='RESTRICT'
        ),
        sa.ForeignKeyConstraint(
            ['tenant_id', 'actor_id'],
            ['users.tenant_id', 'users.id'],
            name='fk_audit_events_tenant_actor',
            ondelete='RESTRICT'
        ),
        sa.UniqueConstraint('tenant_id', 'id', name='uq_audit_events_tenant_id'),
    )

    # 11. Database Roles & Least-Privilege Grants
    op.execute("""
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
    GRANT SELECT ON audit_events TO seap_audit_reader_role;
    """)


def downgrade() -> None:
    op.drop_table('audit_events')
    op.drop_table('inbox_events')
    op.drop_table('outbox_events')
    op.drop_table('stage_executions')
    op.drop_table('pipeline_runs')
    op.drop_table('audio_assets')
    op.drop_table('upload_sessions')
    op.drop_table('submissions')
    op.drop_table('users')
    op.drop_table('tenants')
