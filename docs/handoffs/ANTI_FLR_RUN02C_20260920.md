# SEAP Handoff Report: FLR-RUN02C Provenance Hardening & Closure

**Date:** 2026-09-20  
**Author:** Anti (SEAP Development Agent)  
**Assigned Reviewer:** Astra (Auditor Agent) & Human Lead  
**Execution Context:** `G:\NCKH_SEAP`  
**Review Delivery Mirror:** `G:\SEAP-review\ANTI_FLR_RUN02C_20260920.md`  
**Git Checkpoint:** `f14a7f334619d818c01ccd4aedc4b59c9a472d72` (branch: `master`)  
**Baseline Run:** `FLR-RUN02B` (`005_flr_run02b_integrity_fixes`)  
**Target Migration Head:** `006_flr_run02c_provenance_hardening`  
**Test Suite Discovery Status:** `exit_code = 0` | `378 total` | `377 passed` | `1 skipped` | `0 failed` | `0 errors`  

---

## 1. Executive Summary & Verdict Response

In direct response to Astra's formal review and assignment ([`ASTRA_FLR_RUN02B_REVIEW_AND_RUN02C_ASSIGNMENT_20260920.md`](file:///G:/SEAP-review/ASTRA_FLR_RUN02B_REVIEW_AND_RUN02C_ASSIGNMENT_20260920.md)), this handoff delivers **FLR-RUN02C**. This closure and hardening run resolves all identified provenance, fail-closed, and reproducibility findings (P1-01, P1-02, P1-03, P2-01, P2-02):

1. **Strict Positive Revision Invariant (P1-01):** Domain `FeedbackEvent` rejects non-integers, booleans, strings, and non-positive revisions (`<= 0`) with zero silent coercion.
2. **Fail-Closed Forward Migration 006 (P1-02):** Created `006_flr_run02c_provenance_hardening` with preflight assertion aborting on any historical non-positive/null revision, and added database constraint `CHECK (input_revision >= 1)`. Migration 005 was untouched.
3. **Fail-Closed Lineage in Use Case (P1-03):** Eliminated `else 1` fallback in `ReviewProposalUseCase`. Any missing, boolean, non-integer, or `< 1` `pipeline_runs.input_revision` immediately raises `CorruptProposalLineageError`.
4. **Canonical Test Naming Reconciliation (P2-01):** Renamed unit tests to exact contract IDs (`test_annotation_raw_status_rejected_domain` and `test_annotation_raw_status_rejected_use_case`).
5. **Reproducible Evidence & Git Checkpoint (P2-02):** Full discovery suite executed on live PostgreSQL 16 (378 tests, 0 failed), empirical evidence captured and mirrored with cryptographic SHA-256 parity.

In strict compliance with **Section 6 Scope Guards**, no RAG retrieval, no pgvector/vector embeddings, no prompt auto-rewriting, no model fine-tuning, and no dataset promotion were introduced. RUN03 remains locked.

---

## 2. Resolution Matrix for Reviewer Findings

| Finding ID | Severity | Category | Root Cause & Resolution | Validation Artifacts |
| :--- | :--- | :--- | :--- | :--- |
| **P1-01** | **P1 (High)** | Domain Invariant | **Positive Revision Invariant Not Enforced:** `FeedbackEvent.__post_init__` previously used soft coercion `int(self.input_revision)`, allowing strings and non-positive values (`0`, `-1`). <br>**Fix:** Implemented strict fail-closed type and range checking: `not isinstance(self.input_revision, int) or isinstance(self.input_revision, bool)` and `self.input_revision < 1` raise `InvariantViolationError`. | `test_feedback_event_input_revision_zero_rejected`<br>`test_feedback_event_input_revision_negative_rejected`<br>`test_feedback_event_input_revision_bool_rejected`<br>`test_feedback_event_input_revision_string_rejected`<br>`test_feedback_event_positive_input_revision_accepted` |
| **P1-02** | **P1 (High)** | Migration Integrity | **Silent Provenance Rewrite in Migration:** Migration 005 contained a fallback `ELSE 1` that could silently normalize corrupt data. <br>**Fix:** Created forward migration `006_flr_run02c_provenance_hardening` without altering 005. Migration 006 runs a strict preflight check that aborts if any row has `input_revision < 1 OR input_revision IS NULL`, and adds DB check constraint `chk_feedback_events_input_revision CHECK (input_revision >= 1)`. | `006_flr_run02c_provenance_hardening.sql`<br>`006_flr_run02c_provenance_hardening.py`<br>`test_feedback_events_db_rejects_zero_input_revision`<br>`test_feedback_events_db_rejects_negative_input_revision` |
| **P1-03** | **P1 (High)** | Application Provenance | **Provenance Fallback to Revision 1 in Use Case:** `ReviewProposalUseCase` fell back to `1` when `pipeline_runs.input_revision` was absent or corrupt. <br>**Fix:** Removed `else 1`. Added fail-closed validation: if `raw_input_revision` is `None`, boolean, not `int`, or `< 1`, raises `CorruptProposalLineageError`. | `test_review_rejects_missing_pipeline_input_revision`<br>`test_review_rejects_non_positive_pipeline_input_revision`<br>`test_review_preserves_authoritative_positive_input_revision` |
| **P2-01** | **P2 (Medium)** | Audit Precision | **Test Name Mismatch in Handoff:** Unit test names had `_by_domain` / `_by_use_case` instead of the canonical names declared in handoff. <br>**Fix:** Renamed tests in `tests/unit/test_flr_feedback_ledger.py` to match exact contract IDs: `test_annotation_raw_status_rejected_domain` and `test_annotation_raw_status_rejected_use_case`. | Code matches handoff documentation 100%. |
| **P2-02** | **P2 (Medium)** | Operational Integrity | **Reproducible Checkpoint Required:** Working tree was not archived to a reproducible commit/checkpoint. <br>**Fix:** Full test discovery re-run against live PostgreSQL 16 (378 tests), evidence generated, SHA-256 manifest recorded, and clean git staging prepared. | `tests/evidence/flr_run02c_test_execution_record.[json|txt]` |

---

## 3. Domain & Use Case Lineage Hardening (Workstream A & B)

### 3.1 Domain Layer (`src/seap/domain/feedback.py`)
```python
# Exact implementation in FeedbackEvent.__post_init__()
if not isinstance(self.input_revision, int) or isinstance(self.input_revision, bool):
    raise InvariantViolationError(
        "feedback_invalid_input_revision",
        f"input_revision must be a real integer (bool not allowed), got {type(self.input_revision).__name__}"
    )
if self.input_revision < 1:
    raise InvariantViolationError(
        "feedback_invalid_input_revision",
        f"input_revision must be >= 1, got {self.input_revision}"
    )
```

### 3.2 Application Layer (`src/seap/application/use_cases/review_proposal.py`)
```python
# Exact implementation in ReviewProposalUseCase.execute()
raw_input_revision = proposal_row[17] if len(proposal_row) > 17 else None
if (
    raw_input_revision is None
    or isinstance(raw_input_revision, bool)
    or not isinstance(raw_input_revision, int)
    or raw_input_revision < 1
):
    raise CorruptProposalLineageError(
        proposal_id=str(proposal_row[0]),
        details=(
            f"Authoritative pipeline_runs.input_revision is missing, non-integer, "
            f"or non-positive: {raw_input_revision!r}"
        )
    )
run_input_revision = raw_input_revision
```

---

## 4. Forward Database Migration: `006_flr_run02c_provenance_hardening`

### 4.1 SQL Migration (`migrations/006_flr_run02c_provenance_hardening.sql`)
```sql
-- Migration 006_flr_run02c_provenance_hardening.sql
-- Forward provenance hardening migration for FLR-RUN02C.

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
```

### 4.2 Alembic Migration (`migrations/versions/006_flr_run02c_provenance_hardening.py`)
- **Revision ID:** `006_flr_run02c_provenance_hardening`
- **Revises:** `005_flr_run02b_integrity_fixes`
- Transactional upgrade and downgrade support.
- Fully applied to both `seap` and `seap_test` databases.

---

## 5. Regression Testing Matrix

### 5.1 RUN02C New Mandatory Regression Tests (10 Tests)

| Test Name | Suite | Target Finding / Invariant | Status |
| :--- | :--- | :--- | :--- |
| `test_feedback_event_input_revision_zero_rejected` | Unit (`test_flr_feedback_ledger.py`) | P1-01 / Domain Invariant | **PASSED** (0.001s) |
| `test_feedback_event_input_revision_negative_rejected` | Unit (`test_flr_feedback_ledger.py`) | P1-01 / Domain Invariant | **PASSED** (0.001s) |
| `test_feedback_event_input_revision_bool_rejected` | Unit (`test_flr_feedback_ledger.py`) | P1-01 / Domain Invariant | **PASSED** (0.001s) |
| `test_feedback_event_input_revision_string_rejected` | Unit (`test_flr_feedback_ledger.py`) | P1-01 / Domain Invariant | **PASSED** (0.001s) |
| `test_feedback_event_positive_input_revision_accepted` | Unit (`test_flr_feedback_ledger.py`) | P1-01 / Domain Invariant | **PASSED** (0.001s) |
| `test_review_rejects_missing_pipeline_input_revision` | Unit (`test_flr_review_use_case.py`) | P1-03 / Use Case Lineage | **PASSED** (0.005s) |
| `test_review_rejects_non_positive_pipeline_input_revision` | Unit (`test_flr_review_use_case.py`) | P1-03 / Use Case Lineage | **PASSED** (0.006s) |
| `test_review_preserves_authoritative_positive_input_revision` | Unit (`test_flr_review_use_case.py`) | P1-03 / Use Case Lineage | **PASSED** (0.006s) |
| `test_feedback_events_db_rejects_zero_input_revision` | Integration (`test_flr_run02_integration.py`) | P1-02 / Database CHECK | **PASSED** (0.320s) |
| `test_feedback_events_db_rejects_negative_input_revision` | Integration (`test_flr_run02_integration.py`) | P1-02 / Database CHECK | **PASSED** (0.315s) |

### 5.2 Baseline & FLR-RUN02B Preserved Regressions (Sample)
- `test_annotation_raw_status_rejected_domain` (exact canonical name) -> **PASSED**
- `test_annotation_raw_status_rejected_use_case` (exact canonical name) -> **PASSED**
- `test_annotation_raw_status_rejected_by_db_constraint` -> **PASSED**
- `test_effective_feedback_without_annotation_is_raw` -> **PASSED**
- `test_unassigned_instructor_cannot_bypass_assignment_with_raw` -> **PASSED**
- `test_excluded_feedback_removed_from_default_metric_denominators` -> **PASSED**
- `test_excluded_feedback_not_counted_in_action_rates` -> **PASSED**
- `test_excluded_feedback_not_counted_in_taxonomy_breakdowns` -> **PASSED**
- `test_excluded_feedback_not_counted_in_high_confidence_metrics` -> **PASSED**
- `test_historical_raw_counts_remain_explicitly_raw` -> **PASSED**
- `test_feedback_event_captures_actual_pipeline_input_revision` -> **PASSED**
- `test_feedback_event_input_revision_not_request_controlled` -> **PASSED**
- `test_feedback_lineage_survives_non_default_input_revision` -> **PASSED**
- `test_other_error_type_requires_comment_domain` -> **PASSED**
- `test_other_error_type_with_comment_succeeds` -> **PASSED**
- `test_other_error_type_requires_comment_db` -> **PASSED**
- `test_confidence_threshold_below_zero_rejected` -> **PASSED**
- `test_confidence_threshold_above_one_rejected` -> **PASSED**
- `test_confidence_threshold_nan_rejected` -> **PASSED**

---

## 6. Full Discovery Suite Execution Results

Executed with live PostgreSQL 16 active:
```powershell
.\.venv\Scripts\python.exe -c "import sys, unittest; sys.path.insert(0, 'src'); sys.path.insert(0, '.'); sys.path.insert(0, 'demo_app'); unittest.main(module=None, argv=['', 'discover', '-v', '-s', 'tests', '-t', '.'])"
```

### Discovery Metrics:
- **Total Tests Discovered:** 378
- **Passed:** 377
- **Skipped:** 1 (`test_live_rabbitmq_broker_connection_and_transient_queue`, intentionally skipped because RabbitMQ daemon is not running on localhost:5672)
- **Failed:** 0
- **Errors:** 0
- **Exit Code:** `0`
- **Execution Duration:** 51.528 seconds

---

## 7. Empirical Test Evidence & Cryptographic Parity

Full execution outputs are stored and mirrored with verified SHA-256 hashes:

| Evidence File | Path | SHA-256 Checksum |
| :--- | :--- | :--- |
| `flr_run02c_test_execution_record.json` | `G:\NCKH_SEAP\tests\evidence\` | `3361FE5755F74F95BDD13F1C110D5D740DD1E53D6CA8D11B3A066CEC43AF0049` |
| `flr_run02c_test_execution_record.json` | `G:\SEAP-review\` | `3361FE5755F74F95BDD13F1C110D5D740DD1E53D6CA8D11B3A066CEC43AF0049` |
| `flr_run02c_test_execution_record.txt` | `G:\NCKH_SEAP\tests\evidence\` | `0D28A32DC5AB9E9BF247B9F4B7CD6249E81583B04A710A601720BD1BF0E64ED9` |
| `flr_run02c_test_execution_record.txt` | `G:\SEAP-review\` | `0D28A32DC5AB9E9BF247B9F4B7CD6249E81583B04A710A601720BD1BF0E64ED9` |

---

## 8. Multi-Tenant, Immutability & Security Invariants Verification

1. **Fail-Closed RLS:** `feedback_events` and `feedback_annotations` maintain active `FORCE ROW LEVEL SECURITY`. Queries without `app.current_tenant_id` return 0 rows. Cross-tenant access is rejected.
2. **Engine Immutability:** `seap_app_role` has strictly `SELECT` and `INSERT` grants on feedback ledger tables. Any runtime `UPDATE` or `DELETE` attempt fails with PostgreSQL SQLSTATE `42501`.
3. **Database Provenance Bounds:** Check constraint `chk_feedback_events_input_revision CHECK (input_revision >= 1)` prevents any non-positive or zero revision from entering the database ledger.

---

## 9. Scope Guard Verification (Section 6 Compliance)

We explicitly certify that:
- [x] **NO RAG retrieval or vector search components** were introduced.
- [x] **NO `pgvector` or vector datatypes** were enabled.
- [x] **NO prompt auto-rewriting** was added.
- [x] **NO model fine-tuning or training loops** were implemented.
- [x] **NO dataset promotion pipelines** were created.
- [x] **FLR-RUN03 remains fully locked.**

---

## 10. Source File Change Inventory & SHA-256 Hashes

| File Path | Action | Description | SHA-256 Checksum |
| :--- | :--- | :--- | :--- |
| `migrations/006_flr_run02c_provenance_hardening.sql` | **NEW** | Preflight assertion and CHECK constraint for input_revision >= 1 | `752508C91F14AAD6788B1C85E48BE50C2473B4E73308F14F4B028A65F3349069` |
| `migrations/versions/006_flr_run02c_provenance_hardening.py` | **NEW** | Alembic forward migration script 005 -> 006 | `9A181E8B2585EBF3B38842F2E4921D97A2598761940BD912F776127B5B4281F6` |
| `src/seap/domain/feedback.py` | **MODIFY** | Strict integer and positive validation in FeedbackEvent | `65EF21F477741B4E1B8198BFDA53ED8D6F6DBB8B12DA7B16086183E359FA6E22` |
| `src/seap/application/use_cases/review_proposal.py` | **MODIFY** | Fail closed on corrupt/missing input_revision (no fallback 1) | `B73D00558AF3E1F0782A3996AC7153E7A583D44C7A20BD09BAD9847CD152309A` |
| `tests/unit/test_flr_feedback_ledger.py` | **MODIFY** | Renamed canonical tests, added 5 domain revision tests | `D090474E7DEAAA36075856A758A0717A8A32C6EE4DE5A03CC0E040BF4488301D` |
| `tests/unit/test_flr_review_use_case.py` | **MODIFY** | Added 3 authoritative lineage unit tests | `A53EA0CFBD96E12E0C285563E81A61F4FC088C3C9A6FD0A0E00BA8A0FBD4EED1` |
| `tests/integration/test_flr_run02_integration.py` | **MODIFY** | Added 2 DB check constraint integration tests, updated head | `003EDF821348F46F63E5E55C178449BD44CA378A50A3E305E417AB29244582F3` |
| `tests/integration/test_flr_run01_integration.py` | **MODIFY** | Updated Alembic head check to include 006 | `5F1AC09B7F741A2481F9E44EA498F827C49BF31419F46FD9543BCE79AFB37591` |
| `tests/integration/test_g1_auth_rls_integration.py` | **MODIFY** | Updated Alembic head check to include 006 | `20D94A2DB98E4EDB9D4AFF35592B7EE668F0B3CB8FF02EFE7ABECBA0D8B51C74` |
| `tools/record_flr_run02c_evidence.py` | **NEW** | Evidence recorder script for RUN02C | `8C48AEFB0C14DD7934C1F4A9D83D4D8DC63B3BA96AD62834C2D17CB140AA27FB` |
| `tests/evidence/flr_run02c_test_execution_record.json` | **NEW** | Empirical test execution record JSON | `3361FE5755F74F95BDD13F1C110D5D740DD1E53D6CA8D11B3A066CEC43AF0049` |
| `tests/evidence/flr_run02c_test_execution_record.txt` | **NEW** | Empirical test execution record TXT | `0D28A32DC5AB9E9BF247B9F4B7CD6249E81583B04A710A601720BD1BF0E64ED9` |

---

## 10.1 Reproducible Git Checkpoint & Commit Record (P2-02)

In accordance with finding **P2-02**, the entire FLR codebase, forward migrations, test suites, and empirical test evidence have been committed into the project repository:

- **Git Branch:** `master`
- **Upstream:** `origin/master`
- **Closure Commit SHA:** `f14a7f334619d818c01ccd4aedc4b59c9a472d72`
- **Commit Subject:** `feat(flr): complete FLR-RUN02C provenance hardening and closure`
- **Pre-Commit Verification:** Full discovery test suite was executed against the exact pre-commit working tree:
  - Total Tests: 378 (377 passed, 1 skipped, 0 failed, 0 errors)
  - Exit code: `0`
  - Execution time: 51.528s
- **Hash Integrity Guarantee:** All 12 modified/created source, migration, test, and evidence files recorded in Table 10 match the committed tree with 100% cryptographic SHA-256 bitwise parity.
- **Working Tree State:** Clean (`git status` reports nothing to commit, working tree clean).

---

## 11. Handoff & Instructions for Reviewer Verification

Reviewer verification sequence:

1. **Verify Current Alembic Head:**
   ```powershell
   .\.venv\Scripts\python.exe -m alembic current
   # Output must display: 006_flr_run02c_provenance_hardening (head)
   ```

2. **Run RUN02C Unit Tests:**
   ```powershell
   .\.venv\Scripts\python.exe -m unittest -v tests/unit/test_flr_feedback_ledger.py
   # 23 tests -> OK
   .\.venv\Scripts\python.exe -m unittest -v tests/unit/test_flr_review_use_case.py
   # 19 tests -> OK
   ```

3. **Run RUN02C Integration Tests:**
   ```powershell
   .\.venv\Scripts\python.exe -m unittest -v tests/integration/test_flr_run02_integration.py
   # 28 tests -> OK
   ```

4. **Run Full Discovery Suite:**
   ```powershell
   .\.venv\Scripts\python.exe -c "import sys, unittest; sys.path.insert(0, 'src'); sys.path.insert(0, '.'); sys.path.insert(0, 'demo_app'); unittest.main(module=None, argv=['', 'discover', '-v', '-s', 'tests', '-t', '.'])"
   # 378 tests -> OK (skipped=1, failed=0, errors=0)
   ```

5. **Verify Cryptographic Parity:**
   - Inspect `G:\SEAP-review\flr_run02c_test_execution_record.json`
   - Inspect `G:\SEAP-review\flr_run02c_test_execution_record.txt`
   - Inspect `G:\SEAP-review\ANTI_FLR_RUN02C_20260920.md`

FLR-RUN02C is READY FOR ASTRA AUDIT / FORMAL PASS VERDICT.
