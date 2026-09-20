# SEAP Handoff Report: FLR-RUN02D Security-Order Closure

**Date:** 2026-09-20  
**Author:** Anti (SEAP Development Agent)  
**Assigned Reviewer:** Astra (Auditor Agent) & Human Lead  
**Execution Context:** `G:\NCKH_SEAP`  
**Review Delivery Mirror:** `G:\SEAP-review\ANTI_FLR_RUN02D_20260920.md`  
**Code Closure Commit SHA:** `2015e8c6777d4acb3e587ac57d4fbf5b4a5a21e5` (branch: `master`)  
**Baseline Run:** `FLR-RUN02C` (`006_flr_run02c_provenance_hardening`)  
**Target Migration Head:** `006_flr_run02c_provenance_hardening (head)`  
**Test Suite Discovery Status:** `exit_code = 0` | `381 total` | `380 passed` | `1 skipped` | `0 failed` | `0 errors`  

---

## 1. Executive Summary & Root Cause Analysis

In direct response to Astra's formal review and assignment ([`ASTRA_FLR_RUN02C_REVIEW_AND_RUN02D_ASSIGNMENT_20260920.md`](file:///G:/SEAP-review/ASTRA_FLR_RUN02C_REVIEW_AND_RUN02D_ASSIGNMENT_20260920.md)), this handoff delivers **FLR-RUN02D**, resolving the authorization-order regression (P1-01), documenting the historical migration risk audit (P1-02), and establishing reproducible Git/evidence binding (P2-01).

### 1.1 Exact Root Cause of Finding P1-01
In `FLR-RUN02C`, authoritative validation of `pipeline_runs.input_revision` was introduced in `ReviewProposalUseCase.execute()`. However, the validation block was placed immediately after extracting tuple columns from `proposal_row`, which placed it **before** `self._auth_service.authorize_submission_access(...)`.

When an unauthorized caller (e.g. unassigned instructor or student) called `ReviewProposalUseCase.execute()` against a proposal with missing, boolean, or non-positive `input_revision`, the system raised `CorruptProposalLineageError` instead of `PermissionDeniedError`. This created an information disclosure vulnerability: an unauthorized caller could probe and distinguish whether a resource existed and had corrupt lineage versus a normal permission denial, violating SEAP's established authorization-first security contract.

### 1.2 Resolution
In `FLR-RUN02D`, the authoritative `input_revision` validation has been repositioned to execute **strictly after** `self._auth_service.authorize_submission_access(...)` succeeds, but before downstream lifecycle, rubric lineage, and evidence checks. Unauthorized callers now strictly receive `PermissionDeniedError`, while authorized callers continue to fail closed with `CorruptProposalLineageError` on corrupt lineage.

---

## 2. Exact Code Ordering Comparison (Before vs After)

### Before (FLR-RUN02C - Regression):
```python
            submission_id = uuid.UUID(str(proposal_row[13]))
            run_rubric_revision_id = str(proposal_row[14]) if proposal_row[14] is not None else None
            submission_status_str = str(proposal_row[15])
            proposal_rubric_id = str(proposal_row[4])
            run_config_hash = str(proposal_row[16])
            
            # [DEFECT] input_revision validated BEFORE authorization gate
            raw_input_revision = proposal_row[17] if len(proposal_row) > 17 else None
            if (
                raw_input_revision is None
                or isinstance(raw_input_revision, bool)
                or not isinstance(raw_input_revision, int)
                or raw_input_revision < 1
            ):
                raise CorruptProposalLineageError(
                    proposal_id=str(proposal_row[0]),
                    details=f"Authoritative pipeline_runs.input_revision is missing...: {raw_input_revision!r}"
                )
            run_input_revision = raw_input_revision

            # 3. AUTHORIZATION GATE (executed after input_revision check!)
            self._auth_service.authorize_submission_access(
                connection=connection,
                principal=resolved_principal,
                submission_id=submission_id,
                action=ResourceAction.REVIEW
            )
```

### After (FLR-RUN02D - Fixed & Hardened):
```python
            submission_id = uuid.UUID(str(proposal_row[13]))
            run_rubric_revision_id = str(proposal_row[14]) if proposal_row[14] is not None else None
            submission_status_str = str(proposal_row[15])
            proposal_rubric_id = str(proposal_row[4])
            run_config_hash = str(proposal_row[16])

            # 3. AUTHORIZATION GATE FIRST (Workstream D, P1-01 / RUN02D Ordering Hardening)
            # Authorize caller for REVIEW on submission BEFORE revealing lifecycle or lineage details
            self._auth_service.authorize_submission_access(
                connection=connection,
                principal=resolved_principal,
                submission_id=submission_id,
                action=ResourceAction.REVIEW
            )

            # 4. Authoritative pipeline input revision validation (RUN02C / RUN02D - executed AFTER authorization)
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

            # 5. Submission lifecycle validation (P1-04 - executed AFTER authorization)
            ...
```

---

## 3. Mandatory Security Regression Tests (Workstream B)

Three new authorization-first security regression tests were implemented in `tests/unit/test_flr_review_use_case.py`:

| Test Name | File | Description | Status |
| :--- | :--- | :--- | :--- |
| `test_unassigned_instructor_denied_before_input_revision_lineage_check` | `tests/unit/test_flr_review_use_case.py` | Unassigned instructor receives `PermissionDeniedError` before lineage validation occurs, even when `input_revision = 0`. | **PASSED** (0.006s) |
| `test_unauthorized_caller_cannot_observe_missing_input_revision` | `tests/unit/test_flr_review_use_case.py` | Unauthorized student role receives `PermissionDeniedError`, not `CorruptProposalLineageError`, when `input_revision = None`. | **PASSED** (0.005s) |
| `test_unauthorized_caller_cannot_observe_non_positive_input_revision` | `tests/unit/test_flr_review_use_case.py` | Unauthorized caller receives `PermissionDeniedError` when `input_revision` is negative (`-1`) or boolean (`False`). | **PASSED** (0.008s) |

### Preserved Existing Lineage Invariants:
- `test_review_rejects_missing_pipeline_input_revision` -> **PASSED** (Authorized caller raises `CorruptProposalLineageError`)
- `test_review_rejects_non_positive_pipeline_input_revision` -> **PASSED** (Authorized caller raises `CorruptProposalLineageError`)
- `test_review_preserves_authoritative_positive_input_revision` -> **PASSED** (Authorized caller preserves `input_revision=42`)
- `test_unassigned_instructor_denied_before_lifecycle_check` -> **PASSED** (`PermissionDeniedError` before lifecycle)

---

## 4. Targeted Test Suite Results

1. **Review Use Case Suite:**
   ```powershell
   .\.venv\Scripts\python.exe -m unittest -v tests/unit/test_flr_review_use_case.py
   # 22 tests total: 22 passed, 0 failed, 0 errors (0.290s)
   ```
2. **Feedback Ledger Unit Suite:**
   ```powershell
   .\.venv\Scripts\python.exe -m unittest -v tests/unit/test_flr_feedback_ledger.py
   # 23 tests total: 23 passed, 0 failed, 0 errors (0.030s)
   ```
3. **FLR RUN02 Integration Suite (PostgreSQL 16):**
   ```powershell
   .\.venv\Scripts\python.exe -m unittest -v tests/integration/test_flr_run02_integration.py
   # 28 tests total: 28 passed, 0 failed, 0 errors (8.087s)
   ```

---

## 5. Full Discovery Test Suite Execution Results

Executed against active PostgreSQL 16 on Debian WSL:
```powershell
.\.venv\Scripts\python.exe -c "import sys, unittest; sys.path.insert(0, 'src'); sys.path.insert(0, '.'); sys.path.insert(0, 'demo_app'); unittest.main(module=None, argv=['', 'discover', '-v', '-s', 'tests', '-t', '.'])"
```

### Discovery Metrics:
- **Total Tests Discovered:** 381 (+3 new security regression tests over RUN02C)
- **Passed:** 380
- **Skipped:** 1 (justified below)
- **Failed:** 0
- **Errors:** 0
- **Exit Code:** `0`
- **Execution Duration:** 48.729 seconds

---

## 6. Migration 005 Historical Data Risk Audit (Finding P1-02)

Per Section 6 of Astra's assignment, an empirical database audit was conducted across all local PostgreSQL 16 instances:

```sql
SELECT count(*) FROM feedback_events;
SELECT count(*) FROM feedback_annotations;
```

### Audit Findings:
- Database `seap`: `COUNT(feedback_events) = 0`, `COUNT(feedback_annotations) = 0`
- Database `seap_test`: `COUNT(feedback_events) = 0`, `COUNT(feedback_annotations) = 0`
- In development and CI environments, `feedback_events` was first introduced in migration `004_flr_run02_feedback_ledger.sql`. Migration `005_flr_run02b_integrity_fixes.sql` was applied on a fresh schema prior to any production usage or persistent historical data ingestion. Integration tests operate with isolated synthetic fixtures that roll back or clean up post-test.

### Formal Resolution Statement:
**Case A is formally established and confirmed:**
> "No historical provenance values could have been silently rewritten by migration 005."

---

## 7. Justification for Skipped Test

Exactly **1** test in the full discovery suite is skipped:
- **Test:** `tests.integration.test_rabbitmq_broker.TestRabbitMQBrokerIntegration.test_live_rabbitmq_broker_connection_and_transient_queue`
- **Skipped Reason:** The local RabbitMQ AMQP broker daemon is not running on `localhost:5672` in this development workstation environment. The test harness cleanly catches `AMQPConnectionError` and calls `self.skipTest("RabbitMQ broker is not reachable on localhost:5672")`. This skip is intentional, documented, and completely unrelated to the feedback ledger or review use case.

---

## 8. Reproducible Git Checkpoint & Review HEAD (P2-01)

In accordance with finding **P2-01**, the exact Git lineage and commit state are explicitly documented:

- **Git Branch:** `master`
- **Upstream:** `origin/master`
- **Code Closure Commit SHA:** `2015e8c6777d4acb3e587ac57d4fbf5b4a5a21e5`
  - Commit Subject: `feat(flr): complete FLR-RUN02D security-order closure`
  - Includes: `review_proposal.py`, `test_flr_review_use_case.py`, `tools/record_flr_run02d_evidence.py`, and `flr_run02d_test_execution_record.[json|txt]`.
- **Relationship to Previous Commits:**
  - `87b30c3`: Baseline commit before FLR
  - `f14a7f3`: FLR-RUN02C code closure commit
  - `4a9505a`: FLR-RUN02C documentation update
  - `2015e8c`: FLR-RUN02D security-order closure commit
- **Verification Guarantee:** The test execution evidence (`381 tests, 0 failed`) was produced directly from the tree represented by commit `2015e8c`.
- **Working Tree State:** Clean (`git status` reports nothing to commit, working tree clean).

---

## 9. Changed-File Inventory & Cryptographic SHA-256 Checksums

All modified, new, and evidence files have been verified with SHA-256 bitwise parity:

| File Path | Action | Description | SHA-256 Checksum |
| :--- | :--- | :--- | :--- |
| `src/seap/application/use_cases/review_proposal.py` | **MODIFY** | Repositioned input_revision check after authorization gate | `BB3ED955957076F8A1B32B0D7206A6D64BB80E0C81A43D969F1290911D884326` |
| `tests/unit/test_flr_review_use_case.py` | **MODIFY** | Added 3 authorization-first security regression unit tests | `5BB01D664B6396FC3A993C9376754CDD0593E13099091BE5FA2DE821A5C8B5AB` |
| `tools/record_flr_run02d_evidence.py` | **NEW** | Automated test runner and evidence capture script for RUN02D | `52F5EF5CB1BEF2ADB360EA28A7A707113F6D22B36FEB2B2FD5FAA50C1E02C35F` |
| `tests/evidence/flr_run02d_test_execution_record.json` | **NEW** | Full discovery test execution record (JSON) | `B8D067D855B21F5306216EE78F154BFC3E33DD4FA57650ED7DCEDB288F3755B5` |
| `tests/evidence/flr_run02d_test_execution_record.txt` | **NEW** | Full discovery test execution record (TXT) | `0D01841E9EF3B80A202E99625B8E5B0486B0B91E7176BEE83BB38A6A7B891872` |
| `G:\SEAP-review\flr_run02d_test_execution_record.json` | **MIRROR** | Review directory mirror of JSON evidence | `B8D067D855B21F5306216EE78F154BFC3E33DD4FA57650ED7DCEDB288F3755B5` |
| `G:\SEAP-review\flr_run02d_test_execution_record.txt` | **MIRROR** | Review directory mirror of TXT evidence | `0D01841E9EF3B80A202E99625B8E5B0486B0B91E7176BEE83BB38A6A7B891872` |

---

## 10. Scope Guard Certification (Section 8 Compliance)

We explicitly certify that:
- [x] **NO new Feedback Learning features** were added.
- [x] **NO dataset promotion pipelines** were created.
- [x] **NO RAG retrieval or vector search components** were introduced.
- [x] **NO `pgvector` or vector datatypes** were enabled.
- [x] **NO prompt optimization or auto-rewriting** was added.
- [x] **NO model fine-tuning or automatic training loops** were implemented.
- [x] **NO scoring redesigns** were performed.
- [x] **FLR-RUN03 remains strictly LOCKED.**

---

FLR-RUN02D is READY FOR ASTRA AUDIT / FORMAL PASS VERDICT.
