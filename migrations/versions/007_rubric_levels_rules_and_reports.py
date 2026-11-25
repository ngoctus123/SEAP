"""Rubric levels, observable rules, assessment reports and reporting views.

Revision ID: 007_rubric_levels_rules_and_reports
Revises: 006_flr_run02c_provenance_hardening
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '007_rubric_levels_rules_and_reports'
down_revision: Union[str, None] = '006_flr_run02c_provenance_hardening'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


TENANT_POLICY = """
tenant_id = NULLIF(current_setting('seap.current_tenant_id', true), '')::uuid
"""


def upgrade() -> None:
    # 1. Rubric levels
    op.create_table(
        'rubric_levels',
        sa.Column('id', postgresql.UUID(as_uuid=True), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('criterion_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('rubric_revision_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('level_name', sa.String(50), nullable=False),
        sa.Column('score_min', sa.Numeric(5, 2), nullable=False),
        sa.Column('score_max', sa.Numeric(5, 2), nullable=False),
        sa.Column('score_points', sa.Numeric(5, 2), nullable=False),
        sa.Column('descriptor', sa.Text(), nullable=False),
        sa.Column('ordinal_position', sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint('id', name='pk_rubric_levels'),
        sa.UniqueConstraint('tenant_id', 'id', name='uq_rubric_levels_tenant_id'),
        sa.UniqueConstraint(
            'tenant_id', 'id', 'criterion_id', 'rubric_revision_id',
            name='uq_rubric_levels_tenant_id_criterion_rubric_revision',
        ),
        sa.UniqueConstraint(
            'tenant_id', 'criterion_id', 'rubric_revision_id', 'level_name',
            name='uq_rubric_levels_tenant_criterion_rubric_level',
        ),
        sa.UniqueConstraint(
            'tenant_id', 'criterion_id', 'rubric_revision_id', 'ordinal_position',
            name='uq_rubric_levels_tenant_criterion_rubric_ordinal',
        ),
        sa.ForeignKeyConstraint(
            ['tenant_id', 'criterion_id', 'rubric_revision_id'],
            ['rubric_criteria.tenant_id', 'rubric_criteria.id', 'rubric_criteria.rubric_revision_id'],
            name='fk_rubric_levels_tenant_criterion_rubric',
            ondelete='RESTRICT',
        ),
        sa.CheckConstraint('score_min <= score_max', name='chk_rubric_levels_score_bounds'),
        sa.CheckConstraint(
            'score_points >= score_min AND score_points <= score_max',
            name='chk_rubric_levels_score_points',
        ),
        sa.CheckConstraint('ordinal_position >= 1', name='chk_rubric_levels_ordinal'),
        sa.CheckConstraint(
            "level_name IN ('EXCELLENT','GOOD','SATISFACTORY','NEEDS_IMPROVEMENT')",
            name='chk_rubric_levels_name',
        ),
    )

    # 2. Observable rules
    op.create_table(
        'observable_rules',
        sa.Column('id', postgresql.UUID(as_uuid=True), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('criterion_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('rubric_revision_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('level_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('rule_code', sa.String(32), nullable=False),
        sa.Column('feature_type', sa.String(100), nullable=False),
        sa.Column('threshold_condition', sa.Text(), nullable=False),
        sa.Column('parameters_json', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column('rule_version', sa.String(32), server_default=sa.text("'v1.0'"), nullable=False),
        sa.PrimaryKeyConstraint('id', name='pk_observable_rules'),
        sa.UniqueConstraint('tenant_id', 'id', name='uq_observable_rules_tenant_id'),
        sa.UniqueConstraint(
            'tenant_id', 'rubric_revision_id', 'criterion_id', 'rule_code',
            name='uq_observable_rules_tenant_rubric_criterion_code',
        ),
        sa.ForeignKeyConstraint(
            ['tenant_id', 'criterion_id', 'rubric_revision_id'],
            ['rubric_criteria.tenant_id', 'rubric_criteria.id', 'rubric_criteria.rubric_revision_id'],
            name='fk_observable_rules_tenant_criterion_rubric',
            ondelete='RESTRICT',
        ),
        sa.ForeignKeyConstraint(
            ['tenant_id', 'level_id', 'criterion_id', 'rubric_revision_id'],
            ['rubric_levels.tenant_id', 'rubric_levels.id', 'rubric_levels.criterion_id', 'rubric_levels.rubric_revision_id'],
            name='fk_observable_rules_tenant_level_lineage',
            ondelete='RESTRICT',
        ),
        sa.CheckConstraint(
            "rule_code IN ('OBS-RULE-01','OBS-RULE-02','OBS-RULE-03','OBS-RULE-04','OBS-RULE-05','OBS-RULE-06','OBS-RULE-07','OBS-RULE-08')",
            name='chk_observable_rules_code',
        ),
        sa.CheckConstraint("jsonb_typeof(parameters_json) = 'object'", name='chk_observable_rules_parameters_object'),
        sa.CheckConstraint('length(trim(rule_version)) > 0', name='chk_observable_rules_version'),
    )
    op.create_index(
        'idx_observable_rules_tenant_criterion_rubric_code',
        'observable_rules',
        ['tenant_id', 'criterion_id', 'rubric_revision_id', 'rule_code'],
    )

    # 3. Immutable report snapshots; only is_latest is mutable by the app role.
    op.create_table(
        'assessment_reports',
        sa.Column('id', postgresql.UUID(as_uuid=True), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('submission_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('run_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('report_version', sa.Integer(), nullable=False),
        sa.Column('is_latest', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('content_sha256', sa.CHAR(64), nullable=False),
        sa.Column('storage_ref', sa.String(1024), nullable=False),
        sa.Column('provenance_json', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column('published_by', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('published_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.PrimaryKeyConstraint('id', name='pk_assessment_reports'),
        sa.UniqueConstraint('tenant_id', 'id', name='uq_assessment_reports_tenant_id'),
        sa.UniqueConstraint(
            'tenant_id', 'submission_id', 'report_version',
            name='uq_assessment_reports_tenant_submission_version',
        ),
        sa.ForeignKeyConstraint(
            ['tenant_id', 'submission_id'], ['submissions.tenant_id', 'submissions.id'],
            name='fk_assessment_reports_tenant_submission', ondelete='RESTRICT',
        ),
        sa.ForeignKeyConstraint(
            ['tenant_id', 'run_id'], ['pipeline_runs.tenant_id', 'pipeline_runs.id'],
            name='fk_assessment_reports_tenant_run', ondelete='RESTRICT',
        ),
        sa.ForeignKeyConstraint(
            ['tenant_id', 'published_by'], ['users.tenant_id', 'users.id'],
            name='fk_assessment_reports_tenant_publisher', ondelete='RESTRICT',
        ),
        sa.CheckConstraint('report_version >= 1', name='chk_assessment_reports_version'),
        sa.CheckConstraint(
            "content_sha256 ~ '^[0-9a-f]{64}$'",
            name='chk_assessment_reports_content_sha256_format',
        ),
        sa.CheckConstraint(
            "content_sha256 <> repeat('0',64)",
            name='chk_assessment_reports_content_sha256_nonzero',
        ),
        sa.CheckConstraint(
            "jsonb_typeof(provenance_json) = 'object'",
            name='chk_assessment_reports_provenance_object',
        ),
    )
    op.create_index(
        'uq_assessment_reports_one_latest',
        'assessment_reports',
        ['tenant_id', 'submission_id'],
        unique=True,
        postgresql_where=sa.text('is_latest = true'),
    )

    # 4. Tenant isolation and least-privilege grants.
    for table in ('rubric_levels', 'observable_rules', 'assessment_reports'):
        op.execute(f'ALTER TABLE {table} ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE {table} FORCE ROW LEVEL SECURITY')
        op.execute(
            f"CREATE POLICY {table}_tenant_isolation ON {table} "
            f"FOR ALL TO seap_app_role USING ({TENANT_POLICY}) "
            f"WITH CHECK ({TENANT_POLICY})"
        )

    for table in ('rubric_levels', 'observable_rules'):
        op.execute(f'REVOKE ALL ON {table} FROM seap_app_role')
        op.execute(f'GRANT SELECT, INSERT ON {table} TO seap_app_role')
        op.execute(f'REVOKE UPDATE, DELETE, TRUNCATE ON {table} FROM seap_app_role')

    op.execute('REVOKE ALL ON assessment_reports FROM seap_app_role')
    op.execute('GRANT SELECT, INSERT ON assessment_reports TO seap_app_role')
    op.execute('REVOKE UPDATE, DELETE, TRUNCATE ON assessment_reports FROM seap_app_role')
    op.execute('GRANT UPDATE (is_latest) ON assessment_reports TO seap_app_role')

    # 5a. One row per submission, using its latest run and latest decision per proposal.
    op.execute("""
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
          ON rep.tenant_id = s.tenant_id AND rep.submission_id = s.id
    """)
    op.execute('GRANT SELECT ON v_submission_latest_review TO seap_app_role')

    # 5b. Proposal outcomes grouped by rubric criterion.
    op.execute("""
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
        FROM aggregates
    """)
    op.execute('GRANT SELECT ON v_override_rate_by_criterion TO seap_app_role')

    # 5c. Full proposal -> evidence -> review -> published-report provenance chain.
    op.execute("""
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
          ON lr.tenant_id = s.tenant_id AND lr.submission_id = s.id
    """)
    op.execute('GRANT SELECT ON v_evidence_provenance_chain TO seap_app_role')


def downgrade() -> None:
    # Drop views before their underlying Delta 007 tables.
    op.execute('DROP VIEW IF EXISTS v_evidence_provenance_chain')
    op.execute('DROP VIEW IF EXISTS v_override_rate_by_criterion')
    op.execute('DROP VIEW IF EXISTS v_submission_latest_review')

    for table in ('assessment_reports', 'observable_rules', 'rubric_levels'):
        op.execute(f'DROP POLICY IF EXISTS {table}_tenant_isolation ON {table}')
        op.execute(f'ALTER TABLE {table} DISABLE ROW LEVEL SECURITY')

    op.drop_index('uq_assessment_reports_one_latest', table_name='assessment_reports')
    op.drop_table('assessment_reports')

    op.drop_index(
        'idx_observable_rules_tenant_criterion_rubric_code',
        table_name='observable_rules',
    )
    op.drop_table('observable_rules')
    op.drop_table('rubric_levels')
