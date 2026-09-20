"""Feedback Ledger and Error Taxonomy (FLR-RUN02)

Revision ID: 004_flr_run02_feedback_ledger
Revises: 003_flr_run01_hitl_foundation
Create Date: 2026-09-17 10:45:00.000000 UTC

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '004_flr_run02_feedback_ledger'
down_revision: Union[str, None] = '003_flr_run01_hitl_foundation'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Feedback Events Table
    op.create_table(
        'feedback_events',
        sa.Column('id', postgresql.UUID(as_uuid=True), server_default=sa.text('gen_random_uuid()'), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('submission_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('run_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('proposal_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('review_decision_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('criterion_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('rubric_revision_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('review_action', sa.String(32), nullable=False),
        sa.Column('ai_value', sa.Numeric(5, 2), nullable=True),
        sa.Column('human_value', sa.Numeric(5, 2), nullable=True),
        sa.Column('ai_confidence', sa.Numeric(3, 2), nullable=True),
        sa.Column('model_revision', sa.String(100), nullable=False),
        sa.Column('prompt_revision', sa.String(100), nullable=True),
        sa.Column('input_revision', sa.String(100), server_default=sa.text("'v1'"), nullable=False),
        sa.Column('proposal_revision', sa.Integer(), server_default=sa.text('1'), nullable=False),
        sa.Column('decision_revision', sa.Integer(), nullable=False),
        sa.Column('config_hash', sa.CHAR(64), nullable=False),
        sa.Column('trace_id', sa.String(128), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),

        sa.ForeignKeyConstraint(
            ['tenant_id', 'review_decision_id'],
            ['review_decisions.tenant_id', 'review_decisions.id'],
            name='fk_feedback_events_tenant_decision',
            ondelete='RESTRICT'
        ),
        sa.ForeignKeyConstraint(
            ['tenant_id', 'proposal_id', 'run_id', 'criterion_id', 'rubric_revision_id'],
            ['score_proposals.tenant_id', 'score_proposals.id', 'score_proposals.run_id', 'score_proposals.criterion_id', 'score_proposals.rubric_revision_id'],
            name='fk_feedback_events_tenant_proposal',
            ondelete='RESTRICT'
        ),
        sa.ForeignKeyConstraint(
            ['tenant_id', 'submission_id'],
            ['submissions.tenant_id', 'submissions.id'],
            name='fk_feedback_events_tenant_submission',
            ondelete='RESTRICT'
        ),
        sa.UniqueConstraint('tenant_id', 'id', name='uq_feedback_events_tenant_id'),
        sa.UniqueConstraint('tenant_id', 'review_decision_id', name='uq_feedback_events_tenant_decision'),
        sa.CheckConstraint("review_action IN ('ACCEPT', 'REJECT', 'OVERRIDE')", name='chk_feedback_events_action'),
        sa.CheckConstraint('ai_confidence IS NULL OR (ai_confidence >= 0.0 AND ai_confidence <= 1.0)', name='chk_feedback_events_confidence'),
        sa.CheckConstraint(
            "review_action != 'ACCEPT' OR ((ai_value IS NULL AND human_value IS NULL) OR (ai_value IS NOT NULL AND human_value IS NOT NULL AND ai_value = human_value))",
            name='chk_feedback_events_accept'
        ),
        sa.CheckConstraint("review_action != 'REJECT' OR (human_value IS NULL)", name='chk_feedback_events_reject'),
        sa.CheckConstraint("review_action != 'OVERRIDE' OR (human_value IS NOT NULL)", name='chk_feedback_events_override'),
    )
    op.create_index('idx_feedback_events_tenant_proposal', 'feedback_events', ['tenant_id', 'proposal_id'])
    op.create_index('idx_feedback_events_tenant_run', 'feedback_events', ['tenant_id', 'run_id'])
    op.create_index('idx_feedback_events_tenant_created', 'feedback_events', ['tenant_id', 'created_at'])

    # 2. Feedback Annotations Table
    op.create_table(
        'feedback_annotations',
        sa.Column('id', postgresql.UUID(as_uuid=True), server_default=sa.text('gen_random_uuid()'), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('feedback_event_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('expected_revision', sa.Integer(), nullable=False),
        sa.Column('annotation_revision', sa.Integer(), nullable=False),
        sa.Column('stage', sa.String(32), nullable=True),
        sa.Column('error_type', sa.String(32), nullable=True),
        sa.Column('reason_code', sa.String(64), nullable=True),
        sa.Column('reviewer_comment', sa.Text(), nullable=True),
        sa.Column('verification_status', sa.String(32), nullable=False),
        sa.Column('actor_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),

        sa.ForeignKeyConstraint(
            ['tenant_id', 'feedback_event_id'],
            ['feedback_events.tenant_id', 'feedback_events.id'],
            name='fk_feedback_annotations_tenant_event',
            ondelete='RESTRICT'
        ),
        sa.ForeignKeyConstraint(
            ['tenant_id', 'actor_id'],
            ['users.tenant_id', 'users.id'],
            name='fk_feedback_annotations_tenant_actor',
            ondelete='RESTRICT'
        ),
        sa.UniqueConstraint('tenant_id', 'id', name='uq_feedback_annotations_tenant_id'),
        sa.UniqueConstraint('tenant_id', 'feedback_event_id', 'annotation_revision', name='uq_feedback_annotations_tenant_event_rev'),
        sa.CheckConstraint('expected_revision >= 0', name='chk_feedback_annotations_expected_rev'),
        sa.CheckConstraint('annotation_revision = expected_revision + 1', name='chk_feedback_annotations_revision'),
        sa.CheckConstraint(
            "stage IS NULL OR stage IN ('AUDIO_QA', 'ASR', 'ALIGNMENT', 'EVIDENCE', 'RETRIEVAL', 'RUBRIC_CONTEXT', 'SCORING', 'CONFIDENCE', 'SYSTEM', 'UNKNOWN')",
            name='chk_feedback_annotations_stage'
        ),
        sa.CheckConstraint(
            "error_type IS NULL OR error_type IN ('FALSE_POSITIVE', 'FALSE_NEGATIVE', 'WRONG_VALUE', 'WRONG_SPAN', 'WRONG_CRITERION', 'MISSING_CONTEXT', 'STALE_CONTEXT', 'UNSUPPORTED_GROUNDING', 'CALIBRATION_ERROR', 'OTHER')",
            name='chk_feedback_annotations_error_type'
        ),
        sa.CheckConstraint(
            "verification_status IN ('RAW', 'REVIEWED', 'ADJUDICATED', 'EXCLUDED')",
            name='chk_feedback_annotations_status'
        ),
        sa.CheckConstraint(
            "verification_status != 'EXCLUDED' OR (reviewer_comment IS NOT NULL AND length(trim(reviewer_comment)) > 0)",
            name='chk_feedback_annotations_excluded_reason'
        ),
    )
    op.create_index('idx_feedback_annotations_tenant_event', 'feedback_annotations', ['tenant_id', 'feedback_event_id', 'annotation_revision'])
    op.create_index('idx_feedback_annotations_tenant_status', 'feedback_annotations', ['tenant_id', 'verification_status'])

    # 3. Row-Level Security (RLS) Policies on both tables
    new_tables = ['feedback_events', 'feedback_annotations']
    for tbl in new_tables:
        op.execute(f'ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;')
        op.execute(f'ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY;')
        op.execute(f'DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};')
        op.execute(
            f"CREATE POLICY {tbl}_tenant_isolation ON {tbl} "
            f"FOR ALL TO seap_app_role "
            f"USING (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid) "
            f"WITH CHECK (tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid);"
        )

    # 4. Database Grants for seap_app_role (Kernel-Level Immutability: SELECT, INSERT only)
    for tbl in new_tables:
        op.execute(f'REVOKE ALL ON {tbl} FROM seap_app_role;')
        op.execute(f'GRANT SELECT, INSERT ON {tbl} TO seap_app_role;')
        op.execute(f'REVOKE UPDATE, DELETE, TRUNCATE ON {tbl} FROM seap_app_role;')


def downgrade() -> None:
    new_tables = ['feedback_annotations', 'feedback_events']
    for tbl in new_tables:
        op.execute(f'DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};')
        op.execute(f'ALTER TABLE {tbl} DISABLE ROW LEVEL SECURITY;')

    op.drop_index('idx_feedback_annotations_tenant_status', table_name='feedback_annotations')
    op.drop_index('idx_feedback_annotations_tenant_event', table_name='feedback_annotations')
    op.drop_table('feedback_annotations')

    op.drop_index('idx_feedback_events_tenant_created', table_name='feedback_events')
    op.drop_index('idx_feedback_events_tenant_run', table_name='feedback_events')
    op.drop_index('idx_feedback_events_tenant_proposal', table_name='feedback_events')
    op.drop_table('feedback_events')
