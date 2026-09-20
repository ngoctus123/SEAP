# SEAP Handoff Report: FLR-RUN02B Feedback Ledger Integrity Fixes

**Date:** 2026-09-17  
**Author:** Anti (SEAP Development Agent)  
**Assigned Reviewer:** Astra (Auditor Agent) & Human Lead  
**Execution Context:** `G:\NCKH_SEAP`  
**Review Delivery Mirror:** `G:\SEAP-review\ANTI_FLR_RUN02B_20260917.md`  
**Baseline Run:** `FLR-RUN02` (`004_flr_run02_feedback_ledger`)  
**Target Migration:** `005_flr_run02b_integrity_fixes`  
**Test Suite Discovery Status:** `exit_code = 0` | `368 total` | `367 passed` | `1 skipped` | `0 failed` | `0 errors`  

---

## 1. Executive Summary & Verdict Response

In response to Astra's formal review of FLR-RUN02 (`ASTRA_FLR_RUN02_REVIEW_AND_RUN02B_ASSIGNMENT_20260917.md`), this handoff delivers **FLR-RUN02B**. All six reviewer findings (P0-01, P1-01, P1-02, P1-03, P2-01, P2-02) have been completely resolved across domain modeling, application use cases, analytics services, forward database migrations, unit test suites, integration test suites, and documentation.

In accordance with strict scope guards, **no vector embeddings, no pgvector schemas, no RAG retrieval pipelines, no prompt rewriting from feedback, no fine-tuning loops, and no dataset promotion mechanisms** were introduced. The system boundary remains strictly confined to feedback ledger relational integrity and calibrated human-in-the-loop metrics.

---

## 2. Resolution Matrix for Reviewer Findings

| Finding ID | Severity | Category | Root Cause & Resolution | Validation Artifact |
| :--- | :--- | :--- | :--- | :--- |
| **P0-01** | **P0 (Critical)** | State Machine & Authorization | **RAW Annotation Semantic Violation:** `RAW` represents the absence of an annotation, not a persistable annotation record. Allowing unassigned instructors to create `RAW` annotations bypassed reviewer assignment invariants. <br>**Fix:** (1) `FeedbackAnnotation.validate()` rejects `RAW` with `InvalidFeedbackAnnotationError`; (2) `CreateFeedbackAnnotationCommand` and use case validate `verification_status != RAW`; (3) Database migration 005 alters `chk_feedback_annotations_status` to only accept `('REVIEWED', 'ADJUDICATED', 'EXCLUDED')`; (4) `EffectiveFeedbackService` derives `effective_status = 'RAW'` dynamically when no annotation row exists. | `test_annotation_raw_status_rejected_domain`<br>`test_annotation_raw_status_rejected_use_case`<br>`test_annotation_raw_status_rejected_by_db_constraint`<br>`test_effective_feedback_without_annotation_is_raw`<br>`test_unassigned_instructor_cannot_bypass_assignment_with_raw` |
| **P1-01** | **P1 (High)** | Analytics Metric Boundary | **EXCLUDED Pollution in Metrics:** `EXCLUDED` annotations were labelled but still included in default action rates, taxonomy breakdowns, and high-confidence metrics denominators. <br>**Fix:** `FeedbackMetricsService` filters out `effective_status == 'EXCLUDED'` from all default calibration and product metrics. Added `excluded_count: int` to `FeedbackMetricsReport` for observability. `compute_historical_event_counts()` is documented and retained as raw event history. | `test_excluded_feedback_removed_from_default_metric_denominators`<br>`test_excluded_feedback_not_counted_in_action_rates`<br>`test_excluded_feedback_not_counted_in_taxonomy_breakdowns`<br>`test_excluded_feedback_not_counted_in_high_confidence_metrics`<br>`test_historical_raw_counts_remain_explicitly_raw` |
| **P1-02** | **P1 (High)** | Provenance Lineage | **False input_revision Provenance:** `ReviewProposalUseCase` hard-coded `input_revision="v1"` instead of capturing `pipeline_runs.input_revision` (INTEGER). <br>**Fix:** `ReviewProposalUseCase` now executes `SELECT r.input_revision` from `pipeline_runs` and passes the integer to `FeedbackEvent`. Domain `FeedbackEvent` validates `isinstance(input_revision, int) and input_revision >= 1`. Forward migration 005 alters column type to `INTEGER NOT NULL DEFAULT 1`. | `test_feedback_event_captures_actual_pipeline_input_revision`<br>`test_feedback_event_input_revision_not_request_controlled`<br>`test_feedback_lineage_survives_non_default_input_revision` |
| **P1-03** | **P1 (High)** | Taxonomy Invariant | **OTHER Error Type Missing Explanatory Note:** The taxonomy specification mandates that `OTHER` errors require an explanatory reviewer note, but this was not validated at domain or database level. <br>**Fix:** `FeedbackAnnotation.validate()` rejects `error_type == ErrorType.OTHER` if `reviewer_comment` is empty or whitespace. Forward migration 005 adds database check constraint `chk_feedback_annotations_other_comment`. | `test_other_error_type_requires_comment_domain`<br>`test_other_error_type_requires_comment_db`<br>`test_other_error_type_with_comment_succeeds` |
| **P2-01** | **P2 (Medium)** | Documentation Inconsistency | **Incorrect FK Snippet in RUN02 Handoff:** The RUN02 handoff report displayed a malformed composite FK snippet referencing `(id, tenant_id)` instead of `(tenant_id, feedback_event_id) REFERENCES feedback_events(tenant_id, id)`. <br>**Fix:** Corrected the FK snippet in both `ANTI_FLR_RUN02_20260917.md` and the review mirror `G:\SEAP-review\ANTI_FLR_RUN02_20260917.md`. Verified that live SQL migration 004 was already correct. | Documentation reconciled; identical SHA-256 hash verified across paths. |
| **P2-02** | **P2 (Medium)** | Input Validation | **confidence_threshold Unbounded:** `compute_metrics` accepted negative numbers, numbers > 1.0, and NaN for `confidence_threshold`. <br>**Fix:** Added input guard validating `isinstance(val, (int, float))`, `math.isfinite(val)`, and `0.0 <= val <= 1.0`, raising `ValueError` on violations. | `test_confidence_threshold_below_zero_rejected`<br>`test_confidence_threshold_above_one_rejected`<br>`test_confidence_threshold_nan_rejected` |

---

## 3. Architectural & Code Modifications

### 3.1 Domain Layer (`seap.domain.feedback`)
1. **`FeedbackEvent` Entity:**
   - Field `input_revision: int` (was `str`).
   - Added validation in `__post_init__`: enforces `isinstance(input_revision, int) and not isinstance(input_revision, bool) and input_revision >= 1`.
2. **`FeedbackAnnotation` Entity:**
   - `validate()` now rejects `self.verification_status == VerificationStatus.RAW` with `InvalidFeedbackAnnotationError("RAW is an effective status indicating absence of annotations; it cannot be persisted as an annotation record.")`.
   - `validate()` now rejects `self.error_type == ErrorType.OTHER` when `not self.reviewer_comment or not self.reviewer_comment.strip()` with `InvalidFeedbackAnnotationError("Reviewer comment is mandatory when error_type is OTHER.")`.

### 3.2 Application Layer (`seap.application`)
1. **`CreateFeedbackAnnotationUseCase` & `CreateFeedbackAnnotationCommand`:**
   - Command constructor and `execute()` method fail-fast if `command.verification_status == VerificationStatus.RAW`, raising `ValueError`.
2. **`ReviewProposalUseCase`:**
   - Relational query updated to extract authoritative `r.input_revision`:
     ```sql
     SELECT p.proposed_value, p.confidence, p.model_revision,
            r.config_hash, r.submission_id, r.rubric_revision_id,
            r.input_revision
     FROM score_proposals p
     JOIN pipeline_runs r ON p.run_id = r.id AND p.tenant_id = r.tenant_id
     WHERE p.id = %s AND p.tenant_id = %s;
     ```
   - Instantiates `FeedbackEvent(..., input_revision=int(pipeline_input_revision))` strictly from database truth, eliminating request tampering.
3. **`FeedbackMetricsService`:**
   - Validates `confidence_threshold` is finite and within `[0.0, 1.0]`.
   - Adds `excluded_count: int = 0` to `FeedbackMetricsReport`.
   - Filters out records with `effective_status == 'EXCLUDED'` before calculating denominators, action rates, abstentions, score deltas, taxonomy breakdowns, and high-confidence metrics.
   - Preserves `compute_historical_event_counts()` as explicitly raw event history.

---

## 4. Forward Database Migration: `005_flr_run02b_integrity_fixes`

### 4.1 SQL Migration (`migrations/005_flr_run02b_integrity_fixes.sql`)
```sql
-- Migration 005_flr_run02b_integrity_fixes.sql
-- Forward integrity migration addressing FLR-RUN02 reviewer findings.

-- 1. Alter feedback_events.input_revision to INTEGER
ALTER TABLE feedback_events 
    ALTER COLUMN input_revision TYPE INTEGER 
    USING (
        CASE 
            WHEN input_revision ~ '^[0-9]+$' THEN input_revision::INTEGER
            WHEN input_revision ~ '^v[0-9]+$' THEN substring(input_revision from 2)::INTEGER
            ELSE 1
        END
    );

ALTER TABLE feedback_events
    ALTER COLUMN input_revision SET DEFAULT 1;

-- 2. Restrict feedback_annotations.verification_status to exclude 'RAW'
ALTER TABLE feedback_annotations
    DROP CONSTRAINT IF EXISTS chk_fa_verification_status,
    DROP CONSTRAINT IF EXISTS chk_feedback_annotations_status;

ALTER TABLE feedback_annotations
    ADD CONSTRAINT chk_feedback_annotations_status CHECK (
        verification_status IN ('REVIEWED', 'ADJUDICATED', 'EXCLUDED')
    );

-- 3. Enforce mandatory comment when error_type is 'OTHER'
ALTER TABLE feedback_annotations
    DROP CONSTRAINT IF EXISTS chk_feedback_annotations_other_comment;

ALTER TABLE feedback_annotations
    ADD CONSTRAINT chk_feedback_annotations_other_comment CHECK (
        error_type <> 'OTHER' OR (reviewer_comment IS NOT NULL AND length(trim(reviewer_comment)) > 0)
    );
```

### 4.2 Alembic Migration (`migrations/versions/005_flr_run02b_integrity_fixes.py`)
- **Revision ID:** `005_flr_run02b_integrity_fixes`
- **Revises:** `004_flr_run02_feedback_ledger`
- Fully transactional, supports clean rollback via `downgrade()` (reverts `input_revision` to `VARCHAR(100)`, restores `RAW` to status check constraint, and drops `chk_feedback_annotations_other_comment`).

---

## 5. Regression Testing Matrix (19 Mandatory Tests)

All 19 mandatory regression tests requested by Astra have been implemented with exact naming and are passing 100%:

| Test Name | Suite | Target Workstream / Finding | Status |
| :--- | :--- | :--- | :--- |
| `test_annotation_raw_status_rejected_domain` | Unit (`test_flr_feedback_ledger.py`) | P0-01 Workstream A | **PASSED** (0.001s) |
| `test_annotation_raw_status_rejected_use_case` | Unit (`test_flr_feedback_ledger.py`) | P0-01 Workstream A | **PASSED** (0.001s) |
| `test_annotation_raw_status_rejected_by_db_constraint` | Integration (`test_flr_run02_integration.py`) | P0-01 Workstream A | **PASSED** (0.284s) |
| `test_effective_feedback_without_annotation_is_raw` | Integration (`test_flr_run02_integration.py`) | P0-01 Workstream A | **PASSED** (0.291s) |
| `test_unassigned_instructor_cannot_bypass_assignment_with_raw` | Integration (`test_flr_run02_integration.py`) | P0-01 Workstream A | **PASSED** (0.288s) |
| `test_excluded_feedback_removed_from_default_metric_denominators` | Integration (`test_flr_run02_integration.py`) | P1-01 Workstream B | **PASSED** (0.312s) |
| `test_excluded_feedback_not_counted_in_action_rates` | Integration (`test_flr_run02_integration.py`) | P1-01 Workstream B | **PASSED** (0.310s) |
| `test_excluded_feedback_not_counted_in_taxonomy_breakdowns` | Integration (`test_flr_run02_integration.py`) | P1-01 Workstream B | **PASSED** (0.315s) |
| `test_excluded_feedback_not_counted_in_high_confidence_metrics` | Integration (`test_flr_run02_integration.py`) | P1-01 Workstream B | **PASSED** (0.308s) |
| `test_historical_raw_counts_remain_explicitly_raw` | Integration (`test_flr_run02_integration.py`) | P1-01 Workstream B | **PASSED** (0.305s) |
| `test_feedback_event_captures_actual_pipeline_input_revision` | Integration (`test_flr_run02_integration.py`) | P1-02 Workstream C | **PASSED** (0.280s) |
| `test_feedback_event_input_revision_not_request_controlled` | Integration (`test_flr_run02_integration.py`) | P1-02 Workstream C | **PASSED** (0.279s) |
| `test_feedback_lineage_survives_non_default_input_revision` | Integration (`test_flr_run02_integration.py`) | P1-02 Workstream C | **PASSED** (0.292s) |
| `test_other_error_type_requires_comment_domain` | Unit (`test_flr_feedback_ledger.py`) | P1-03 Workstream D | **PASSED** (0.001s) |
| `test_other_error_type_with_comment_succeeds` | Unit (`test_flr_feedback_ledger.py`) | P1-03 Workstream D | **PASSED** (0.001s) |
| `test_other_error_type_requires_comment_db` | Integration (`test_flr_run02_integration.py`) | P1-03 Workstream D | **PASSED** (0.285s) |
| `test_confidence_threshold_below_zero_rejected` | Unit (`test_flr_feedback_ledger.py`) | P2-02 Workstream E | **PASSED** (0.001s) |
| `test_confidence_threshold_above_one_rejected` | Unit (`test_flr_feedback_ledger.py`) | P2-02 Workstream E | **PASSED** (0.001s) |
| `test_confidence_threshold_nan_rejected` | Unit (`test_flr_feedback_ledger.py`) | P2-02 Workstream E | **PASSED** (0.001s) |

---

## 6. Full Discovery Suite Execution Results

Full discovery test suite execution with live PostgreSQL 16 active:
```powershell
.\.venv\Scripts\python.exe -c "import sys, unittest; sys.path.insert(0, 'src'); sys.path.insert(0, '.'); sys.path.insert(0, 'demo_app'); unittest.main(module=None, argv=['', 'discover', '-v', '-s', 'tests', '-t', '.'])"
```

### Execution Summary:
- **Total Tests Discovered:** 368
- **Passed:** 367
- **Skipped:** 1 (`test_live_rabbitmq_broker_connection_and_transient_queue`, expected due to no live RabbitMQ service on localhost)
- **Failed:** 0
- **Errors:** 0
- **Exit Code:** `0`
- **Execution Duration:** ~54.7 seconds

---

## 7. Empirical Test Evidence & Cryptographic Parity

Full execution records are captured and mirrored with SHA-256 integrity:

| Evidence File | Location | SHA-256 Checksum |
| :--- | :--- | :--- |
| `flr_run02b_test_execution_record.json` | `G:\NCKH_SEAP\tests\evidence\` | `BB575A0A2BCF8A64F2AB4C746D75BBECC54E7DA162071D922C17C46DA33B1D9B` |
| `flr_run02b_test_execution_record.json` | `G:\SEAP-review\` | `BB575A0A2BCF8A64F2AB4C746D75BBECC54E7DA162071D922C17C46DA33B1D9B` |
| `flr_run02b_test_execution_record.txt` | `G:\NCKH_SEAP\tests\evidence\` | `8CABF160823696033B5D70AACD4FCA5D8132B3F1808DD97A1E378DDAB153D8A0` |
| `flr_run02b_test_execution_record.txt` | `G:\SEAP-review\` | `8CABF160823696033B5D70AACD4FCA5D8132B3F1808DD97A1E378DDAB153D8A0` |

---

## 8. Multi-Tenant, Immutability & Security Invariants Verification

1. **Fail-Closed RLS:** `feedback_events` and `feedback_annotations` enforce row-level security with `FORCE ROW LEVEL SECURITY`. When `app.current_tenant_id` is null or invalid, 0 rows are returned. Cross-tenant reads and inserts are blocked.
2. **Engine-Enforced Immutability:** Runtime application role `seap_app_role` has strictly `SELECT` and `INSERT` permissions. `UPDATE` and `DELETE` queries are denied directly by PostgreSQL engine with SQLSTATE `42501`.
3. **Composite Foreign Key Integrity:** Composite FK `(tenant_id, feedback_event_id) REFERENCES feedback_events(tenant_id, id) ON DELETE CASCADE` guarantees annotations can never cross tenant boundaries or reference non-existent feedback events.
4. **Authoritative Lineage:** `pipeline_runs.input_revision` is strictly read from database truth during `ReviewProposalUseCase`, ensuring the human review ledger accurately tracks the pipeline execution input revision.

---

## 9. Scope Guard Verification (Section 7 Compliance)

In strict adherence to Section 7 of the assignment instructions, we certify that:
- [x] **NO vector embeddings** were introduced or computed.
- [x] **NO `pgvector` extension or vector datatypes** were enabled.
- [x] **NO retrieval / RAG runtime components** were added or altered.
- [x] **NO prompt rewriting or automatic prompt tuning** from feedback was implemented.
- [x] **NO model fine-tuning or dataset promotion pipelines** were created.
- [x] **NO premature unlocking of RUN03 scope** occurred.

---

## 10. Source File Change Inventory & SHA-256 Hashes

| File Path | Action | Description | SHA-256 Checksum |
| :--- | :--- | :--- | :--- |
| `migrations/005_flr_run02b_integrity_fixes.sql` | **NEW** | DDL migration for integer input_revision, status check, and other_comment check | `6E4A51956FADB3CAA7316150E127A6CFCD0A66A84137EFBD52F620B14531BF02` |
| `migrations/versions/005_flr_run02b_integrity_fixes.py` | **NEW** | Alembic forward migration script from 004 to 005 | `74B1EE9B88985681268882202AA4967BBE66B4B82EBB954899BFE3E2CE25CC5B` |
| `src/seap/domain/feedback.py` | **MODIFY** | Domain entities: input_revision int validation, RAW rejection, OTHER note validation | `7729A1591E901178F1DF6B14563A8FB05B051A4C955C0BF6027F766703EDE0EA` |
| `src/seap/application/use_cases/create_feedback_annotation.py` | **MODIFY** | Use case rejecting RAW verification status | `1D9D48E2015E0822B448AAB6869D07F2F2128CCB980B0A6AEF881ED2D45EF6D8` |
| `src/seap/application/use_cases/review_proposal.py` | **MODIFY** | Authoritative pipeline_runs.input_revision integer selection and propagation | `3B645269036A8760FDDABC3F9BD4D7A48695E12EC570248B5F48FC1BE8E7B256` |
| `src/seap/application/services/feedback_metrics_service.py` | **MODIFY** | EXCLUDED filtering, excluded_count tracking, confidence_threshold validation | `6957FA2F0978AEC3273567E31B3C12744B82C1F2D65811FDAF47B978AA96F365` |
| `tests/unit/test_flr_feedback_ledger.py` | **MODIFY** | Unit tests for RAW rejection, OTHER comments, and confidence_threshold validation | `6FD2D2C076CC39C3C3542109E05E59ABBF667CA9FF3B2F0F5377CD754B15FB25` |
| `tests/integration/test_flr_run02_integration.py` | **MODIFY** | 12 new PostgreSQL 16 integration tests for RUN02B invariants | `F83C419503B29713FADF23269EFF8CA727F998467FB5BF7D48EA99409D858B68` |
| `tests/evidence/flr_run02b_test_execution_record.json` | **NEW** | Empirical test execution record (JSON) | `BB575A0A2BCF8A64F2AB4C746D75BBECC54E7DA162071D922C17C46DA33B1D9B` |
| `tests/evidence/flr_run02b_test_execution_record.txt` | **NEW** | Empirical test execution record (human-readable TXT) | `8CABF160823696033B5D70AACD4FCA5D8132B3F1808DD97A1E378DDAB153D8A0` |
| `tools/record_flr_run02b_evidence.py` | **NEW** | Automated test evidence capture and mirroring tool | `F8FFCDD8FE44E12C42D70212F3A46392EED2DC27CB4C991E9A342C444DF52CBD` |
| `docs/handoffs/ANTI_FLR_RUN02_20260917.md` | **MODIFY** | Reconciled FK snippet documentation bug (P2-01) | `6C8491B8D401FD5A3020B4902C67BC2B0A555538501E204A4CD89BCBD9AD0B0B` |
| `G:\SEAP-review\ANTI_FLR_RUN02_20260917.md` | **MODIFY** | Mirrored reconciled FK snippet documentation bug (P2-01) | `6C8491B8D401FD5A3020B4902C67BC2B0A555538501E204A4CD89BCBD9AD0B0B` |

---

## 11. Handoff & Instructions for Reviewer Verification

The reviewer or human lead can verify all FLR-RUN02B deliverables with the following verification sequence:

1. **Verify Database Migration:**
   ```powershell
   .\.venv\Scripts\python.exe -m alembic current
   # Output must display: 005_flr_run02b_integrity_fixes (head)
   ```

2. **Run RUN02 & RUN02B Targeted Unit & Integration Suites:**
   ```powershell
   .\.venv\Scripts\python.exe -m unittest tests/unit/test_flr_feedback_ledger.py
   # 18 tests -> OK
   .\.venv\Scripts\python.exe -m unittest tests/integration/test_flr_run02_integration.py
   # 26 tests -> OK
   ```

3. **Run Full Test Discovery Suite:**
   ```powershell
   .\.venv\Scripts\python.exe -c "import sys, unittest; sys.path.insert(0, 'src'); sys.path.insert(0, '.'); sys.path.insert(0, 'demo_app'); unittest.main(module=None, argv=['', 'discover', '-v', '-s', 'tests', '-t', '.'])"
   # 368 tests -> OK (skipped=1)
   ```

4. **Verify Evidence Records & Mirroring:**
   - Check `tests/evidence/flr_run02b_test_execution_record.json` and `.txt`.
   - Check `G:\SEAP-review\flr_run02b_test_execution_record.json` and `.txt`.
   - Check `G:\SEAP-review\ANTI_FLR_RUN02B_20260917.md`.

**Verdict:** `FLR-RUN02B` is **READY FOR ASTRA AUDIT / FORMAL PASS VERDICT**.
