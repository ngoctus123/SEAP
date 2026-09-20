"""Human-in-the-Loop Review Foundation (FLR-RUN01B)

Revision ID: 003_flr_run01_hitl_foundation
Revises: 002_g1_auth_identity_and_rls
Create Date: 2026-09-17 09:00:00.000000 UTC

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '003_flr_run01_hitl_foundation'
down_revision: Union[str, None] = '002_g1_auth_identity_and_rls'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Rubric Revisions Table
    op.create_table(
        'rubric_revisions',
        sa.Column('id', postgresql.UUID(as_uuid=True), server_default=sa.text('gen_random_uuid()'), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('rubric_key', sa.String(100), nullable=False),
        sa.Column('revision', sa.Integer(), server_default=sa.text('1'), nullable=False),
        sa.Column('title', sa.String(255), nullable=False),
        sa.Column('status', sa.String(50), server_default=sa.text("'PUBLISHED'"), nullable=False),
        sa.Column('content_hash', sa.CHAR(64), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
        sa.UniqueConstraint('tenant_id', 'rubric_key', 'revision', name='uq_rubric_revisions_tenant_key_rev'),
        sa.UniqueConstraint('tenant_id', 'id', name='uq_rubric_revisions_tenant_id'),
    )
    op.create_index('idx_rubric_revisions_tenant_key', 'rubric_revisions', ['tenant_id', 'rubric_key', 'revision'])

    # 2. Rubric Criteria Table
    op.create_table(
        'rubric_criteria',
        sa.Column('id', postgresql.UUID(as_uuid=True), server_default=sa.text('gen_random_uuid()'), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('rubric_revision_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('criterion_key', sa.String(100), nullable=False),
        sa.Column('title', sa.String(255), nullable=False),
        sa.Column('description', sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column('min_value', sa.Numeric(5, 2), server_default=sa.text('0.0'), nullable=False),
        sa.Column('max_value', sa.Numeric(5, 2), server_default=sa.text('10.0'), nullable=False),
        sa.Column('weight', sa.Numeric(5, 2), server_default=sa.text('1.0'), nullable=False),
        sa.Column('ordinal_position', sa.Integer(), server_default=sa.text('0'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.ForeignKeyConstraint(
            ['tenant_id', 'rubric_revision_id'],
            ['rubric_revisions.tenant_id', 'rubric_revisions.id'],
            name='fk_rubric_criteria_tenant_revision',
            ondelete='CASCADE'
        ),
        sa.UniqueConstraint('tenant_id', 'rubric_revision_id', 'criterion_key', name='uq_rubric_criteria_tenant_rev_key'),
        sa.UniqueConstraint('tenant_id', 'id', name='uq_rubric_criteria_tenant_id'),
        sa.UniqueConstraint('tenant_id', 'id', 'rubric_revision_id', name='uq_rubric_criteria_tenant_id_rubric_revision'),
        sa.CheckConstraint('min_value <= max_value', name='chk_rubric_criteria_bounds'),
        sa.CheckConstraint('weight >= 0', name='chk_rubric_criteria_weight'),
    )
    op.create_index('idx_rubric_criteria_lookup', 'rubric_criteria', ['tenant_id', 'rubric_revision_id', 'ordinal_position'])

    # 3. Pipeline Runs Lineage Augmentation (P0-01, P0-02)
    op.add_column('pipeline_runs', sa.Column('rubric_revision_id', postgresql.UUID(as_uuid=True), nullable=True))
    op.create_unique_constraint('uq_pipeline_runs_tenant_id_rubric_revision', 'pipeline_runs', ['tenant_id', 'id', 'rubric_revision_id'])
    op.create_foreign_key(
        'fk_pipeline_runs_rubric_revision',
        'pipeline_runs',
        'rubric_revisions',
        ['tenant_id', 'rubric_revision_id'],
        ['tenant_id', 'id'],
        ondelete='RESTRICT'
    )

    # 4. Evidence Table
    op.create_table(
        'evidence',
        sa.Column('id', postgresql.UUID(as_uuid=True), server_default=sa.text('gen_random_uuid()'), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('run_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('criterion_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('rubric_revision_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('source_revision', sa.Integer(), server_default=sa.text('1'), nullable=False),
        sa.Column('word_ids', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column('audio_start_ms', sa.Integer(), nullable=True),
        sa.Column('audio_end_ms', sa.Integer(), nullable=True),
        sa.Column('method_revision', sa.String(100), server_default=sa.text("'v1'"), nullable=False),
        sa.Column('status', sa.String(50), server_default=sa.text("'VALID'"), nullable=False),
        sa.Column('evidence_type', sa.String(50), server_default=sa.text("'SPAN_DIRECT'"), nullable=False),
        sa.Column('coverage_scope', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.ForeignKeyConstraint(
            ['tenant_id', 'run_id', 'rubric_revision_id'],
            ['pipeline_runs.tenant_id', 'pipeline_runs.id', 'pipeline_runs.rubric_revision_id'],
            name='fk_evidence_tenant_run_rubric',
            ondelete='CASCADE'
        ),
        sa.ForeignKeyConstraint(
            ['tenant_id', 'criterion_id', 'rubric_revision_id'],
            ['rubric_criteria.tenant_id', 'rubric_criteria.id', 'rubric_criteria.rubric_revision_id'],
            name='fk_evidence_tenant_criterion_rubric',
            ondelete='RESTRICT'
        ),
        sa.UniqueConstraint('tenant_id', 'id', name='uq_evidence_tenant_id'),
        sa.UniqueConstraint('tenant_id', 'id', 'run_id', 'criterion_id', 'rubric_revision_id', name='uq_evidence_lineage'),
        sa.CheckConstraint("status IN ('VALID', 'STALE', 'INVALIDATED')", name='chk_evidence_status'),
        sa.CheckConstraint("evidence_type IN ('SPAN_DIRECT', 'ABSENCE_OBSERVED')", name='chk_evidence_type'),
        sa.CheckConstraint(
            "(audio_start_ms IS NULL AND audio_end_ms IS NULL) OR "
            "(audio_start_ms IS NOT NULL AND audio_end_ms IS NOT NULL AND audio_start_ms >= 0 AND audio_start_ms < audio_end_ms)",
            name='chk_evidence_audio_span'
        ),
        sa.CheckConstraint(
            "evidence_type != 'SPAN_DIRECT' OR ("
            "(audio_start_ms IS NOT NULL AND audio_end_ms IS NOT NULL) OR "
            "(word_ids IS NOT NULL AND jsonb_array_length(word_ids) > 0)"
            ")",
            name='chk_evidence_span_direct'
        ),
        sa.CheckConstraint(
            "evidence_type != 'ABSENCE_OBSERVED' OR ("
            "audio_start_ms IS NULL AND audio_end_ms IS NULL AND "
            "(word_ids IS NULL OR jsonb_array_length(word_ids) = 0) AND "
            "coverage_scope IS NOT NULL AND length(trim(coverage_scope)) > 0"
            ")",
            name='chk_evidence_absence_observed'
        ),
    )
    op.create_index('idx_evidence_tenant_run', 'evidence', ['tenant_id', 'run_id', 'criterion_id'])

    # 5. Score Proposals Table
    op.create_table(
        'score_proposals',
        sa.Column('id', postgresql.UUID(as_uuid=True), server_default=sa.text('gen_random_uuid()'), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('run_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('criterion_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('rubric_revision_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('evidence_ids', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column('proposed_value', sa.Numeric(5, 2), nullable=True),
        sa.Column('rationale', sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column('confidence', sa.Numeric(3, 2), nullable=True),
        sa.Column('model_revision', sa.String(100), nullable=False),
        sa.Column('prompt_revision', sa.String(100), nullable=True),
        sa.Column('proposal_revision', sa.Integer(), server_default=sa.text('1'), nullable=False),
        sa.Column('status', sa.String(50), server_default=sa.text("'PROPOSED'"), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.ForeignKeyConstraint(
            ['tenant_id', 'run_id', 'rubric_revision_id'],
            ['pipeline_runs.tenant_id', 'pipeline_runs.id', 'pipeline_runs.rubric_revision_id'],
            name='fk_score_proposals_tenant_run_rubric',
            ondelete='CASCADE'
        ),
        sa.ForeignKeyConstraint(
            ['tenant_id', 'criterion_id', 'rubric_revision_id'],
            ['rubric_criteria.tenant_id', 'rubric_criteria.id', 'rubric_criteria.rubric_revision_id'],
            name='fk_score_proposals_tenant_criterion_rubric',
            ondelete='RESTRICT'
        ),
        sa.UniqueConstraint('tenant_id', 'id', name='uq_score_proposals_tenant_id'),
        sa.UniqueConstraint('tenant_id', 'run_id', 'criterion_id', 'proposal_revision', name='uq_score_proposals_tenant_run_crit_rev'),
        sa.UniqueConstraint('tenant_id', 'id', 'run_id', 'criterion_id', 'rubric_revision_id', name='uq_score_proposals_lineage'),
        sa.CheckConstraint(
            "confidence IS NULL OR (confidence >= 0.0 AND confidence <= 1.0)",
            name='chk_score_proposals_confidence'
        ),
    )
    op.create_index('idx_score_proposals_tenant_run', 'score_proposals', ['tenant_id', 'run_id', 'criterion_id'])

    # 6. Score Proposal Evidence Association Table (P0-03 Relational Integrity)
    op.create_table(
        'score_proposal_evidence',
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('proposal_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('evidence_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('run_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('criterion_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('rubric_revision_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.PrimaryKeyConstraint('tenant_id', 'proposal_id', 'evidence_id', name='pk_score_proposal_evidence'),
        sa.ForeignKeyConstraint(
            ['tenant_id', 'proposal_id', 'run_id', 'criterion_id', 'rubric_revision_id'],
            ['score_proposals.tenant_id', 'score_proposals.id', 'score_proposals.run_id', 'score_proposals.criterion_id', 'score_proposals.rubric_revision_id'],
            name='fk_spe_proposal',
            ondelete='CASCADE'
        ),
        sa.ForeignKeyConstraint(
            ['tenant_id', 'evidence_id', 'run_id', 'criterion_id', 'rubric_revision_id'],
            ['evidence.tenant_id', 'evidence.id', 'evidence.run_id', 'evidence.criterion_id', 'evidence.rubric_revision_id'],
            name='fk_spe_evidence',
            ondelete='RESTRICT'
        ),
    )
    op.create_index('idx_spe_lookup', 'score_proposal_evidence', ['tenant_id', 'proposal_id', 'evidence_id'])

    # 7. Review Decisions Table
    op.create_table(
        'review_decisions',
        sa.Column('id', postgresql.UUID(as_uuid=True), server_default=sa.text('gen_random_uuid()'), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('proposal_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('reviewer_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('expected_revision', sa.Integer(), nullable=False),
        sa.Column('decision_revision', sa.Integer(), server_default=sa.text('1'), nullable=False),
        sa.Column('action', sa.String(50), nullable=False),
        sa.Column('reason', sa.Text(), nullable=True),
        sa.Column('final_value', sa.Numeric(5, 2), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.ForeignKeyConstraint(
            ['tenant_id', 'proposal_id'],
            ['score_proposals.tenant_id', 'score_proposals.id'],
            name='fk_review_decisions_tenant_proposal',
            ondelete='CASCADE'
        ),
        sa.ForeignKeyConstraint(
            ['tenant_id', 'reviewer_id'],
            ['users.tenant_id', 'users.id'],
            name='fk_review_decisions_tenant_reviewer',
            ondelete='RESTRICT'
        ),
        sa.UniqueConstraint('tenant_id', 'id', name='uq_review_decisions_tenant_id'),
        sa.UniqueConstraint('tenant_id', 'proposal_id', 'decision_revision', name='uq_review_decisions_tenant_proposal_revision'),
        sa.CheckConstraint('expected_revision >= 0', name='chk_review_decisions_expected_rev'),
        sa.CheckConstraint('decision_revision = expected_revision + 1', name='chk_review_decisions_revisions'),
        sa.CheckConstraint("action IN ('ACCEPT', 'REJECT', 'OVERRIDE')", name='chk_review_decisions_action'),
        sa.CheckConstraint(
            "action != 'REJECT' OR (final_value IS NULL AND reason IS NOT NULL AND length(trim(reason)) > 0)",
            name='chk_review_decisions_reject'
        ),
        sa.CheckConstraint(
            "action != 'OVERRIDE' OR (final_value IS NOT NULL AND reason IS NOT NULL AND length(trim(reason)) > 0)",
            name='chk_review_decisions_override'
        ),
    )
    op.create_index('idx_review_decisions_tenant_proposal', 'review_decisions', ['tenant_id', 'proposal_id', 'decision_revision'])

    # 8. Row-Level Security (RLS) Policies on all 6 tables
    new_tables = [
        'rubric_revisions',
        'rubric_criteria',
        'evidence',
        'score_proposals',
        'score_proposal_evidence',
        'review_decisions',
    ]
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

    # 9. Database Grants for seap_app_role (Kernel-Level Immutability: SELECT, INSERT only)
    for tbl in new_tables:
        op.execute(f'REVOKE ALL ON {tbl} FROM seap_app_role;')
        op.execute(f'GRANT SELECT, INSERT ON {tbl} TO seap_app_role;')
        op.execute(f'REVOKE UPDATE, DELETE, TRUNCATE ON {tbl} FROM seap_app_role;')


def downgrade() -> None:
    new_tables = [
        'review_decisions',
        'score_proposal_evidence',
        'score_proposals',
        'evidence',
        'rubric_criteria',
        'rubric_revisions',
    ]
    for tbl in new_tables:
        op.execute(f'DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};')
        op.execute(f'ALTER TABLE {tbl} DISABLE ROW LEVEL SECURITY;')

    op.drop_index('idx_review_decisions_tenant_proposal', table_name='review_decisions')
    op.drop_table('review_decisions')

    op.drop_index('idx_spe_lookup', table_name='score_proposal_evidence')
    op.drop_table('score_proposal_evidence')

    op.drop_index('idx_score_proposals_tenant_run', table_name='score_proposals')
    op.drop_table('score_proposals')

    op.drop_index('idx_evidence_tenant_run', table_name='evidence')
    op.drop_table('evidence')

    op.drop_constraint('fk_pipeline_runs_rubric_revision', 'pipeline_runs', type_='foreignkey')
    op.drop_constraint('uq_pipeline_runs_tenant_id_rubric_revision', 'pipeline_runs', type_='unique')
    op.drop_column('pipeline_runs', 'rubric_revision_id')

    op.drop_index('idx_rubric_criteria_lookup', table_name='rubric_criteria')
    op.drop_table('rubric_criteria')

    op.drop_index('idx_rubric_revisions_tenant_key', table_name='rubric_revisions')
    op.drop_table('rubric_revisions')
