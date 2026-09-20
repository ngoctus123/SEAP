"""FLR-RUN02B Integrity Fixes (FLR-RUN02B)

Revision ID: 005_flr_run02b_integrity_fixes
Revises: 004_flr_run02_feedback_ledger
Create Date: 2026-09-17 15:30:00.000000 UTC

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '005_flr_run02b_integrity_fixes'
down_revision: Union[str, None] = '004_flr_run02_feedback_ledger'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Canonicalize feedback_events.input_revision to INTEGER (P1-02)
    op.execute("""
        ALTER TABLE feedback_events ALTER COLUMN input_revision DROP DEFAULT;
        ALTER TABLE feedback_events ALTER COLUMN input_revision TYPE INTEGER USING (
            CASE 
                WHEN input_revision ~ '^[0-9]+$' THEN input_revision::INTEGER
                WHEN input_revision ~ '^v[0-9]+$' THEN substring(input_revision from 2)::INTEGER
                ELSE 1
            END
        );
        ALTER TABLE feedback_events ALTER COLUMN input_revision SET DEFAULT 1;
    """)

    # 2. Restrict feedback_annotations.verification_status (P0-01)
    op.drop_constraint('chk_feedback_annotations_status', 'feedback_annotations', type_='check')
    op.create_check_constraint(
        'chk_feedback_annotations_status',
        'feedback_annotations',
        "verification_status IN ('REVIEWED', 'ADJUDICATED', 'EXCLUDED')"
    )

    # 3. Enforce note for OTHER error_type (P1-03)
    op.create_check_constraint(
        'chk_feedback_annotations_other_comment',
        'feedback_annotations',
        "error_type != 'OTHER' OR (reviewer_comment IS NOT NULL AND length(trim(reviewer_comment)) > 0)"
    )


def downgrade() -> None:
    op.drop_constraint('chk_feedback_annotations_other_comment', 'feedback_annotations', type_='check')
    op.drop_constraint('chk_feedback_annotations_status', 'feedback_annotations', type_='check')
    op.create_check_constraint(
        'chk_feedback_annotations_status',
        'feedback_annotations',
        "verification_status IN ('RAW', 'REVIEWED', 'ADJUDICATED', 'EXCLUDED')"
    )
    op.execute("""
        ALTER TABLE feedback_events ALTER COLUMN input_revision DROP DEFAULT;
        ALTER TABLE feedback_events ALTER COLUMN input_revision TYPE VARCHAR(100) USING ('v' || input_revision::text);
        ALTER TABLE feedback_events ALTER COLUMN input_revision SET DEFAULT 'v1';
    """)
