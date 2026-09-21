# ANTI HANDOFF REPORT
## SEAP-AUDIO-VERIFY00-UI-C — Evidence Provenance Closure, Authentic Canonical Serving & Provenance Hardening

- **Gate:** `SEAP-AUDIO-VERIFY00-UI-C`
- **Date:** 2026-09-21
- **Author:** Anti (Voice AI Integration Engineer & Backend Architect)
- **Reviewer:** Astra
- **Human Lead:** Lê Ngọc Tú
- **Assignment:** [`ASTRA_ANTI_SEAP_AUDIO_VERIFY00_UI_C_ASSIGNMENT_20260921.md`](file:///G:/SEAP-review/ASTRA_ANTI_SEAP_AUDIO_VERIFY00_UI_C_ASSIGNMENT_20260921.md)
- **Baseline HEAD:** `d1be2d34a21a611a59b0aa2a267fbcb9249e6983` (`master @ d1be2d3` - docs closure of UI-B)
- **Tested Code HEAD (H_CODE):** `c2397e55d830dbd278329957969a852eb1c9e862` (tested clean, `tested_git_dirty = false`, `git_status_at_test = ""`)
- **Branch:** `master`
- **Status:** Complete & Ready for Audit

---

### 1. Baseline HEAD & Defect Context

```text
Baseline HEAD Observed by Astra: d1be2d34a21a611a59b0aa2a267fbcb9249e6983 (master @ d1be2d3)
Repository: G:\NCKH_SEAP
Branch: master
Assignment: G:\SEAP-review\ASTRA_ANTI_SEAP_AUDIO_VERIFY00_UI_C_ASSIGNMENT_20260921.md
Prior Gate Status: SEAP-AUDIO-VERIFY00-UI-B NOT ACCEPTED / DEFECTIVE
Primary Defect: C-01 / Broken Evidence Provenance (P0)
```

During the architectural audit of `SEAP-AUDIO-VERIFY00-UI-B`, Astra discovered a critical provenance defect:
- `CASE-SIM-001/BEFORE/run.json` and `CASE-SIM-001/AFTER/run.json` recorded:
  ```json
  "canonical_audio_store_ref": "demo_app/evidence_store/c3e7ed9519666d808d3aef8d71040257dc641f4a69a0a5c5ba857808a543c6a9.raw"
  ```
- However, the directory `demo_app/evidence_store/` contained no such file on disk.
- Furthermore, `c3e7ed9519666d808d3aef8d71040257dc641f4a69a0a5c5ba857808a543c6a9` was actually the hash of the **source audio**, not canonical audio.
- A dangerous fallback existed in `store_phase_run()` where raw arbitrary bytes (e.g. WebM) could be relabeled and written as `canonical_audio.wav`.

Gate `SEAP-AUDIO-VERIFY00-UI-C` was issued with explicit P0 invariants:
1. Fix evidence reference resolution and guarantee physical artifact existence on disk.
2. Eliminate arbitrary source relabeling fallbacks.
3. Enforce fail-closed validation before writing `run.json`.
4. Test with genuine WebM/Opus audio (`tests/fixtures/sample_webm_opus.webm`).
5. Fully regenerate `CASE-SIM-001` via genuine production paths.
6. Provide machine-readable test records and full 14-section handoff.

---

### 2. Tested Code HEAD (H_CODE)

```text
Tested Code HEAD (H_CODE): c2397e55d830dbd278329957969a852eb1c9e862
Git Dirty Status at Test: false (working tree was 100% clean)
Git Status Short at Test: ""
Commit Message: feat(verify00-ui-c): close evidence provenance with Strategy A persistence, verified refs, and authentic canonical audio
```

The code changes in `H_CODE` encompass:
1. `src/seap/voice/audio_verify_store.py`:
   - Added `evidence_store_dir` parameter defaulting to `REPO_ROOT / "demo_app" / "evidence_store"`.
   - Implemented `resolve_evidence_ref(ref: str) -> Path` resolving relative to repo root, evidence store dir, or absolute.
   - Refactored `store_phase_run()` to enforce strict validation of canonical bytes (`b"RIFF"` / `b"WAVE"`). Removed arbitrary fallback.
   - Automatically auto-canonicalizes non-WAV source via `canonicalize_audio()` or fails closed if missing.
   - Automatically persists source and canonical bytes to `demo_app/evidence_store/<sha>.raw`.
   - Validates existence and SHA-256 matches for all refs *before* writing `run.json`.
   - Enforced contract: `evidence_store_ref == canonical_audio_store_ref`.
2. `demo_app/app.py`:
   - Updated `ASROrchestrationResult` and `orchestrate_asr_pipeline()` to persist canonical bytes to `demo_app/evidence_store/<canon_hash>.raw`.
   - Exposed `source_audio_store_ref` and `canonical_audio_store_ref`.
   - Wired `handle_verify00_phase()` to supply verified refs to `store_phase_run()`.
3. `tools/setup_simulated_ui_case.py`:
   - Provided authentic canonical WAV bytes (`RIFF/WAVE`) for simulation fixtures.
   - Integrated with Strategy A persistence.
4. `tests/evidence/audio_verify00/CASE-SIM-001/`:
   - Regenerated BEFORE and AFTER runs cleanly.
   - Force-added required raw artifacts in `demo_app/evidence_store/` (`27111b...raw` and `c3e7ed...raw`).
5. `tests/unit/test_audio_verify00_ui.py` & `test_audio_verify00_evidence.py`:
   - Added `test_20` (genuine WebM/Opus pipeline test), `test_21` (fail-closed ref validation), `test_22` (forbidding arbitrary relabeling), `test_23` (CASE-SIM production path verification).
   - Updated `test_source_and_canonical_provenance_separation` with authentic RIFF canonical bytes.

---

### 3. Final Repository State

```text
Repository Root: G:\NCKH_SEAP
Branch: master
H_CODE Commit: c2397e55d830dbd278329957969a852eb1c9e862
Evidence Record Files:
  - tests/evidence/verify00_ui_c_test_execution_record.json
  - tests/evidence/verify00_ui_c_test_execution_record.txt
Mirrored Files in Review Dir (G:\SEAP-review\):
  - verify00_ui_c_test_execution_record.json
  - verify00_ui_c_test_execution_record.txt
  - ANTI_SEAP_AUDIO_VERIFY00_UI_C_20260921.md
Final Documentation Commit: docs(verify00-ui-c): complete SEAP-AUDIO-VERIFY00-UI-C closure handoff and test evidence record
```

---

### 4. Chosen Evidence-Ref Strategy

**Selected Strategy: Strategy A (`demo_app/evidence_store/<sha256>.raw`)**

Rationale and Architecture:
- Standardized storage path: Both source and canonical audio artifacts are stored content-addressably as:
  ```text
  demo_app/evidence_store/<sha256>.raw
  ```
- Portable relative references: All references in `run.json` use relative paths from repository root (e.g. `demo_app/evidence_store/<sha256>.raw`).
- Zero ambiguous resolution: `resolve_evidence_ref()` resolves refs against `REPO_ROOT`, `evidence_store_dir`, or absolute paths.
- Content-addressed deduplication: Identical audio payloads share the same `.raw` file on disk while phase directories retain phase-scoped copies (`source_audio.<ext>`, `canonical_audio.wav`, `audio.wav`).

---

### 5. Source Artifact Mapping

For any audio ingested through the verification pipeline:
1. **Raw Ingestion:** Microphone or upload payload (WebM/Opus, WAV, MP3, etc.).
2. **Hash Computation:** `source_audio_sha256 = hashlib.sha256(raw_audio_bytes).hexdigest()`.
3. **Storage Locations:**
   - Global Evidence Store: `demo_app/evidence_store/<source_audio_sha256>.raw`.
   - Phase-Specific Directory: `tests/evidence/audio_verify00/<case_id>/<phase>/source_audio.<ext>`.
4. **Metadata Field:**
   ```json
   "source_audio_store_ref": "demo_app/evidence_store/<source_audio_sha256>.raw"
   ```
5. **Invariant Check:** Existence on disk verified and `sha256(disk_bytes) == source_audio_sha256`.

---

### 6. Canonical Artifact Mapping

For canonical playback and evaluation artifacts:
1. **Canonical Transformation:** Input audio is converted via `canonicalize_audio()` into 16kHz mono 16-bit PCM WAV.
2. **Integrity Validation:** Must begin with `b"RIFF"` and contains format header `b"WAVE"`.
3. **Hash Computation:** `canonical_audio_sha256 = hashlib.sha256(canonical_audio_bytes).hexdigest()`.
4. **Storage Locations:**
   - Global Evidence Store: `demo_app/evidence_store/<canonical_audio_sha256>.raw`.
   - Phase-Specific Directory:
     - `canonical_audio.wav`: Primary authentic canonical artifact.
     - `audio.wav`: Backward-compatible playback alias (identical bytes and hash).
5. **Metadata Field:**
   ```json
   "canonical_audio_store_ref": "demo_app/evidence_store/<canonical_audio_sha256>.raw"
   ```
6. **HTTP Serving:** Endpoint `/api/verify00/cases/<id>/phases/<phase>/audio` serves `canonical_audio.wav` with `Content-Type: audio/wav`.

---

### 7. `evidence_store_ref` Contract

To maintain full backward compatibility with SEAP Phase 1 and external consumers while ensuring strict scientific rigor:
- **Contract Rule:**
  ```python
  evidence_store_ref == canonical_audio_store_ref
  ```
- `evidence_store_ref` points directly to the canonical artifact:
  ```json
  "evidence_store_ref": "demo_app/evidence_store/<canonical_audio_sha256>.raw"
  ```
- **Provenance Separation:**
  - If `source_sha != canonical_sha` (such as WebM source converted to WAV), `source_audio_store_ref` and `canonical_audio_store_ref` point to separate, distinct files.
  - If `evidence_store_ref` is supplied by caller, it is asserted to strictly match `canonical_audio_store_ref`. Any divergence raises `ValueError` and fails closed.

---

### 8. `store_phase_run` Fail-Closed Behavior

The persistence pipeline in `AudioVerifyStore.store_phase_run()` enforces an atomic validation sequence:

```mermaid
flowchart TD
    Start["Call store_phase_run()"] --> V1["Validate canonical_audio_bytes (RIFF/WAVE header)"]
    V1 -- "Invalid Header" --> E1["Raise ValueError (Fail Closed)"]
    V1 -- "Valid Header" --> V2["Persist/Resolve Source & Canonical Refs"]
    V2 --> V3["Verify Physical Existence on Disk"]
    V3 -- "File Not Found" --> E2["Raise FileNotFoundError (Fail Closed)"]
    V3 -- "Exists" --> V4["Compute SHA-256 of Disk Artifacts"]
    V4 --> V5["Verify Exact Match with Declared SHAs"]
    V5 -- "Hash Mismatch" --> E3["Raise ValueError (Fail Closed)"]
    V5 -- "Exact Match" --> V6["Verify evidence_store_ref == canonical_audio_store_ref"]
    V6 -- "Mismatch" --> E4["Raise ValueError (Fail Closed)"]
    V6 -- "Valid Contract" --> Commit["Atomically Write run.json to Disk"]
```

**Fail-Closed Guarantees:**
- No `run.json` is written if any ref is missing, cannot be resolved, or has an invalid SHA-256.
- Arbitrary source bytes are never silently relabeled as canonical.
- Verified in `tests/unit/test_audio_verify00_ui.py` (`test_21` and `test_22`).

---

### 9. Genuine WebM Test

In accordance with requirement C-05:
- **Test Case:** `test_20_genuine_webm_opus_pipeline_and_evidence_refs` in `tests/unit/test_audio_verify00_ui.py`.
- **Fixture:** Authentic binary WebM/Opus file: `tests/fixtures/sample_webm_opus.webm`.
- **Pipeline Flow:**
  1. POST multipart payload containing `sample_webm_opus.webm` to `/api/verify00/cases/<case_id>/phases/BEFORE`.
  2. Live pipeline extracts audio, validates QA metrics, converts WebM to 16kHz mono WAV via `canonicalize_audio()`, and routes through `orchestrate_asr_pipeline()`.
  3. `store_phase_run()` executes Strategy A persistence.
- **Assertions Verified:**
  ```python
  assert run_data["source_audio_sha256"] != run_data["canonical_audio_sha256"]
  assert resolve_evidence_ref(run_data["source_audio_store_ref"]).exists()
  assert sha256(source_ref_bytes) == run_data["source_audio_sha256"]
  assert resolve_evidence_ref(run_data["canonical_audio_store_ref"]).exists()
  assert sha256(canonical_ref_bytes) == run_data["canonical_audio_sha256"]
  assert canonical_audio_wav.read_bytes().startswith(b"RIFF")
  assert sha256(canonical_audio_wav.read_bytes()) == run_data["canonical_audio_sha256"]
  assert served_audio_response.headers["Content-Type"] == "audio/wav"
  assert sha256(served_audio_response.data) == run_data["canonical_audio_sha256"]
  ```

---

### 10. `CASE-SIM` Regeneration

`tests/evidence/audio_verify00/CASE-SIM-001/` was fully regenerated using `tools/setup_simulated_ui_case.py`:
- **BEFORE Phase Artifacts:**
  - `source_audio_store_ref`: `demo_app/evidence_store/c3e7ed9519666d808d3aef8d71040257dc641f4a69a0a5c5ba857808a543c6a9.raw`
  - `canonical_audio_store_ref`: `demo_app/evidence_store/27111b568dffa789b0edd3a2a5c945dcf810f1d55b0997c19403788230c231ff.raw`
  - `evidence_store_ref`: `demo_app/evidence_store/27111b568dffa789b0edd3a2a5c945dcf810f1d55b0997c19403788230c231ff.raw`
- **AFTER Phase Artifacts:**
  - `source_audio_store_ref`: `demo_app/evidence_store/c3e7ed9519666d808d3aef8d71040257dc641f4a69a0a5c5ba857808a543c6a9.raw`
  - `canonical_audio_store_ref`: `demo_app/evidence_store/27111b568dffa789b0edd3a2a5c945dcf810f1d55b0997c19403788230c231ff.raw`
  - `evidence_store_ref`: `demo_app/evidence_store/27111b568dffa789b0edd3a2a5c945dcf810f1d55b0997c19403788230c231ff.raw`
- **Git Tracking:**
  - Force-added `.raw` files to git so clones possess the required physical artifacts.
- **Regression Invariant:**
  - Verified by `test_23_simulated_case_production_path_creates_all_referenced_artifacts`: Generating cases through the production path automatically creates all disk files and matches hashes with zero manual intervention.

---

### 11. Automated Test Results

All 4 test suites were executed on the clean repository state at `H_CODE` (`c2397e55d830dbd278329957969a852eb1c9e862`) using Python 3.11.15 (`G:\NCKH_SEAP\.venv\Scripts\python.exe`):

| Test Suite | Total | Passed | Skipped | Failed | Errors | Duration | Result |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`targeted_verify00_ui_c`** | 23 | 23 | 0 | 0 | 0 | 8.21s | **PASS** |
| **`targeted_verify00_evidence`** | 31 | 31 | 0 | 0 | 0 | 3.86s | **PASS** |
| **`cvd_regression`** | 63 | 63 | 0 | 0 | 0 | 2.17s | **PASS** |
| **`full_suite`** (discover) | 435 | 367 | 68 | 0 | 0 | 39.60s | **PASS** |

**Summary Metrics:**
- Total tests executed across suites: **552** (435 in full discovery run + 117 in targeted test runs).
- Total failures: **0**.
- Total errors: **0**.
- Skipped tests in full suite: **68** (All 68 skips are verified runtime-blocked tests requiring local PostgreSQL port 5432 or RabbitMQ port 5672 services).
- Overall Exit Code: **0**.

---

### 12. Changed Files

| File | Change Type | Description |
| :--- | :---: | :--- |
| `src/seap/voice/audio_verify_store.py` | MODIFIED | Strategy A persistence, `resolve_evidence_ref`, fail-closed ref validation, RIFF/WAVE verification, arbitrary fallback removal |
| `demo_app/app.py` | MODIFIED | Canonical audio persistence in `orchestrate_asr_pipeline`, verified ref passing in `handle_verify00_phase` |
| `tests/unit/test_audio_verify00_ui.py` | MODIFIED | Added tests 20, 21, 22, 23 and multipart upload test helper |
| `tests/unit/test_audio_verify00_evidence.py` | MODIFIED | Updated provenance separation test with authentic RIFF canonical bytes |
| `tools/setup_simulated_ui_case.py` | MODIFIED | Generates simulation fixtures with authentic canonical WAV bytes |
| `demo_app/evidence_store/27111b...raw` | NEW (git -f) | Content-addressed canonical evidence artifact for CASE-SIM-001 |
| `demo_app/evidence_store/c3e7ed...raw` | NEW (git -f) | Content-addressed source evidence artifact for CASE-SIM-001 |
| `tests/evidence/audio_verify00/CASE-SIM-001/...` | MODIFIED | Regenerated BEFORE and AFTER `run.json` with valid resolving references |
| `tools/record_verify00_ui_c_evidence.py` | NEW | Dedicated test execution and JSON/TXT evidence recording runner |
| `tests/evidence/verify00_ui_c_test_execution_record.json` | NEW | Machine-readable JSON execution log with git status and environment details |
| `tests/evidence/verify00_ui_c_test_execution_record.txt` | NEW | Formatted human-readable execution log |
| `docs/handoffs/ANTI_SEAP_AUDIO_VERIFY00_UI_C_20260921.md` | NEW | This official handoff report |

---

### 13. Known Limitations & Operational Notes

1. **Database & Message Broker Runtime Dependencies (68 Tests Skipped):**
   - 68 tests in the full discovery suite (`unittest discover`) were skipped because local PostgreSQL (`localhost:5432`) and RabbitMQ (`localhost:5672`) instances were not running in this test environment.
   - These tests are explicitly marked `NOT RUN (BLOCKED BY RUNTIME)` and skip gracefully. Zero unit tests failed.
2. **CVD Advisory Mode:**
   - CVD continues to run in `ADVISORY / SHADOW ONLY` mode.
3. **Audio 2 Status:**
   - Audio 2 is **NOT** open. Anti does not declare Audio 2 open; that verdict is reserved strictly for Astra following audit of this report.

---

### 14. Final Git Status

```text
Repository Root: G:\NCKH_SEAP
Branch: master
Tested Code HEAD (H_CODE): c2397e55d830dbd278329957969a852eb1c9e862
Working Tree Status at Test: CLEAN (tested_git_dirty = false)
All test records, regenerated fixtures, and handoff documentation committed and synchronized.
```

---

SEAP-AUDIO-VERIFY00-UI-C is READY FOR ASTRA AUDIT / AUDIO-2 READINESS VERDICT.
