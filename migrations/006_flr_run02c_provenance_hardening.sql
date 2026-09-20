-- Migration 006_flr_run02c_provenance_hardening.sql
-- Forward provenance hardening migration for FLR-RUN02C.
-- Strictly fails closed on any non-positive or corrupt historical lineage,
-- and adds database-level check constraint enforcing input_revision >= 1.

-- 0. Ensure alembic_version table can store version_num up to 64 chars
ALTER TABLE IF EXISTS alembic_version ALTER COLUMN version_num TYPE VARCHAR(64);

-- 1. Preflight assertion on feedback_events.input_revision
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM feedback_events WHERE input_revision < 1 OR input_revision IS NULL
    ) THEN
        RAISE EXCEPTION 'Preflight failed: feedback_events contains non-positive or null input_revision (< 1)';
    END IF;
END $$;

-- 2. Enforce CHECK constraint chk_feedback_events_input_revision (input_revision >= 1)
ALTER TABLE feedback_events
    DROP CONSTRAINT IF EXISTS chk_feedback_events_input_revision;

ALTER TABLE feedback_events
    ADD CONSTRAINT chk_feedback_events_input_revision CHECK (input_revision >= 1);
