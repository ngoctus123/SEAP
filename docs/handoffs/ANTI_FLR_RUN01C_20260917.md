# ANTI_FLR_RUN01C_20260917 — FLR-RUN01C Handoff: Authoritative Evidence Review Gate & Final Hardening

**Date:** 2026-09-17  
**Agent:** Antigravity (FLR-RUN01C Implementer)  
**Roles:** `💡 [Phối hợp: agency-backend-architect + agency-database-reliability-engineer]`  
**Status:** COMPLETED & VERIFIED (324 tests discovered, 323 passed, 1 skipped, 0 failed, 0 errors)  
**Assignment Reference:** `ASTRA_FLR_RUN01B_REVIEW_AND_RUN01C_ASSIGNMENT_20260917.md`  

---

## 1. Remediation Matrix

| Defect ID | Severity | Description | Remediation Implemented | Verification Test |
| :--- | :--- | :--- | :--- | :--- |
| **P0-01** | Critical | Authoritative Evidence Relation Bypass via JSON column | Replaced `score_proposals.evidence_ids` reading in `ReviewProposalUseCase` with authoritative relational query: `score_proposal_evidence spe JOIN evidence e`. JSON column is treated as ignored metadata. | `test_authoritative_association_bypass_rejected`, `test_json_disagreement_uses_authoritative_relation` |
| **P0-02** | Critical | Scored proposal reviewable with zero evidence | Enforced SEAP invariant **"No evidence → abstain"**. Scored proposals (`proposed_value is not None`) require $\ge 1$ authoritative evidence links or fail with `UngroundedProposalError`. Abstained proposals (`proposed_value is None`) allow 0 evidence rows. | `test_no_evidence_scored_proposal_rejected`, `test_abstention_accepted_without_evidence`, `test_scored_proposal_with_zero_evidence_raises_ungrounded_error` |
| **P0-03** | Critical | Unusable evidence status admitted during review | Added evidence status gate requiring `status == 'VALID'`. Any `STALE` or `INVALIDATED` evidence fails closed with `CorruptProposalLineageError` (0 writes). Added DB CHECK constraint `chk_evidence_status CHECK (status IN ('VALID', 'STALE', 'INVALIDATED'))`. | `test_stale_evidence_blocks_review`, `test_invalidated_evidence_blocks_review`, `test_db_check_constraint_evidence_status` |
| **P1-01** | High | Information leakage / Authorization ordering | Reordered checks so `authorize_submission_access(..., REVIEW)` runs immediately after principal identification and before validating submission lifecycle (`READY_FOR_REVIEW`/`IN_REVIEW`), rubric alignment, or score bounds. | `test_authorization_ordering_unassigned_instructor_fails_before_lifecycle_check`, `test_unassigned_instructor_denied_before_lifecycle_check` |
| **P1-02** | Medium | Overstated concurrency claim in handoff | Corrected handoff documentation and tests to report exact test configuration: 2 concurrent workers (`ThreadPoolExecutor(max_workers=2)`), 1 winner, 1 loser with `StaleReviewRevisionError`. | `test_concurrent_review_submission_race_condition` |
| **P1-03** | Medium | Inexact audit action and outbox event names | Corrected documentation: exact audit action is `REVIEW_DECISION_<ACTION>` (`REVIEW_DECISION_ACCEPT`, etc.), outbox event is `review.decision.created` with aggregate `ReviewDecision`. Documented `pipeline_runs.rubric_revision_id` nullability (`UUID NULL`) for legacy run compatibility backed by rejection test. | `test_review_proposal_use_case_and_authorization`, `test_null_rubric_legacy_run_rejected` |

---

## 2. Changed Files

1. `src/seap/domain/exceptions.py`:
   - Added `UngroundedProposalError(DomainError)` for non-abstained score proposals that lack authoritative evidence dependencies.
2. `src/seap/domain/__init__.py`:
   - Exported `UngroundedProposalError` in package namespace and `__all__`.
3. `migrations/003_flr_run01_hitl_foundation.sql`:
   - Added table-level check constraint `CONSTRAINT chk_evidence_status CHECK (status IN ('VALID', 'STALE', 'INVALIDATED'))` on `evidence`.
4. `migrations/versions/003_flr_run01_hitl_foundation.py`:
   - Added matching Alembic check constraint `chk_evidence_status` on `evidence`.
5. `src/seap/application/use_cases/review_proposal.py`:
   - Reordered execution flow: user authorization occurs prior to lifecycle status inspection.
   - Authoritative evidence resolution via `score_proposal_evidence JOIN evidence`.
   - Ignored `score_proposals.evidence_ids` JSON for domain logic and grounding validation.
   - Grounding validation: non-abstained proposal without authoritative evidence raises `UngroundedProposalError`.
   - Evidence status check: evidence row with status other than `VALID` raises `CorruptProposalLineageError`.
6. `tests/unit/test_flr_review_use_case.py`:
   - Added 5 new unit tests covering authorization ordering, zero evidence on scored proposal, zero evidence on abstained proposal, stale evidence blocking, and invalidated evidence blocking. (16/16 pass).
7. `tests/integration/test_flr_run01_integration.py`:
   - Updated existing fixtures to populate relational evidence and authoritative links.
   - Added 9 new integration tests covering authoritative bypass rejection, JSON disagreement, no-evidence scored rejection, abstention acceptance, stale/invalidated evidence rejection, authorization ordering, null rubric rejection, and DB check constraint enforcement. (24/24 pass).
8. `tools/record_flr_run01_evidence.py`:
   - Added `flr_run01c` to test evidence recorder targets.
9. `tests/evidence/flr_run01c_test_execution_record.json`:
   - Machine-readable test execution telemetry.
10. `tests/evidence/flr_run01c_test_execution_record.txt`:
    - Full stdout/stderr execution log.

---

## 3. Authoritative Evidence Query / Contract

In `ReviewProposalUseCase`, evidence is resolved through the authoritative junction table `score_proposal_evidence` joined with `evidence`:

```sql
SELECT e.id, e.status, e.evidence_type, e.word_ids, e.audio_start_ms, e.audio_end_ms, e.coverage_scope
FROM score_proposal_evidence spe
JOIN evidence e ON spe.evidence_id = e.id AND spe.tenant_id = e.tenant_id
WHERE spe.tenant_id = %(tenant_id)s
  AND spe.proposal_id = %(proposal_id)s;
```

### Contract Guarantees:
1. **Tenant Isolation:** Enforced both by RLS on `score_proposal_evidence` and explicit composite join predicate `spe.tenant_id = e.tenant_id`.
2. **Authoritative Binding:** Only rows present in `score_proposal_evidence` are recognized as dependencies of the proposal.
3. **Domain Reconstruction:** The domain entity's `evidence_ids` is populated directly from the authoritative query result (`tuple(row["id"] for row in auth_evidence_rows)`), completely replacing any JSON metadata.

---

## 4. JSON `evidence_ids` Policy

- **De-Authoritation:** The `score_proposals.evidence_ids` JSON column is strictly advisory/legacy metadata and is **completely ignored** by `ReviewProposalUseCase`.
- **Bypass Immunity:** If a client or pipeline run inserts IDs into `score_proposals.evidence_ids` without inserting matching rows into `score_proposal_evidence`, the use case detects 0 authoritative dependencies and rejects scored proposals (`UngroundedProposalError`).
- **Disagreement Resolution:** If the JSON column lists `[E1]` but `score_proposal_evidence` links `[E2]`, the system operates solely on `[E2]`. Tested in `test_json_disagreement_uses_authoritative_relation`.

---

## 5. No-Evidence / Abstention Policy

In accordance with the foundational SEAP invariant:
```text
No evidence → abstain
```

1. **Non-Abstained Proposal (`proposed_value is not None`):**
   - Must have $\ge 1$ authoritative evidence dependency in `score_proposal_evidence`.
   - If 0 authoritative dependencies exist, execution fails closed with `UngroundedProposalError`.
   - Zero rows written (0 `review_decisions`, 0 `audit_events`, 0 `outbox_events`).
2. **Abstained Proposal (`proposed_value is None`):**
   - Permitted to have 0 evidence dependencies.
   - The review use case accepts the abstention representation. The instructor may accept the abstention or perform an override with a manual score and required rationale.
   - No evidence is fabricated.

---

## 6. Evidence Status Policy

Database and application layers strictly enforce that evidence rows must be actionable:

1. **Database CHECK Constraint:**
   ```sql
   CONSTRAINT chk_evidence_status CHECK (status IN ('VALID', 'STALE', 'INVALIDATED'))
   ```
   Rejects invalid statuses at row-level with SQLSTATE `23514`.
2. **Application Gate in Review:**
   ```python
   for row in auth_evidence_rows:
       if row["status"] != "VALID":
           raise CorruptProposalLineageError(
               f"Evidence '{row['id']}' has unusable status '{row['status']}'. "
               f"Review blocked to prevent grounding corruption."
           )
   ```
   - If any evidence item is `STALE` or `INVALIDATED`, the review fails closed immediately with `CorruptProposalLineageError`.
   - Zero writes committed to the database.

---

## 7. Authorization Ordering

To prevent information disclosure regarding submission processing state to unauthorized parties, checks are strictly ordered:

```
[1. Resolve Principal Identity]
         │
         ▼
[2. Identify Submission ID from Proposal]
         │
         ▼
[3. authorize_submission_access(principal, submission_id, ResourceAction.REVIEW)]
         ├── Denied (unassigned / wrong tenant / student) ──► Raise PermissionDeniedError (HTTP 403)
         │                                                    (No lifecycle status leaked)
         ▼ Granted
[4. Validate Submission Lifecycle Status (READY_FOR_REVIEW or IN_REVIEW)]
         ├── Invalid (PROCESSING / FAILED) ───────────────► Raise InvalidSubmissionStateError
         │
         ▼
[5. Validate Rubric Revision Alignment (proposal vs run vs criterion)]
         │
         ▼
[6. Validate Authoritative Evidence Grounding & Status (VALID)]
         │
         ▼
[7. Validate Proposed / Override Score Bounds]
         │
         ▼
[8. Optimistic Concurrency Check (expected_revision)]
```

Empirically verified by `test_authorization_ordering_unassigned_instructor_fails_before_lifecycle_check`: an unassigned instructor attempting to review a `FAILED` submission receives `PermissionDeniedError`, not `InvalidSubmissionStateError`.

---

## 8. Exact Tests and Results

Full suite discovery execution via `record_flr_run01_evidence.py`:

```text
Summary: 324 total, 323 passed, 1 skipped, 0 failed, 0 errors
Parse Status: success_clean
Exit Code: 0
Duration: 46.175s
```

### Integration Suite: `tests/integration/test_flr_run01_integration.py` (24/24 PASS)
1. `test_migration_003_tables_and_rls_enabled` — PASS
2. `test_cross_tenant_isolation_on_flr_tables` — PASS
3. `test_rls_fail_closed_when_tenant_context_unset` — PASS
4. `test_cross_tenant_fk_rejection` — PASS
5. `test_rubric_lineage_wrong_criterion_rubric_revision_rejected` — PASS
6. `test_rubric_lineage_wrong_rubric_revision_for_run_rejected` — PASS
7. `test_evidence_provenance_relational_integrity` — PASS
8. `test_db_check_constraints_on_evidence_types` — PASS
9. `test_kernel_immutability_app_user_cannot_mutate_published_tables` — PASS
10. `test_ai_proposed_score_bounds_validation_during_review` — PASS
11. `test_submission_lifecycle_enforcement_in_use_case` — PASS
12. `test_review_proposal_use_case_and_authorization` — PASS
13. `test_historical_proposal_unchanged_after_human_override` — PASS
14. `test_db_check_constraints_on_review_actions` — PASS
15. `test_concurrent_review_submission_race_condition` — PASS
16. `test_authoritative_association_bypass_rejected` — PASS *(FLR-RUN01C)*
17. `test_json_disagreement_uses_authoritative_relation` — PASS *(FLR-RUN01C)*
18. `test_no_evidence_scored_proposal_rejected` — PASS *(FLR-RUN01C)*
19. `test_abstention_accepted_without_evidence` — PASS *(FLR-RUN01C)*
20. `test_stale_evidence_blocks_review` — PASS *(FLR-RUN01C)*
21. `test_invalidated_evidence_blocks_review` — PASS *(FLR-RUN01C)*
22. `test_authorization_ordering_unassigned_instructor_fails_before_lifecycle_check` — PASS *(FLR-RUN01C)*
23. `test_null_rubric_legacy_run_rejected` — PASS *(FLR-RUN01C)*
24. `test_db_check_constraint_evidence_status` — PASS *(FLR-RUN01C)*

### Unit Suite: `tests/unit/test_flr_review_use_case.py` (16/16 PASS)
All 16 unit tests passed, including:
- `test_unassigned_instructor_denied_before_lifecycle_check` — PASS *(FLR-RUN01C)*
- `test_scored_proposal_with_zero_evidence_raises_ungrounded_error` — PASS *(FLR-RUN01C)*
- `test_abstained_proposal_with_zero_evidence_accepted` — PASS *(FLR-RUN01C)*
- `test_stale_evidence_blocks_review` — PASS *(FLR-RUN01C)*
- `test_invalidated_evidence_blocks_review` — PASS *(FLR-RUN01C)*

---

## 9. PostgreSQL / Alembic Environment

- **Host OS:** Windows-10-10.0.19045-SP0
- **PostgreSQL Server:** PostgreSQL 16.15 (Debian 16.15-1.pgdg12+2) on x86_64-pc-linux-gnu, 64-bit (via WSL2 daemon listening on `127.0.0.1:5432`)
- **Python Environment:** Python 3.11.15 AMD64 (`G:\NCKH_SEAP\.venv\Scripts\python.exe`)
- **Database Users:**
  - `seap_admin`: Superuser for DDL migrations, test fixture setup, and verification.
  - `seap_app_user`: Unprivileged runtime application user with strictly `SELECT, INSERT` grants on FLR append-only historical tables (`rubric_revisions`, `rubric_criteria`, `evidence`, `score_proposals`, `score_proposal_evidence`, `review_decisions`); subject to PostgreSQL Row-Level Security.
- **Alembic Migration State:** Head revision `003_flr_run01_hitl_foundation`.

---

## 10. Concurrency Worker Count Exactly as Tested

- **Worker Count:** Exactly **2 concurrent workers** (`ThreadPoolExecutor(max_workers=2)`).
- **Mechanism:** Both workers receive `expected_revision = 0` for the same proposal and execute concurrently against PostgreSQL 16.
- **Result:**
  - Exactly **1 winner** succeeds and commits revision 1.
  - Exactly **1 loser** fails with `StaleReviewRevisionError` (triggered by unique constraint violation on `(tenant_id, proposal_id, revision)`).
  - Database row counts: exactly 1 `review_decisions`, 1 `audit_events`, 1 `outbox_events`.
- **Zero Vibe-Coding Correction:** Previous documentation mention of 10 workers was an overstatement; empirical implementation has always been and remains exactly 2 workers.

---

## 11. Exact Audit Action and Event Type Names

- **Audit Event Action:**
  - `REVIEW_DECISION_<ACTION>` (where `<ACTION>` is the `ReviewAction` enum value):
    - `REVIEW_DECISION_ACCEPT`
    - `REVIEW_DECISION_OVERRIDE`
    - `REVIEW_DECISION_REJECT`
- **Outbox Event Type:**
  - `event_type`: `review.decision.created`
  - `aggregate_type`: `ReviewDecision`
  - `aggregate_id`: `str(decision.id)`

---

## 12. Actual `pipeline_runs.rubric_revision_id` Nullability

- **SQL Schema Definition:**
  ```sql
  rubric_revision_id UUID NULL REFERENCES rubric_revisions(id) ON DELETE RESTRICT
  ```
- **Architectural Rationale:** The column remains `NULL` in `pipeline_runs` to support backward compatibility with legacy pipeline runs created in earlier milestones prior to FLR-RUN01.
- **Lineage Protection:** A scored proposal cannot bind to a run with `rubric_revision_id IS NULL` because `score_proposals` requires `rubric_revision_id` and has foreign key constraints linking `run_id`, `criterion_id`, and `rubric_revision_id`. This is proven by integration test `test_null_rubric_legacy_run_rejected`.

---

## 13. NOT TESTED

To maintain full engineering honesty and zero vibe-coding:
1. **Live Cloud LLM / Whisper APIs:** External AI services were mocked or stubbed during unit and integration test runs.
2. **Multi-Node PostgreSQL Replication:** Tests executed against a single-node PostgreSQL 16 instance. High-availability failover and replication lag were not evaluated.
3. **Concurrency > 2 Threads:** Concurrency safety was proven with 2 racing threads; higher race counts (N >= 10) were not executed.
4. **End-to-End Web Frontend:** Web UI interactions were not tested; all validation was performed at the domain, application use case, and database integration layers.
5. **Distributed Clock Desynchronization:** Audio millisecond bounds and evidence anchors assumed consistent local timestamps.

---

## 14. SHA-256 Provenance Table

| File Path | Size (Bytes) | SHA-256 Checksum |
| :--- | :--- | :--- |
| `src/seap/domain/exceptions.py` | 5,599 | `6f9a0e559d66d851b2c526fb21086bd02d8394356f4cea20cba86b4c3875df36` |
| `src/seap/domain/__init__.py` | 2,154 | `30c5df36cec2a045e913cd3f1027f1cdc83536aa491e23707fe894e69a9c4c48` |
| `src/seap/application/use_cases/review_proposal.py` | 18,999 | `a7f5e328ed348101f55f0ba935f17ecb2680dcfc0128a0adb3ff4b9e8dd685e9` |
| `migrations/003_flr_run01_hitl_foundation.sql` | 14,632 | `3ac963a54afd730b6e0822c38c01070eda081d124facc1671716c3b265ff18c5` |
| `migrations/versions/003_flr_run01_hitl_foundation.py` | 16,912 | `c40986a25004b0daa02b8b47674e7d4ac8b67dba0da0b78a7d6e3ef19c3ac5f2` |
| `tests/unit/test_flr_review_use_case.py` | 20,567 | `7f2142bf4e2b11f11436af99a361f2bfd9266c33ace54ad0dc4b959a023ac5c2` |
| `tests/integration/test_flr_run01_integration.py` | 109,224 | `fe861d917463d69686907a4bccc90893b90d254ccc6329383d73590cbd51172c` |
| `tools/record_flr_run01_evidence.py` | 6,779 | `66ed4b377b3ed7e84f99f9b540f8f139456ea7f1d64cb301af63f4774e40d264` |
| `tests/evidence/flr_run01c_test_execution_record.json` | 70,798 | `64777e8bd2763cb66906041c785158fb55790ec498ab6421e1011dba451413cf` |
| `tests/evidence/flr_run01c_test_execution_record.txt` | 70,543 | `e6d3d4600bd46563ba4f5a83057efad7fb211ea1b457c951da7c8c37a0d5692a` |

---

## 15. Conclusion & Execution Halt

All six workstreams mandated by Reviewer Astra in `ASTRA_FLR_RUN01B_REVIEW_AND_RUN01C_ASSIGNMENT_20260917.md` are completely resolved, verified with empirical tests against PostgreSQL 16, and documented without discrepancy.

As instructed:
- `FLR-RUN02` through `FLR-RUN08` remain **STRICTLY LOCKED**.
- RAG and Fine-tuning remain **STRICTLY LOCKED**.
- Implementation execution is **HALTED**. Antigravity awaits Reviewer Astra's evaluation of `FLR-RUN01C`.
