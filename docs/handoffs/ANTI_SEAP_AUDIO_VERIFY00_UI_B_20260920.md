# ANTI HANDOFF REPORT
## SEAP-AUDIO-VERIFY00-UI-B — Unified ASR Orchestration, Canonical Audio Serving & Revision Provenance

- **Gate:** `SEAP-AUDIO-VERIFY00-UI-B`
- **Date:** 2026-09-20
- **Author:** Anti (Frontend Developer & Voice AI Integration Specialist)
- **Reviewer:** Astra
- **Human Lead:** Lê Ngọc Tú
- **Assignment:** [`ASTRA_VERIFY00_UI_REVIEW_AND_UI_B_ASSIGNMENT_20260920.md`](file:///G:/SEAP-review/ASTRA_VERIFY00_UI_REVIEW_AND_UI_B_ASSIGNMENT_20260920.md)
- **Baseline HEAD:** `389418a` (Docs closure of SEAP-AUDIO-VERIFY00-UI)
- **Tested Code HEAD (H_CODE):** `a15f75a40260eef7b963272f08ef89d07764e9a7` (tested clean, `tested_git_dirty = false`, `git_status_at_test = ""`)
- **Branch:** `master`
- **Status:** Complete & Ready for Audit

---

### 1. Baseline HEAD & Context

```text
Baseline HEAD Observed by Astra: 389418a (SEAP-AUDIO-VERIFY00-UI closure)
Repository: G:\NCKH_SEAP
Branch: master
Target Assignment: ASTRA_VERIFY00_UI_REVIEW_AND_UI_B_ASSIGNMENT_20260920.md
Prior State: SEAP-AUDIO-VERIFY00-UI NOT ACCEPTED (Review identified 1 P0, 6 P1, 1 P2 findings)
```

Astra's architectural audit identified 8 key areas requiring remediation before proceeding to Audio 2 acceptance:
- `UI-P0-01`: Code duplication and disparate runtime contracts between `/api/transcribe` and `/api/verify00/cases/<id>/phases/<phase>`.
- `UI-P1-01`: Misleading canonical audio playback artifact naming where raw WebM bytes were served as `audio/wav`.
- `UI-P1-02`: Hardcoded `adapter_calls = 1` in `AudioVerifyStore.store_phase_run()`, making simulated runs appear as live cloud transport calls.
- `UI-P1-03`: Simulation flag was appended only in memory to the HTTP response, absent from persisted scientific evidence (`run.json`).
- `UI-P1-04`: Non-numeric revision ordering using lexicographical string sort where `R10` could be sorted before `R2`.
- `UI-P1-05`: Paired comparison (`build_comparison()`) defaulted to reading hardcoded revision 1 files, ignoring subsequent human verbatims and reviewer assessments.
- `UI-P1-06`: Repeated case initialization silently overwrote historical intended scripts and case manifests.
- `UI-P2-01`: Comparison generation performed destructive in-place overwrite of `before_after_comparison.json`.

---

### 2. Tested Code HEAD (H_CODE)

```text
Tested Code HEAD (H_CODE): a15f75a40260eef7b963272f08ef89d07764e9a7
Git Dirty Status at Test: false (tree was completely clean)
Git Status Short at Test: ""
Commit Message: feat(verify00-ui-b): implement unified ASR orchestration, truthful audio serving, and revision provenance
```

Summary of implementation changes in `H_CODE`:
1. `demo_app/app.py`:
   - Extracted module-level `orchestrate_asr_pipeline()` and `ASROrchestrationResult` before `SEAPHandler`.
   - Re-routed both `/api/transcribe` and `/api/verify00/cases/<id>/phases/<phase>` through `orchestrate_asr_pipeline()`.
   - Updated `/api/verify00/cases/<id>/phases/<phase>/audio` to serve authentic `canonical_audio.wav`.
   - Updated `/api/verify00/cases` POST handler to catch `FileExistsError` and return `409 CASE_ALREADY_EXISTS`.
2. `src/seap/voice/audio_verify_store.py`:
   - Implemented `extract_numeric_revision()`, `sort_artifacts_by_numeric_revision()`, and `select_latest_revision()`.
   - Implemented duplicate-case protection in `init_case()` (raising `FileExistsError`).
   - Added explicit `adapter_calls: int = 0`, `is_simulated: bool = False`, `execution_mode: str = "LIVE_PROVIDER"` parameters to `store_phase_run()`.
   - Persisted `canonical_audio.wav`, `audio.wav` (alias), and `source_audio.<ext>` (truthful raw microphone bytes).
   - Implemented Option B append-only revisioned comparison (`before_after_comparison-r{N}.json`) in `build_comparison()`.
   - Recorded complete revision provenance (`before_human_revision`, `before_human_evidence_file`, `after_human_revision`, `after_human_evidence_file`, `feedback_revision`, `feedback_evidence_file`) in comparison artifacts.
   - Refactored `get_case_data()` to resolve latest revisions via numeric ordering.
3. `tools/setup_simulated_ui_case.py`:
   - Updated fixture generator to pass `is_simulated=True`, `execution_mode="SIMULATION_FIXTURE"`, `adapter_calls=0`, and truthful `canonical_audio_bytes`.
   - Regenerated `tests/evidence/audio_verify00/CASE-SIM-001/` evidence case.
4. `demo_app/static/index.html` & `demo_app/static/app.js`:
   - Added comparison revision badge (`Bản đối chứng: R{N}`) and provenance badges for BEFORE human revision, AFTER human revision, and Reviewer Feedback revision in Section E.
5. `tests/unit/test_audio_verify00_ui.py`:
   - Added 10 new comprehensive unit tests (tests 10 through 19) verifying all UI-B requirements.

---

### 3. Shared ASR Orchestration Architecture (UI-P0-01)

To eliminate code duplication, divergence, and potential security holes between standalone transcription and verification workflow phases, a single authoritative orchestration function was established:

```python
@dataclass
class ASROrchestrationResult:
    success: bool
    qa_report: Dict[str, Any]
    canonical_res: Optional[CanonicalAudioResult]
    transcript_normalized: Optional[str]
    segments: List[Dict[str, Any]]
    words: List[Dict[str, Any]]
    provider_raw_sanitized: Optional[Dict[str, Any]]
    cvd_report: Optional[Dict[str, Any]]
    budget_remaining: Optional[int]
    error: Optional[str] = None
    status_code: int = 200
    is_simulated: bool = False
    adapter_calls: int = 0
    execution_mode: str = "LIVE_PROVIDER"

def orchestrate_asr_pipeline(
    raw_audio_bytes: bytes,
    audio_format: str,
    simulate: bool = False,
    cloud_asr_consent: bool = False,
    intended_script: str = "",
    speaker_group: str = "PILOT-A",
    phase_name: str = "STANDALONE",
) -> ASROrchestrationResult: ...
```

#### Shared Invariants Enforced:
1. **Audio QA Validation:** Both paths execute identical acoustic pre-screening (`validate_audio_for_asr`), asserting file size limits, minimum/maximum duration boundaries, and audio integrity.
2. **Canonical PCM WAV Conversion:** Both paths pass audio through `ensure_canonical_wav()`, standardizing to 16kHz, mono, 16-bit PCM WAV.
3. **Fail-Closed Consent & Authorization:** Live transport is blocked if `cloud_asr_consent` is not explicitly `True` (returning HTTP 403, with zero adapter calls).
4. **Inter-Process Server Budget:** Enforces persistent atomic budget reservations (`budget.reserve_and_consume()`), preventing quota exhaustion races.
5. **CVD Shadow Pipeline:** Executes the identical dialect heuristic detection pipeline (`run_shadow_cvd()`), maintaining advisory-only status without mutating transcripts.
6. **No Duplication:** Both `/api/transcribe` and `/api/verify00/cases/<id>/phases/<phase>` are thin HTTP wrappers that delegate directly to this function.

---

### 4. Canonical & Source Audio Playback Mapping (UI-P1-01)

Previously, microphone uploads from modern browsers (commonly WebM Opus or MP4/M4A) were saved directly as `audio.wav`, creating invalid WAV headers that could fail browser decoding or scientific audio tool inspection.

Under UI-B:
1. **Source Recording Truthfulness:**
   - Raw bytes received from the client are saved with their actual native extension: `phase_dir / f"source_audio.{ext}"` (e.g. `source_audio.webm`, `source_audio.m4a`, or `source_audio.wav`).
   - SHA-256 hash of the source recording is accurately recorded in `run.json` as `source_audio_sha256`.
2. **Canonical Playback Artifact:**
   - Converted PCM WAV bytes from `ensure_canonical_wav()` are written to `phase_dir / "canonical_audio.wav"`.
   - An alias `phase_dir / "audio.wav"` is preserved for backwards compatibility, also containing authentic canonical WAV bytes.
   - SHA-256 hash of canonical bytes is recorded as `canonical_audio_sha256`.
3. **Playback Serving:**
   - The endpoint `GET /api/verify00/cases/<id>/phases/<phase>/audio` serves `canonical_audio.wav` with Content-Type `audio/wav`.
   - Validated in unit test 11 (`test_11_non_wav_source_canonical_playback_truthful`): WebM input is converted and served with standard `RIFF...WAVEfmt ` 44-byte canonical WAV headers.

---

### 5. Authoritative Evidence Metadata: Simulation & Adapter Calls (UI-P1-02, UI-P1-03)

In compliance with scientific auditability requirements, evidence artifacts must faithfully report whether an acoustic run utilized simulated fixtures or live provider transport:

1. **Explicit Transport Counting:**
   - `AudioVerifyStore.store_phase_run()` now takes `adapter_calls: int` as an explicit, required parameter.
   - Simulation mode sets `adapter_calls = 0`.
   - Successful live cloud transport sets `adapter_calls = 1`.
   - `run.json` on disk directly persists `"adapter_calls": 0` (or `1`).
2. **Authoritative Execution Mode Persistence:**
   - `store_phase_run()` now accepts `is_simulated: bool` and `execution_mode: str`.
   - Simulation mode writes:
     ```json
     {
       "is_simulated": true,
       "execution_mode": "SIMULATION_FIXTURE",
       "adapter_calls": 0
     }
     ```
   - Live provider mode writes:
     ```json
     {
       "is_simulated": false,
       "execution_mode": "LIVE_PROVIDER",
       "adapter_calls": 1
     }
     ```
   - These fields are written directly to `run.json` on disk during phase persistence, guaranteeing exact parity between disk evidence and HTTP API responses.
3. **CASE-SIM-001 Updated:**
   - Fixture generator `tools/setup_simulated_ui_case.py` was executed to update `tests/evidence/audio_verify00/CASE-SIM-001/` with these exact fields.

---

### 6. Deterministic Numeric Revision Selection (UI-P1-04)

Lexicographical sorting (`sorted(glob("*.json"))`) causes severe ordering bugs when revision numbers exceed 9:
- Alphabetical sort: `R1`, `R10`, `R11`, `R2`, `R3`... $\to$ `R2` appears "newer" than `R10`.

UI-B establishes a shared helper suite in `AudioVerifyStore`:
```python
def extract_numeric_revision(path_or_name: Union[Path, str]) -> int:
    name = Path(path_or_name).name
    m = re.search(r"(?:-r|_r|revision-?|rev-?)(\d+)", name, re.IGNORECASE)
    if m:
        return int(m.group(1))
    return 1

def sort_artifacts_by_numeric_revision(paths: List[Path]) -> List[Path]:
    return sorted(paths, key=lambda p: (extract_numeric_revision(p), p.name))

def select_latest_revision(paths: List[Path]) -> Optional[Path]:
    if not paths:
        return None
    return max(paths, key=lambda p: extract_numeric_revision(p))
```

#### Invariants & Guarantees:
- `select_latest_revision([..., "human_verbatim-r2.json", "human_verbatim-r10.json"])` strictly returns `human_verbatim-r10.json`.
- Applied uniformly across Human Verbatim (`get_case_data()`), Reviewer Feedback (`get_case_data()`), and Paired Comparison (`build_comparison()`).
- Validated in unit tests 15 and 16.

---

### 7. Paired Comparison Revision Provenance & Option B Revisioning (UI-P1-05, UI-P2-01)

Previously, `build_comparison()` always looked for un-suffixed `human_verbatim.json`, silently discarding subsequent review revisions (R2, R3, etc.) and overwriting `before_after_comparison.json`.

UI-B upgrades comparison generation:
1. **Explicit Revision Discovery:**
   - `build_comparison()` inspects all available Human Verbatim files for BEFORE, Human Verbatim files for AFTER, and Reviewer Assessment files.
   - It selects the highest numeric revision (or accepts targeted revisions if specified).
2. **Exact Revision Provenance Recorded:**
   The comparison artifact records complete audit provenance:
   ```json
   {
     "before_human_revision": 10,
     "before_human_evidence_file": "human_verbatim-r10.json",
     "after_human_revision": 10,
     "after_human_evidence_file": "human_verbatim-r10.json",
     "feedback_revision": 10,
     "feedback_evidence_file": "reviewer_assessment-r10.json"
   }
   ```
3. **Option B Revisioned Comparison:**
   - When generating a comparison, if `before_after_comparison.json` already exists, a new revision file is written: `before_after_comparison-r2.json`, `before_after_comparison-r3.json`, etc.
   - Historical comparisons remain completely immutable on disk.
   - `get_case_data()` discovers and loads the highest comparison revision using numeric selection.
4. **UI Provenance Badges:**
   Section E in the web dashboard displays badges showing:
   - `Bản đối chứng: R{N}`
   - `Bản rà soát BEFORE: R{X}`
   - `Bản rà soát AFTER: R{Y}`
   - `Bản đánh giá: R{Z}`
5. Validated in unit tests 17 and 19.

---

### 8. Fail-Closed Duplicate Case Protection (UI-P1-06)

To prevent accidental or malicious overwriting of intended reference scripts, target spans, or speaker group metadata for an existing case:
1. `AudioVerifyStore.init_case()` checks:
   ```python
   if manifest_file.exists() or script_file.exists():
       raise FileExistsError(f"Case '{case_id}' already exists at {case_dir}")
   ```
2. The REST endpoint `POST /api/verify00/cases` catches `FileExistsError` and returns:
   - HTTP Status: `409 Conflict`
   - Body: `{"error": "CASE_ALREADY_EXISTS", "case_id": case_id, "detail": "Case already exists and cannot be overwritten."}`
3. The existing `case_manifest.json` and `script.txt` files on disk are completely preserved without mutation.
4. Validated in unit test 18 (`test_18_duplicate_case_id_fails_closed_409_metadata_unchanged`).

---

### 9. Automated Test Results

Automated evidence was captured via `tools/record_verify00_ui_b_evidence.py` against tested clean `H_CODE` (`a15f75a40260eef7b963272f08ef89d07764e9a7`):

```text
================================================================================
SEAP TEST EXECUTION RECORD - SEAP-AUDIO-VERIFY00-UI-B
================================================================================
Gate: SEAP-AUDIO-VERIFY00-UI-B
Tested Git HEAD: a15f75a40260eef7b963272f08ef89d07764e9a7
Tested Git Branch: master
Tested Git Dirty: false
Git Status at Test: ''
Overall Exit Code: 0
Duration: 48.83 seconds
--------------------------------------------------------------------------------
TEST SUMMARIES:
  Targeted VERIFY00-UI-B (19 tests)  : 19 passed, 0 skipped, 0 failed, 0 errors [CLEAN]
  Targeted VERIFY00 Evidence (31 tests): 31 passed, 0 skipped, 0 failed, 0 errors [CLEAN]
  CVD Regression (63 tests)          : 63 passed, 0 skipped, 0 failed, 0 errors [CLEAN]
  Full Test Discovery Suite (431 tests): 363 passed, 68 skipped, 0 failed, 0 errors [CLEAN]
--------------------------------------------------------------------------------
SKIP REASONS (68 Skips):
  - 68 tests skipped due to unprovisioned local PostgreSQL / RabbitMQ integration services.
  - Zero audio, verification, or UI tests are skipped or failing.
--------------------------------------------------------------------------------
```

#### Detailed Breakdown of Targeted VERIFY00-UI-B Tests (19 / 19 Pass):
| Test Case | Finding / Focus | Result |
|:---|:---|:---:|
| `test_01_create_case_and_list_cases` | Case creation and listing lifecycle | **PASS** |
| `test_02_get_case_data_bundle` | Complete case data aggregation | **PASS** |
| `test_03_run_phase_simulated_before_and_after` | Phase execution in simulated mode | **PASS** |
| `test_04_human_verbatim_revisions_and_immutability` | Human verbatim immutability & revisions | **PASS** |
| `test_05_reviewer_feedback_revisions_and_classifications`| Reviewer classification validation | **PASS** |
| `test_06_generate_paired_comparison_and_completed_status`| Paired comparison generation | **PASS** |
| `test_07_safe_rendering_and_cvd_shadow_mode_invariants` | XSS prevention & CVD shadow invariants | **PASS** |
| `test_08_phase_retake_immutability` | Retake phase allocation (`BEFORE-R2`) | **PASS** |
| `test_09_unauthorized_live_transport_zero_calls` | Live transport consent fail-closed | **PASS** |
| `test_10_shared_asr_orchestration_is_used_by_both_http_paths` | `UI-P0-01`: Shared `orchestrate_asr_pipeline` | **PASS** |
| `test_11_non_wav_source_canonical_playback_truthful` | `UI-P1-01`: Truthful source & canonical WAV | **PASS** |
| `test_12_simulated_phase_adapter_calls_zero_persisted` | `UI-P1-02`: Simulated `adapter_calls = 0` in `run.json` | **PASS** |
| `test_13_simulated_phase_is_simulated_true_persisted` | `UI-P1-03`: `is_simulated = True` in `run.json` | **PASS** |
| `test_14_live_metadata_contract_is_simulated_false` | `UI-P1-03`: `is_simulated = False` for live runs | **PASS** |
| `test_15_human_verbatim_latest_revision_r10_outranks_r2`| `UI-P1-04`: Numeric ordering `R10 > R2` (Verbatim) | **PASS** |
| `test_16_reviewer_feedback_latest_revision_r10_outranks_r2`| `UI-P1-04`: Numeric ordering `R10 > R2` (Feedback) | **PASS** |
| `test_17_comparison_uses_latest_revisions_and_records_provenance`| `UI-P1-05`: Comparison provenance recording | **PASS** |
| `test_18_duplicate_case_id_fails_closed_409_metadata_unchanged`| `UI-P1-06`: Fail-closed 409 duplicate rejection | **PASS** |
| `test_19_repeated_comparison_option_b_revisioned` | `UI-P2-01`: Option B append-only comparison | **PASS** |

Evidence files:
- `tests/evidence/verify00_ui_b_test_execution_record.json`
- `tests/evidence/verify00_ui_b_test_execution_record.txt`
- Mirrored to `G:\SEAP-review\verify00_ui_b_test_execution_record.json` and `.txt`.

---

### 10. Manual UI Evidence

Headless Chrome visual evidence was regenerated from `CASE-SIM-001` with all UI-B enhancements active:

| Artifact | Resolution | Content Verified | Link |
|:---|:---:|:---|:---:|
| `00_full_verification_dashboard.png` | 1600x3600 | Complete dashboard with all provenance badges & sections | [View Screenshot](file:///G:/SEAP-review/ui_evidence/00_full_verification_dashboard.png) |
| `01_intended_script_and_before.png` | 1600x1020 | Intended Script, Stepper, BEFORE Audio Player & ASR | [View Screenshot](file:///G:/SEAP-review/ui_evidence/01_intended_script_and_before.png) |
| `02_human_verbatim_and_feedback.png` | 1600x1200 | Human Verbatim R1, Uncertain Spans, Reviewer Feedback R1 | [View Screenshot](file:///G:/SEAP-review/ui_evidence/02_human_verbatim_and_feedback.png) |
| `03_after_recording_and_asr.png` | 1600x1000 | AFTER Recording, ASR AFTER & Human Verbatim R1 | [View Screenshot](file:///G:/SEAP-review/ui_evidence/03_after_recording_and_asr.png) |
| `04_paired_comparison.png` | 1600x900 | Comparison with Revision Badges (`Bản đối chứng: R1`, BEFORE Human R1, AFTER Human R1, Feedback R1) | [View Screenshot](file:///G:/SEAP-review/ui_evidence/04_paired_comparison.png) |
| `05_cvd_advisory_shadow_mode.png` | 1600x600 | CVD Advisory Shadow Mode & Candidate Tokens | [View Screenshot](file:///G:/SEAP-review/ui_evidence/05_cvd_advisory_shadow_mode.png) |

All screenshots reside in `tests/evidence/ui/` and are mirrored in `G:\SEAP-review\ui_evidence\`.

---

### 11. Changed Files

```text
modified:
  demo_app/app.py                      # Shared orchestrate_asr_pipeline, canonical audio serving, 409 duplicate handling
  demo_app/static/index.html           # Revision provenance badge containers in Section E
  demo_app/static/app.js               # Provenance badge rendering in Section E
  src/seap/voice/audio_verify_store.py # Numeric revision sorting, duplicate case check, adapter_calls, is_simulated, comparison provenance, Option B revisioning
  tools/setup_simulated_ui_case.py     # Simulation generator with adapter_calls=0, is_simulated=True, canonical WAV bytes
  tests/evidence/audio_verify00/CASE-SIM-001/ # Regenerated simulation evidence with authoritative run.json metadata

added:
  tests/unit/test_audio_verify00_ui.py (expanded from 9 to 19 tests)
  tools/record_verify00_ui_b_evidence.py
  tests/evidence/verify00_ui_b_test_execution_record.json
  tests/evidence/verify00_ui_b_test_execution_record.txt
  docs/handoffs/ANTI_SEAP_AUDIO_VERIFY00_UI_B_20260920.md
```

---

### 12. Known Limitations & Strict Scope Guard

1. **Provider Probabilities:** Groq's Whisper Large-v3-Turbo does not provide word-level probabilities. Section F truthfully reports that CVD operates as an advisory shadow heuristic without counterfeit probabilities.
2. **Local PostgreSQL/RabbitMQ Services:** 68 integration tests remain skipped due to local database availability. All speech, verification, store, and UI tests pass 100%.
3. **Strict Invariant Guard:**
   - Audio 2 acceptance was **NOT** executed.
   - `FLR-RUN03`, `RAG`, and `FINE-TUNING` gates remain **LOCKED**.
   - `CVD` remains strictly **advisory/shadow-only**; no transcript auto-correction or word-level replacement occurred.
   - Safe frontend rendering (`textContent`) was preserved across all dynamic text elements.

---

### 13. Final Git Status

```text
Branch: master
Tested Code HEAD (H_CODE): a15f75a40260eef7b963272f08ef89d07764e9a7
Tested Git Dirty: false
Git Status at Test: ""
Final Git Commit (H_FINAL): docs(verify00-ui-b): complete SEAP-AUDIO-VERIFY00-UI-B closure handoff and test evidence record
```

---

SEAP-AUDIO-VERIFY00-UI-B is READY FOR ASTRA AUDIT / AUDIO-2 READINESS VERDICT.
