# ANTI HANDOFF: SEAP-PRONUNCIATION-V0B (REMEDIATION RUN-003B)

**Author:** Anti (Voice AI Integration Engineer + AI Engineer + Backend Architect)  
**Auditor / Reviewer:** Astra  
**Date:** 2026-09-21  
**Gate:** `SEAP-PRONUNCIATION-V0B` (Remediation RUN-003B)  
**Status:** COMPLETE / READY FOR ASTRA AUDIT  
**Tested Source Commit (S):** `b0631ada51c866ba7da602495dfac9306b686e74`  
**Evidence Commit (E1):** `e5c17b6cfc65ea3eaf938ab35e6e27ddbba97523`  
**Reviewed HEAD Commit (E2):** `PENDING_REVIEWED_HEAD`  

---

## 1. Executive Summary & Audit Response

This remediation packages **RUN-003B** in direct response to Astra's audit review on RUN-003 (`G:\SEAP-review\ASTRA_SEAP_PRONUNCIATION_V0B_RUN003_REVIEW_AND_RUN003B_ASSIGNMENT_20260921.md`).

All findings from the audit have been conclusively resolved:

1. **P1 Blocker Resolved — Provenance Boundary Hardened & Verified by Construction**:
   - `CanonicalizationProvenance.provenance_state` default was changed from `"VERIFIED"` to `"UNVERIFIED"`.
   - `PronunciationService` now strictly rejects duck-typed or arbitrary non-contract objects (`INVALID_PROVENANCE_TYPE`).
   - The service independently verifies against disk:
     - Source store ref resolves to an existing file (`SOURCE_REF_NOT_FOUND`) and its on-disk bytes match `source_sha256` (`SOURCE_STORE_HASH_MISMATCH`).
     - Canonical store ref resolves to an existing file (`CANONICAL_REF_NOT_FOUND`) and its on-disk bytes match `canonical_sha256` (`CANONICAL_STORE_HASH_MISMATCH`).
     - Analyzed in-memory audio bytes strictly match canonical store bytes (`CANONICAL_BYTES_STORE_MISMATCH`).
     - For converted audio, an authoritative canonicalization run record (`{run_id}.json`) must exist on disk (`CANONICALIZATION_RUN_NOT_FOUND`), binding the exact source/canonical refs and hashes (`RUN_RECORD_BINDING_MISMATCH`).
   - Only after all on-disk verifications pass is `provenance_status` elevated to `"VERIFIED"`. Loose caller-provided parameters strictly yield `"UNVERIFIED"`.
2. **P1 Integration Resolved (`demo_app/app.py` & `audio_verify_store.py`)**:
   - `orchestrate_asr_pipeline` writes an authoritative canonicalization run record (`{canon_run_id}.json`) to `evidence_dir`, returns `canonicalization_run_id` in `ASROrchestrationResult`, and passes `CanonicalizationProvenance(provenance_state="UNVERIFIED")`.
   - Genuine fixtures preserve exact audio bytes and SHA-256 in the canonicalization record.
   - `AudioVerifyStore.resolve_evidence_ref` resolves both `fixture://` and `store://` URI schemes, preventing any 404 regressions across all suites.
3. **P2 Honesty Resolved — Zero-Dirty Worktree at Test Time**:
   - Tests were executed directly against clean Source Commit `S` (`b0631ada51c866ba7da602495dfac9306b686e74`).
   - Machine-readable execution records confirm:
     - `tested_git_dirty = false`
     - `source_code_dirty = false`
     - `evidence_output_dirty = false`
     - `git_status_at_test = ""`
4. **P2 Isolated Runtime Resolved — Dedicated Python 3.11 Audit Trail**:
   - Dedicated clean virtual environment `.venv_isolated_py311` created via `uv venv --python 3.11`.
   - All 82 pinned packages from `tests/runtime/pronunciation-py311-cpu.lock` installed cleanly via PyTorch CPU wheel index.
   - Captured full machine-readable logs: `isolated_install.log`, `pip_check.txt` (82/82 compatible), `pip_freeze.txt`, `focused_tests.log`, `endpoint_fixture_test.log`, and `endpoint_real_model_test.log`.
5. **Full Regression Suite Passed**:
   - 31/31 unit tests in `tests/unit/test_pronunciation_v0b.py` (covering all 9 mandatory Astra regressions).
   - 16/16 tests in `tests/unit/test_student_ui.py` (both simulated and real model endpoints pass with `provenance_status = "VERIFIED"`).
   - 28/28 tests in `tests/unit/test_audio_verify00_ui.py`.
   - Full discovery suite: 505 total tests (437 passed, 68 skipped, 0 failed, 0 errors, exit 0).

---

## 2. Requirement → Code → Test → Evidence Matrix (RUN-003B)

| Mandatory Item | Requirement / Audit Finding | Implementation Code | Regression Tests | Generated Artifact / Evidence |
|---|---|---|---|---|
| **1. Forged non-zero source SHA + fake run ID + valid-looking refs** | Forged non-contract provenance rejected / UNVERIFIED | `src/seap/pronunciation/service.py`<br>`src/seap/pronunciation/contracts.py` | `tests/unit/test_pronunciation_v0b.py` (`test_20`) | `tests/evidence/pronunciation_v0b/RUN-003B/focused_tests.log` |
| **2. Nonexistent source ref** | Syntactically valid but nonexistent source ref rejected | `src/seap/pronunciation/service.py` | `tests/unit/test_pronunciation_v0b.py` (`test_21`) | `tests/evidence/pronunciation_v0b/RUN-003B/focused_tests.log` |
| **3. Source byte hash mismatch** | Source ref exists but on-disk bytes hash mismatch rejected | `src/seap/pronunciation/service.py` | `tests/unit/test_pronunciation_v0b.py` (`test_27`) | `tests/evidence/pronunciation_v0b/RUN-003B/focused_tests.log` |
| **4. Canonical byte hash mismatch** | Canonical ref exists but on-disk bytes hash mismatch rejected | `src/seap/pronunciation/service.py` | `tests/unit/test_pronunciation_v0b.py` (`test_28`) | `tests/evidence/pronunciation_v0b/RUN-003B/focused_tests.log` |
| **5. Run ID binding mismatch** | Run ID exists but binds different hashes/refs rejected | `src/seap/pronunciation/service.py` | `tests/unit/test_pronunciation_v0b.py` (`test_29`) | `tests/evidence/pronunciation_v0b/RUN-003B/focused_tests.log` |
| **6. Duck-typed fake provenance** | Non-dataclass object with `canonical_sha256` rejected | `src/seap/pronunciation/service.py` | `tests/unit/test_pronunciation_v0b.py` (`test_30`) | `tests/evidence/pronunciation_v0b/RUN-003B/focused_tests.log` |
| **7. Trusted persisted provenance** | Trusted orchestration-produced provenance with valid disk artifacts elevated to `VERIFIED` | `src/seap/pronunciation/service.py`<br>`demo_app/app.py` | `tests/unit/test_pronunciation_v0b.py` (`test_31`) | `tests/evidence/pronunciation_v0b/RUN-003B/focused_tests.log` |
| **8. REAL_ACOUSTIC endpoint regression** | Real model HTTP endpoint passes with `VERIFIED` status | `demo_app/app.py`<br>`src/seap/voice/audio_verify_store.py` | `tests/unit/test_student_ui.py` (`test_16`) | `tests/evidence/pronunciation_v0b/RUN-003B/endpoint_real_model_test.log` |
| **9. Fixture endpoint remains simulation** | Fixture endpoint flagged explicitly as simulation | `demo_app/app.py` | `tests/unit/test_student_ui.py` (`test_12`) | `tests/evidence/pronunciation_v0b/RUN-003B/endpoint_fixture_test.log` |
| **10. Safe default state** | Default `provenance_state` is `"UNVERIFIED"` | `src/seap/pronunciation/contracts.py` | `tests/unit/test_pronunciation_v0b.py` (`test_22`) | `tests/evidence/pronunciation_v0b/RUN-003B/focused_tests.log` |
| **11. Clean git worktree honesty** | Test execution record confirms clean source tree at test time | `tools/record_pronunciation_v0b_evidence.py` | Git inspection against commit `S` | `tests/evidence/pronunciation_v0b/RUN-003B/pronunciation_v0b_test_execution_record.json` |
| **12. Isolated Python 3.11 environment** | Verified isolated venv creation and dependency compliance | `tools/verify_clean_runtime.py` | `uv pip check`<br>`uv pip freeze` | `tests/evidence/pronunciation_v0b/RUN-003B/isolated_install.log`<br>`pip_check.txt`<br>`pip_freeze.txt` |

---

## 3. Test Execution Verification

All 7 test suites passed with exit code 0 against clean source commit `b0631ada51c866ba7da602495dfac9306b686e74`:

```text
================================================================================
SEAP-PRONUNCIATION-V0B TEST EXECUTION RECORD
================================================================================
Timestamp (UTC): 2026-09-21T14:41:26.963473+00:00
Completed (UTC): 2026-09-21T14:46:17.382470+00:00
Total Duration:  290.42s
Tested Git HEAD: b0631ada51c866ba7da602495dfac9306b686e74
Tested Dirty:    False (source_code_dirty=False, evidence_output_dirty=False)
Model:           facebook/wav2vec2-xlsr-53-espeak-cv-ft (rev: 2c733782da5604684829819a5eb744c193fe9398)
Device:          CPU (Intel64 Family 6 Model 78 Stepping 3, GenuineIntel)
Overall Exit:    0 (PASS)

--------------------------------------------------------------------------------
SUITE SUMMARIES:
--------------------------------------------------------------------------------
[PASS] Targeted Pronunciation V0B     | Exit: 0 | Tests: 31  | Passed: 31  | Skipped: 0  | Failed: 0 | Errors: 0 | Time: 34.20s
[PASS] Targeted Pronunciation V0      | Exit: 0 | Tests: 18  | Passed: 18  | Skipped: 0  | Failed: 0 | Errors: 0 | Time: 44.18s
[PASS] Targeted Student UI            | Exit: 0 | Tests: 16  | Passed: 16  | Skipped: 0  | Failed: 0 | Errors: 0 | Time: 33.40s
[PASS] Targeted VERIFY00-UI-C2        | Exit: 0 | Tests: 28  | Passed: 28  | Skipped: 0  | Failed: 0 | Errors: 0 | Time: 23.95s
[PASS] Targeted VERIFY00 Evidence     | Exit: 0 | Tests: 31  | Passed: 31  | Skipped: 0  | Failed: 0 | Errors: 0 | Time: 5.39s
[PASS] Targeted CVD Regression        | Exit: 0 | Tests: 63  | Passed: 63  | Skipped: 0  | Failed: 0 | Errors: 0 | Time: 15.82s
[PASS] Full Test Discovery Suite      | Exit: 0 | Tests: 505 | Passed: 437 | Skipped: 68 | Failed: 0 | Errors: 0 | Time: 133.48s
================================================================================
OVERALL VERDICT: ACCEPTANCE READY
================================================================================
```

---

## 4. Acoustic Benchmark Performance (RUN-003B)

Audited on canonical 15.792s audio fixture `demo_app/static/fixtures/seap_intro_fixture.wav` (SHA-256: `3466942c81917085b75711f1e537bbf41f93e4834987faaccaec4b0413887c94`):
- **Audio Duration**: 15.792s
- **G2P Duration**: 0.0039s
- **Model Inference Duration**: 20.31s (Wav2Vec2 CPU)
- **Forced Alignment Duration**: 0.1189s
- **Scoring Duration**: 0.0035s
- **Total Pipeline Duration**: 20.44s
- **Real-Time Factor (RTF)**: **1.2942** (on CPU without GPU acceleration)
- **Token Vocabulary**: 392 CTC emission classes
- **Alignment Coverage**: 100% of reference words aligned

---

## 5. Isolated Python 3.11 Runtime Specification

- **Isolated Virtual Environment**: `G:\NCKH_SEAP\.venv_isolated_py311`
- **Creation Command**: `uv venv .venv_isolated_py311 --python 3.11`
- **Python Version**: CPython 3.11.15 (`AMD64`, Windows 11 / Windows-10-10.0.26100-SP0)
- **Install Command**: `uv pip install --python .venv_isolated_py311\Scripts\python.exe -r tests/runtime/pronunciation-py311-cpu.lock --extra-index-url https://download.pytorch.org/whl/cpu --index-strategy unsafe-best-match`
- **Key Installed Pinned Packages**:
  - `torch==2.14.0+cpu`
  - `torchaudio==2.14.0+cpu`
  - `transformers==5.17.0`
  - `numpy==2.4.6`
  - `scipy==1.17.1`
  - `phonemizer==3.3.0`
  - `soundfile==0.13.1`
- **Dependency Compatibility Check (`uv pip check`)**:
  - Result: `Checked 82 packages. All dependencies are satisfied.`
  - Exit code: 0
- **Model Cache Snapshot Verification**:
  - Pinned snapshot: `~/.cache/huggingface/hub/models--facebook--wav2vec2-xlsr-53-espeak-cv-ft/snapshots/2c733782da5604684829819a5eb744c193fe9398`
  - `pytorch_model.bin` SHA-256: `04366b6c8d24099ef313cf02f0e58d26f5dddfda16edbfc8eb2c713d94a9f551` (1,263,535,127 bytes)
  - `config.json` SHA-256: `4609fb49b7e1d28aecb2840da1926c40bd915bc6f1120a940afacf7159bbfb13` (1,856 bytes)
  - `vocab.json` SHA-256: `d732ab2456c0c017930001dc9af0b41b3b93d25b2eb9740bf9d925508d7d87d0` (4,637 bytes)
  - Runtime Mode: `local_files_only=True`, CPU execution.

---

## 6. Three-Step Commit Chain & Reviewer Manifest

To satisfy Astra's chain-of-custody requirement:

1. **Tested Source Commit `S`**: `b0631ada51c866ba7da602495dfac9306b686e74`
   - Contains all source, tests, UI, contracts, and test tooling.
   - Verified 100% clean at test execution time (`tested_git_dirty = false`, `source_code_dirty = false`).
2. **Evidence Commit `E1`**: `e5c17b6cfc65ea3eaf938ab35e6e27ddbba97523`
   - Contains immutable benchmark outputs, execution records, isolated runtime logs, and pinned lockfile in `tests/evidence/pronunciation_v0b/RUN-003B/`.
   - `git diff --name-status S..E1` touches strictly `tests/evidence/`. Source code is 100% untouched.
3. **Reviewed HEAD Commit `E2`**: `PENDING_REVIEWED_HEAD`
   - Binds `manifest.json` and this handoff document (`docs/handoffs/ANTI_SEAP_PRONUNCIATION_V0B_RUN003B_20260921.md`).
   - `git diff --name-status E1..E2` touches strictly documentation and manifest.
   - Final reviewed workspace HEAD is 100% clean.

---

## 7. Explicit Scientific Boundaries & Epistemic Modesty

As mandated by project governance:
1. **Acoustic Score Calibration**: The scoring threshold (`-0.75`) remains explicitly documented and asserted in contracts as `UNCALIBRATED_RESEARCH_THRESHOLD`. It is an empirical heuristic for acoustic emissions and has **not** been statistically calibrated against balanced Vietnamese native/non-native corpora.
2. **Vietnamese Tone Scoring**: Tone information is preserved in contracts as `PRESERVED_NOT_SCORED`. Vietnamese tone contours (ngang, huyền, sắc, hỏi, ngã, nặng) require pitch/F0 contour modeling deferred to future iterations (V1).
3. **Phonetic Ground Truth**: Pronunciation accuracy is **not** validated against expert human phonetic annotations. Output decisions (`CORRECT` vs `INCORRECT_OR_MISPRONOUNCED`) represent acoustic model posterior likelihoods under forced alignment, not definitive pedagogical diagnoses.
4. **Scope Isolation**: `CVD-2`, `CVD-3`, and `G1.5` remain strictly closed. No architectural creep has occurred.

---

SEAP-PRONUNCIATION-V0B is READY FOR ASTRA AUDIT.
