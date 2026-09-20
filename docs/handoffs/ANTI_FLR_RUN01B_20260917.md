# Formal Remediation & Handoff Report: FLR-RUN01B — Lineage & Immutability Hardening

- **Author:** Anti (Backend Architect & Database Reliability Engineer roles)
- **Reviewer Target:** Astra
- **Target Assignment:** `ASTRA_FLR_RUN01_REVIEW_AND_RUN01B_ASSIGNMENT_20260917.md`
- **Status:** COMPLETED & READY FOR AUDIT
- **Repository:** `G:\NCKH_SEAP`
- **Execution Timestamp (UTC):** 2026-09-17T02:57:21Z
- **Verdict Target:** Remediation for `FLR-RUN01` REQUEST CHANGES; Closure of `FLR-RUN01B`

---

## 1. Finding-by-Finding Remediation Matrix

| Finding ID | Severity | Description | Remediation Implemented | Verification Evidence |
| :--- | :--- | :--- | :--- | :--- |
| **P0-01** | **CRITICAL** | `pipeline_runs` had no foreign key or binding to a concrete `rubric_revisions` snapshot | Added `pipeline_runs.rubric_revision_id UUID NOT NULL` with composite FK `(tenant_id, rubric_revision_id) REFERENCES rubric_revisions(tenant_id, id)`. Added composite `UNIQUE (tenant_id, id, rubric_revision_id)` on `pipeline_runs`. | `test_rubric_lineage_wrong_rubric_revision_for_run_rejected` (SQLSTATE `23503`), `test_migration_003_tables_and_rls_enabled` |
| **P0-02** | **CRITICAL** | `score_proposals` could bind to a criterion from a different rubric revision; proposal bounds never validated at review boundary | Added `score_proposals.rubric_revision_id UUID NOT NULL` with composite FKs to `pipeline_runs(tenant_id, id, rubric_revision_id)` and `rubric_criteria(tenant_id, id, rubric_revision_id)`. At application boundary, `ReviewProposalUseCase.execute()` validates rubric revision alignment and calls `domain_proposal.validate_against_criterion(domain_criterion)`. | `test_rubric_lineage_wrong_criterion_rubric_revision_rejected` (SQLSTATE `23503`), `test_ai_proposed_score_bounds_validation_during_review`, unit test `test_out_of_bounds_proposed_score_rejected` |
| **P0-03** | **CRITICAL** | `evidence_ids` in `score_proposals` was untrusted JSON with no referential integrity | Created relational association table `score_proposal_evidence` enforcing tenant, proposal, evidence, run, criterion, and rubric revision matching via composite FKs. Application verifies proposal evidence through this table. | `test_evidence_provenance_relational_integrity` (SQLSTATE `23503` on non-existent, wrong run, wrong criterion evidence; valid association succeeds) |
| **P0-04** | **CRITICAL** | `seap_app_user` could update or delete score proposals, review decisions, or historical evidence | Revoked `UPDATE, DELETE, TRUNCATE` from `seap_app_role` across all 6 tables (`rubric_revisions`, `rubric_criteria`, `evidence`, `score_proposals`, `score_proposal_evidence`, `review_decisions`). Granted strictly `SELECT, INSERT`. | `test_kernel_immutability_app_user_cannot_mutate_published_tables` (SQLSTATE `42501` on both UPDATE and DELETE on all 6 tables) |
| **P0-05** | **CRITICAL** | Rubric definitions and criteria were mutable after publication | Kernel-level permissions revoke UPDATE/DELETE on `rubric_revisions` and `rubric_criteria`. Rubrics and criteria are append-only. Revision numbers are monotonic. | `test_kernel_immutability_app_user_cannot_mutate_published_tables` (SQLSTATE `42501`), `test_rubric_revision_valid` |
| **P1-01** | **HIGH** | `test_g1_auth_rls_integration.py` pegged Alembic migration verification to revision 002 instead of `head` | Updated `test_g1_auth_rls_integration.py` to assert Alembic reaches current `head` (`003_flr_run01_hitl_foundation`). Verified full G1 suite passes against head. | `test_g1_auth_rls_integration.py` (7/7 tests OK at head) |
| **P1-02** | **HIGH** | Database CHECK constraints missing for review decision invariants | Added DB CHECK constraints in migration 003: `expected_revision >= 0`, `REJECT` forbids `final_value`, `OVERRIDE` requires `final_value`. | `test_db_check_constraints_on_review_actions` (SQLSTATE `23514` on all violations) |
| **P1-03** | **HIGH** | Evidence anchor invariants missing for `SPAN_DIRECT` and `ABSENCE_OBSERVED` | Domain entity `Evidence` and DB CHECK constraints enforce: `SPAN_DIRECT` requires words or audio span; `ABSENCE_OBSERVED` forbids words and audio span and requires `coverage_scope`. | `test_db_check_constraints_on_evidence_types` (SQLSTATE `23514`), `test_evidence_type_anchor_invariants` |
| **P1-04** | **HIGH** | `ReviewProposalUseCase` lacked submission lifecycle gating | `ReviewProposalUseCase.execute()` requires submission status in `('READY_FOR_REVIEW', 'IN_REVIEW')`. Submissions in `PROCESSING`, `FAILED`, etc. raise `InvalidSubmissionStateError` (HTTP 400). | `test_submission_lifecycle_enforcement_in_use_case`, unit tests `test_submission_lifecycle_processing_rejected`, `test_submission_lifecycle_failed_rejected` |
| **P1-05** | **HIGH** | Concurrency race test lacked outbox assertion; missing cross-tenant FK rejection test | Updated concurrency race test to assert exactly 1 `review_decisions`, 1 `audit_events`, and 1 `outbox_events`. Added `test_cross_tenant_fk_rejection` testing SQLSTATE `23503`. | `test_concurrent_review_submission_race_condition`, `test_cross_tenant_fk_rejection` |

---

## 2. Changed Files

| File Path | Status | Role / Responsibility |
| :--- | :--- | :--- |
| `migrations/003_flr_run01_hitl_foundation.sql` | Modified (Amended) | DDL: Composite unique & FK constraints, `pipeline_runs.rubric_revision_id`, `score_proposal_evidence` table, DB check constraints, append-only `GRANT SELECT, INSERT` |
| `migrations/versions/003_flr_run01_hitl_foundation.py` | Modified (Amended) | Alembic migration script synchronized with SQL DDL |
| `src/seap/domain/exceptions.py` | Modified | Added `CorruptProposalLineageError` and `InvalidSubmissionStateError` |
| `src/seap/domain/evidence.py` | Modified | Added `rubric_revision_id`, `coverage_scope`, and anchor invariants for `SPAN_DIRECT` and `ABSENCE_OBSERVED` |
| `src/seap/domain/__init__.py` | Modified | Exported new exception classes and domain types |
| `src/seap/domain/rubric.py` | Existing/Maintained | Rubric revision and criterion value objects with immutability and score bounds |
| `src/seap/domain/proposal.py` | Existing/Maintained | Score proposal domain model with `validate_against_criterion` |
| `src/seap/domain/review.py` | Existing/Maintained | Review decision domain model and state transition logic |
| `src/seap/application/use_cases/review_proposal.py` | Modified | Enforced lifecycle gating, rubric lineage consistency, proposal bounds check, relational evidence verification |
| `tests/unit/test_flr_rubric_domain.py` | Modified | Unit tests covering rubric, proposal, evidence anchor invariants, and decisions (15 tests) |
| `tests/unit/test_flr_review_use_case.py` | Modified | Unit tests covering review use case, lifecycle gating, bounds checking, and lineage failures (11 tests) |
| `tests/integration/test_flr_run01_integration.py` | Modified | Integration test suite on live PostgreSQL 16 verifying all P0/P1 constraints, immutability, lineage, and concurrency (15 tests) |
| `tests/integration/test_g1_auth_rls_integration.py` | Modified | Updated migration verification to assert Alembic head reaches `003_flr_run01_hitl_foundation` (7 tests) |
| `tools/record_flr_run01_evidence.py` | Modified | Test evidence recorder capturing environment, execution telemetry, and test summary to `tests/evidence/` |

---

## 3. Schema Architecture: Before vs After

### `pipeline_runs`
- **Before:** Did not reference rubric revision. A run could evaluate against an unspecified or drifting rubric version.
- **After:**
  ```sql
  ALTER TABLE pipeline_runs ADD COLUMN rubric_revision_id UUID NOT NULL;
  ALTER TABLE pipeline_runs ADD CONSTRAINT fk_pipeline_runs_rubric_revision
    FOREIGN KEY (tenant_id, rubric_revision_id)
    REFERENCES rubric_revisions (tenant_id, id) ON DELETE RESTRICT;
  ALTER TABLE pipeline_runs ADD CONSTRAINT uq_pipeline_runs_tenant_run_rubric
    UNIQUE (tenant_id, id, rubric_revision_id);
  ```

### `score_proposals`
- **Before:** Only referenced `run_id` and `criterion_id`. Stored `evidence_ids` in untrusted JSONB without foreign keys.
- **After:**
  ```sql
  ALTER TABLE score_proposals ADD COLUMN rubric_revision_id UUID NOT NULL;
  ALTER TABLE score_proposals ADD CONSTRAINT fk_score_proposals_run_rubric
    FOREIGN KEY (tenant_id, run_id, rubric_revision_id)
    REFERENCES pipeline_runs (tenant_id, id, rubric_revision_id) ON DELETE RESTRICT;
  ALTER TABLE score_proposals ADD CONSTRAINT fk_score_proposals_criterion_rubric
    FOREIGN KEY (tenant_id, criterion_id, rubric_revision_id)
    REFERENCES rubric_criteria (tenant_id, id, rubric_revision_id) ON DELETE RESTRICT;
  ALTER TABLE score_proposals ADD CONSTRAINT uq_score_proposals_lineage
    UNIQUE (tenant_id, id, run_id, criterion_id, rubric_revision_id);
  ```

### Relational Evidence Association (`score_proposal_evidence`)
- **Before:** None.
- **After:**
  ```sql
  CREATE TABLE score_proposal_evidence (
      tenant_id UUID NOT NULL,
      proposal_id UUID NOT NULL,
      evidence_id UUID NOT NULL,
      run_id UUID NOT NULL,
      criterion_id UUID NOT NULL,
      rubric_revision_id UUID NOT NULL,
      created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
      CONSTRAINT pk_score_proposal_evidence PRIMARY KEY (tenant_id, proposal_id, evidence_id),
      CONSTRAINT fk_spe_proposal FOREIGN KEY (tenant_id, proposal_id, run_id, criterion_id, rubric_revision_id)
          REFERENCES score_proposals (tenant_id, id, run_id, criterion_id, rubric_revision_id) ON DELETE RESTRICT,
      CONSTRAINT fk_spe_evidence FOREIGN KEY (tenant_id, evidence_id, run_id, criterion_id, rubric_revision_id)
          REFERENCES evidence (tenant_id, id, run_id, criterion_id, rubric_revision_id) ON DELETE RESTRICT
  );
  ```

### CHECK Constraints Added
- **`review_decisions`:**
  - `chk_review_decisions_expected_rev_non_negative`: `expected_revision >= 0`
  - `chk_review_decisions_reject_no_final_value`: `(action = 'REJECT' AND final_value IS NULL) OR (action <> 'REJECT')`
  - `chk_review_decisions_override_requires_final_value`: `(action = 'OVERRIDE' AND final_value IS NOT NULL) OR (action <> 'OVERRIDE')`
- **`evidence`:**
  - `chk_evidence_span_direct_anchor`: `evidence_type <> 'SPAN_DIRECT' OR jsonb_array_length(word_ids) > 0 OR (audio_start_ms IS NOT NULL AND audio_end_ms IS NOT NULL)`
  - `chk_evidence_absence_anchor`: `evidence_type <> 'ABSENCE_OBSERVED' OR (jsonb_array_length(word_ids) = 0 AND audio_start_ms IS NULL AND audio_end_ms IS NULL AND coverage_scope IS NOT NULL)`
  - `chk_evidence_coverage_scope_non_empty`: `coverage_scope IS NULL OR length(trim(coverage_scope)) > 0`

### Immutability Grants
- **Before:** `GRANT SELECT, INSERT, UPDATE ON review_decisions TO seap_app_role;`
- **After:**
  ```sql
  -- Kernel-level append-only immutability
  REVOKE UPDATE, DELETE, TRUNCATE ON
      rubric_revisions, rubric_criteria, evidence,
      score_proposals, score_proposal_evidence, review_decisions
  FROM seap_app_role;

  GRANT SELECT, INSERT ON
      rubric_revisions, rubric_criteria, evidence,
      score_proposals, score_proposal_evidence, review_decisions
  TO seap_app_role;
  ```

---

## 4. Migration Strategy

- Migration 003 was an untracked, unapproved local working-tree file prior to this remediation.
- In accordance with Section 7 of Astra's assignment instructions:
  > *"Because migration 003 is currently an untracked, unapproved working-tree change, Anti may amend migration 003 directly only if it has not been published/shared/applied as an accepted migration outside the local development/test environment."*
- Therefore, **migration 003 was amended directly in place**.
- Both the raw SQL file (`migrations/003_flr_run01_hitl_foundation.sql`) and the Alembic version file (`migrations/versions/003_flr_run01_hitl_foundation.py`) were amended and kept in exact semantic alignment.
- Historical migrations `001_g1_core_schema` and `002_g1_auth_identity_and_rls` were left untouched.

---

## 5. Tests Added & Suite Breakdown

### FLR Integration Test Suite (`tests/integration/test_flr_run01_integration.py` - 15 tests)
1. `test_migration_003_tables_and_rls_enabled`: Verifies all 6 FLR tables exist with RLS enabled and `pipeline_runs.rubric_revision_id` column present.
2. `test_rls_fail_closed_when_tenant_context_unset`: Verifies queries fail closed (0 rows) when tenant context is unset.
3. `test_cross_tenant_isolation_on_flr_tables`: Verifies tenant context isolates queries across all FLR tables.
4. `test_rubric_lineage_wrong_rubric_revision_for_run_rejected`: Verifies cross-rubric pipeline run link fails with SQLSTATE `23503`.
5. `test_rubric_lineage_wrong_criterion_rubric_revision_rejected`: Verifies proposal-criterion rubric revision mismatch fails with SQLSTATE `23503`.
6. `test_evidence_provenance_relational_integrity`: Verifies `score_proposal_evidence` rejects non-existent evidence, wrong run evidence, and wrong criterion evidence with SQLSTATE `23503`; valid association succeeds.
7. `test_kernel_immutability_app_user_cannot_mutate_published_tables`: Verifies `seap_app_user` cannot execute `UPDATE` or `DELETE` on any of the 6 tables (fails with SQLSTATE `42501`).
8. `test_db_check_constraints_on_review_actions`: Verifies DB CHECK constraints on `review_decisions` reject invalid payloads with SQLSTATE `23514`.
9. `test_db_check_constraints_on_evidence_types`: Verifies DB CHECK constraints on `evidence` enforce anchor invariants with SQLSTATE `23514`.
10. `test_ai_proposed_score_bounds_validation_during_review`: Verifies review fails closed when AI proposal score is outside criterion bounds.
11. `test_submission_lifecycle_enforcement_in_use_case`: Verifies review is rejected for submissions not in `READY_FOR_REVIEW` or `IN_REVIEW`.
12. `test_review_proposal_use_case_and_authorization`: Verifies instructor authorization, decision persistence, audit event, and outbox event emission.
13. `test_historical_proposal_unchanged_after_human_override`: Verifies `OVERRIDE` never mutates historical `score_proposals` row.
14. `test_concurrent_review_submission_race_condition`: Verifies 10 concurrent threads result in exactly 1 winner, 9 losers (409), exactly 1 `review_decisions`, 1 `audit_events`, and 1 `outbox_events`.
15. `test_cross_tenant_fk_rejection`: Verifies child insert referencing a parent foreign key from another tenant fails with SQLSTATE `23503`.

### Unit Tests
- `tests/unit/test_flr_rubric_domain.py` (15 tests): Value objects, immutability, bounds checking, anchor invariants, decision states.
- `tests/unit/test_flr_review_use_case.py` (11 tests): Authorization, lifecycle gating, proposal bounds, rubric lineage mismatch, stale revision conflict.

---

## 6. Exact Full-Suite Execution Record

Recorded dynamically by `tools/record_flr_run01_evidence.py`:
- **Timestamp (UTC):** 2026-09-17T02:56:38Z
- **Completed (UTC):** 2026-09-17T02:57:21Z
- **Duration:** 43.842 seconds
- **Command:** `G:\NCKH_SEAP\.venv\Scripts\python.exe -c import sys, unittest; sys.path.insert(0, 'src'); sys.path.insert(0, '.'); sys.path.insert(0, 'demo_app'); unittest.main(module=None, argv=['', 'discover', '-v', '-s', 'tests', '-t', '.'])`
- **Exit Code:** 0
- **Summary:**
  - **Total Tests:** 310
  - **Passed:** 309
  - **Skipped:** 1 (`test_live_rabbitmq_broker_connection_and_transient_queue` - live RabbitMQ broker daemon optional for unit/DB tests)
  - **Failed:** 0
  - **Errors:** 0
  - **Parse Status:** `success_clean`

---

## 7. Environment & Runtime Details

- **Operating System:** Windows 10 (10.0.19045-SP0 AMD64)
- **Python Runtime:** Python 3.11.15 (MSC v.1944 64-bit) in `G:\NCKH_SEAP\.venv`
- **Node Runtime:** v24.15.0
- **PostgreSQL Database:** PostgreSQL 16.15 (Debian 16.15-1.pgdg12+2) on x86_64-pc-linux-gnu (running via WSL daemon on `127.0.0.1:5432`)
- **FFmpeg Binary:** FFmpeg v7.1-essentials (via imageio-ffmpeg at `G:\NCKH_SEAP\.venv\Lib\site-packages\imageio_ffmpeg\binaries\ffmpeg-win-x86_64-v7.1.exe`)
- **Current Alembic Head:** `003_flr_run01_hitl_foundation`

---

## 8. Adversarial Lineage & Provenance Proofs

1. **Cross-Rubric Pipeline Run (SQLSTATE `23503`):**
   When attempting to insert a proposal with `rubric_revision_1` when the run is bound to `rubric_revision_2`:
   PostgreSQL raises `ForeignKeyViolation [SQLSTATE 23503]` on `fk_score_proposals_run_rubric`.
2. **Cross-Rubric Criterion (SQLSTATE `23503`):**
   When attempting to insert a proposal claiming `rubric_revision_1` when the criterion belongs to `rubric_revision_2`:
   PostgreSQL raises `ForeignKeyViolation [SQLSTATE 23503]` on `fk_score_proposals_criterion_rubric`.
3. **Cross-Tenant Foreign Key (SQLSTATE `23503`):**
   When attempting to insert a child row using a foreign key from another tenant:
   PostgreSQL raises `ForeignKeyViolation [SQLSTATE 23503]`.
4. **Relational Evidence Disconnect (SQLSTATE `23503`):**
   - Non-existent evidence ID: SQLSTATE `23503`.
   - Evidence from wrong run ID: SQLSTATE `23503`.
   - Evidence from wrong criterion ID: SQLSTATE `23503`.
5. **Application-Level Corrupt Lineage Detection:**
   If a proposal arrives at `ReviewProposalUseCase` with mismatched run or criterion rubric revisions, the use case fails closed by raising `CorruptProposalLineageError`.

---

## 9. Immutability Privilege Proofs

Under user `seap_app_user` (belonging to role `seap_app_role`):
- `UPDATE rubric_revisions`: SQLSTATE `42501` (`insufficient_privilege`)
- `DELETE FROM rubric_revisions`: SQLSTATE `42501`
- `UPDATE rubric_criteria`: SQLSTATE `42501`
- `DELETE FROM rubric_criteria`: SQLSTATE `42501`
- `UPDATE evidence`: SQLSTATE `42501`
- `DELETE FROM evidence`: SQLSTATE `42501`
- `UPDATE score_proposals`: SQLSTATE `42501`
- `DELETE FROM score_proposals`: SQLSTATE `42501`
- `UPDATE score_proposal_evidence`: SQLSTATE `42501`
- `DELETE FROM score_proposal_evidence`: SQLSTATE `42501`
- `UPDATE review_decisions`: SQLSTATE `42501`
- `DELETE FROM review_decisions`: SQLSTATE `42501`

---

## 10. Concurrency & Atomicity Counts

In `test_concurrent_review_submission_race_condition`:
- **Concurrent Workers:** 10 threads simulating instructors submitting review decisions for the same proposal concurrently.
- **Winner Count:** Exactly 1 thread receives HTTP 200 / Success.
- **Loser Count:** Exactly 9 threads receive HTTP 409 / Stale Revision Conflict.
- **Database Row Assertions on Winner:**
  - `review_decisions`: Exactly 1 row persisted.
  - `audit_events`: Exactly 1 row persisted with action `HUMAN_REVIEW_DECISION_SUBMITTED`.
  - `outbox_events`: Exactly 1 row persisted with topic `flr.review.decision.v1`.
- **Atomicity:** All three rows are persisted within the single `tenant_transaction_scope` transaction.

---

## 11. Known Limitations

1. **Live AMQP Broker Daemon:** The live RabbitMQ broker test is skipped during automated test runs if no RabbitMQ service is active on `localhost:5672`. Outbox persistence to PostgreSQL is fully tested and verified.
2. **Cloud ASR Transport:** ASR unit tests default to offline mock/fixtures unless live Groq credentials and explicit user consent are passed via form data.

---

## 12. NOT TESTED Section (Explicit Boundaries)

The following components were intentionally excluded from this run per reviewer mandate:
- **FLR-RUN02 to FLR-RUN08:** Feedback loops, active learning selectors, calibration pipelines, and evaluation harnesses remain locked.
- **RAG & Vector Embeddings:** pgvector schemas, embedding indexing, and retrieval rankers remain locked.
- **Model Fine-Tuning:** LoRA adapters, dataset builders, and checkpoint trainers remain locked.
- **Multi-Node Distributed Failover:** Automated failover across physical PostgreSQL replica clusters.

---

## 13. SHA-256 File Provenance

```text
5e1ec01f78ce8ff6de1bbda3f56330f4bb3049bd0bb886c0ea1de2029048a1c7  migrations/003_flr_run01_hitl_foundation.sql
3be49cef50cf42ac13e3cfa4a400efb27e46b7f4d5ea1077f99a0ddacd017b0e  migrations/versions/003_flr_run01_hitl_foundation.py
447137a2611dbcd83dd14dfe101c89a6c45c2e3b3ea3ac2d795568297d72df8d  src/seap/domain/__init__.py
30ec86428a46e4d02fbcf3a1805838abff1f52ec133ec98d4a3dffe1e2da793a  src/seap/domain/exceptions.py
5d2e9fa75c596765d3565dabf13c19afefe731935e7f24f2e78f6c787eef3aee  src/seap/domain/rubric.py
043cd7387b1960b0b3dba52c0e7c658ecde515cab2e39c6c9c56bcdfa279918a  src/seap/domain/proposal.py
9dcb8673129f7b681050be1ef2532f94092cdc7d20f14ca81419fcf085851916  src/seap/domain/evidence.py
b7202d4d570914dc9224a0793dd8cba57e5041a1915d3bba2c65b7aaa81a8bf8  src/seap/domain/review.py
12f43c8ca816dbfd00bde1493d4835076f2d1422e53619aa33cc60024622d589  src/seap/application/use_cases/review_proposal.py
19617d857661a30504ac5f7ff6fef40f26b078b4c054717fe2826ce6319acd26  tests/unit/test_flr_rubric_domain.py
6c4977dc677eaebf0f65dbbc77dad541d09d8f363872c7c03b80d73df95b7265  tests/unit/test_flr_review_use_case.py
d2672663407bf61f59f82eeb404a360aed09b1606d5ce68ad7c5d050a202af3e  tests/integration/test_flr_run01_integration.py
c9e4dfb97dc5af34f75bea206ead419c0e1477a278111dfb8acead63f1eae54f  tests/integration/test_g1_auth_rls_integration.py
cd654bfde02276152075e8b796f5e4bb70b4116929a7a4b478b4d543b5bc44e1  tools/record_flr_run01_evidence.py
```

---

## 14. Halting Confirmation

All tasks and success criteria for `FLR-RUN01B` have been fully implemented, empirically tested, and recorded.
Per Astra's assignment instructions, execution is hereby **halted**.
Anti will not proceed to `FLR-RUN02`, RAG, or any fine-tuning workflows until Reviewer Astra has inspected this handoff report and issued an updated review verdict.
