"""FLR-RUN02C Provenance Hardening (FLR-RUN02C)

Revision ID: 006_flr_run02c_provenance_hardening
Revises: 005_flr_run02b_integrity_fixes
Create Date: 2026-09-20 16:00:00.000000 UTC

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '006_flr_run02c_provenance_hardening'
down_revision: Union[str, None] = '005_flr_run02b_integrity_fixes'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 0. Ensure alembic_version.version_num is wide enough for 36-char revision identifiers
    context = op.get_context()
    version_table = getattr(context, "version_table", "alembic_version")
    schema = getattr(context, "version_table_schema", None)
    if schema:
        op.execute(f'ALTER TABLE "{schema}"."{version_table}" ALTER COLUMN version_num TYPE VARCHAR(64);')
    else:
        op.execute(f'ALTER TABLE "{version_table}" ALTER COLUMN version_num TYPE VARCHAR(64);')

    # 1. Preflight assertion ensuring no non-positive input_revision rows exist
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM feedback_events WHERE input_revision < 1 OR input_revision IS NULL
            ) THEN
                RAISE EXCEPTION 'Preflight failed: feedback_events contains non-positive or null input_revision (< 1)';
            END IF;
        END $$;
    """)

    # 2. Add CHECK constraint chk_feedback_events_input_revision (input_revision >= 1)
    op.create_check_constraint(
        'chk_feedback_events_input_revision',
        'feedback_events',
        'input_revision >= 1'
    )


def downgrade() -> None:
    op.drop_constraint('chk_feedback_events_input_revision', 'feedback_events', type_='check')
