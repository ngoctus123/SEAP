-- =============================================================================
-- Migration 005: FLR-RUN02B Integrity Fixes & Contract Hardening
--
-- Addresses static review findings from Reviewer Astra:
-- 1. P0-01: Prohibit persisted RAW verification_status in feedback_annotations.
--    Only ('REVIEWED', 'ADJUDICATED', 'EXCLUDED') are persistable annotation revisions.
--    RAW is strictly the unannotated effective default representation.
-- 2. P1-02: Canonicalize feedback_events.input_revision from VARCHAR(100) to INTEGER.
--    Authoritative lineage originates from pipeline_runs.input_revision (INTEGER).
-- 3. P1-03: Enforce non-empty explanatory reviewer note for error_type = 'OTHER'.
-- =============================================================================

-- 1. Canonicalize feedback_events.input_revision to INTEGER (P1-02)
ALTER TABLE feedback_events ALTER COLUMN input_revision DROP DEFAULT;
ALTER TABLE feedback_events ALTER COLUMN input_revision TYPE INTEGER USING (
    CASE 
        WHEN input_revision ~ '^[0-9]+$' THEN input_revision::INTEGER
        WHEN input_revision ~ '^v[0-9]+$' THEN substring(input_revision from 2)::INTEGER
        ELSE 1
    END
);
ALTER TABLE feedback_events ALTER COLUMN input_revision SET DEFAULT 1;

-- 2. Restrict feedback_annotations.verification_status to eliminate persisted RAW (P0-01)
ALTER TABLE feedback_annotations DROP CONSTRAINT IF EXISTS chk_feedback_annotations_status;
ALTER TABLE feedback_annotations ADD CONSTRAINT chk_feedback_annotations_status
    CHECK (verification_status IN ('REVIEWED', 'ADJUDICATED', 'EXCLUDED'));

-- 3. Enforce explanatory note for error_type = 'OTHER' (P1-03)
ALTER TABLE feedback_annotations DROP CONSTRAINT IF EXISTS chk_feedback_annotations_other_comment;
ALTER TABLE feedback_annotations ADD CONSTRAINT chk_feedback_annotations_other_comment
    CHECK (error_type != 'OTHER' OR (reviewer_comment IS NOT NULL AND length(trim(reviewer_comment)) > 0));
