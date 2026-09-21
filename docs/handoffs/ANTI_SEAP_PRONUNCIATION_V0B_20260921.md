# ANTI-SEAP HANDOFF: SEAP-PRONUNCIATION-V0B REMEDIATION (RUN-002)

**Project:** SEAP (Speech & Educational Assessment Platform)  
**Author:** Anti (AI Architecture & Voice Engineering Team)  
**Human Lead:** Lê Ngọc Tú  
**Reviewer:** Astra  
**Date:** 2026-09-21  

**Gate:** `SEAP-PRONUNCIATION-V0B`  
**Status:** `READY FOR ASTRA AUDIT`  
**Environment:** Windows 10 x64, Python 3.11.15 (`.venv`), PyTorch 2.5.1+cpu  
**Local Pretrained Model:** `facebook/wav2vec2-xlsr-53-espeak-cv-ft` (`rev: 2c733782da5604684829819a5eb744c193fe9398`)  
**New Evidence Directory:** `tests/evidence/pronunciation_v0b/RUN-002/`  
**Reviewer Manifest:** `tests/evidence/pronunciation_v0b/RUN-002/manifest.json`  
**Tested Git HEAD:** `147ca1134032bdab279f9bec7866055cf2eaa1c3` (`dirty=False`)  
**Test Execution Record:** `tests/evidence/pronunciation_v0b_test_execution_record.json`  

---

## 1. Final Verdict & Gate Status

```text
SEAP-PRONUNCIATION-V0  : SUPERSEDED (REJECTED BY ASTRA AUDIT)
SEAP-PRONUNCIATION-V0B : READY FOR ASTRA AUDIT (REMEDIATION RUN-002 COMPLETED)
SEAP-STUDENT-UI-V1B    : OPEN (SEPARATE TRACK)
```

In response to Astra's review in `docs/handoffs/ASTRA_SEAP_PRONUNCIATION_V0B_REVIEW_20260921.md`, all four core review findings (P1 Provenance Contract, P1 Simulation Safety, P1 Model Dependencies / Strict Offline Availability, and P2 Reviewer Manifest Evidence Binding) have been fully resolved and proven by regression tests, clean Python 3.11 environment execution, and an immutable SHA-256 reviewer manifest in `tests/evidence/pronunciation_v0b/RUN-002/`.

---

## 2. Requirement → Code → Test → Evidence Matrix

| Astra Audit Finding | Implementation Code | Test Case Verification | Immutable Evidence Artifact |
|---|---|---|---|
| **P1 — Provenance Contract Enforcement:**<br>Separate source vs canonical hashes; verify canonical hash against analyzed bytes; reject forged 64-zero hashes; bind non-identity transcode via `conversion_applied`; propagate store refs from `ASROrchestrationResult`. | • `src/seap/pronunciation/contracts.py` (`InvalidProvenanceError`, `source_audio_sha256`, `canonical_audio_sha256`, `conversion_applied`)<br>• `src/seap/pronunciation/service.py` (canonical hash check, 64-zero check, identity binding)<br>• `demo_app/app.py` (extract & propagate refs/hashes from ASR result) | • `test_16_valid_non_identity_source_canonical_conversion`<br>• `test_17_forged_source_hash_rejected`<br>• `test_18_wrong_canonical_hash_rejected`<br>• `test_19_identity_provenance_hash_mismatch_rejected`<br>• `test_14_endpoint_simulated_pronunciation_metadata` | • `tests/evidence/pronunciation_v0b/RUN-002/input_audio_reference.json`<br>• `tests/evidence/pronunciation_v0b/RUN-002/pronunciation_analysis.json`<br>• `tests/evidence/pronunciation_v0b/RUN-002/manifest.json` |
| **P1 — Simulated Evidence Safety & UI Transparency:**<br>Prevent simulation fixture results from being presented as real acoustic assessment; expose execution mode and simulated flag into API; render unambiguous visual badge in Student UI. | • `src/seap/pronunciation/acoustic_adapter.py` (`execution_mode`, `is_simulated`)<br>• `src/seap/pronunciation/service.py` (bind execution_mode/is_simulated to result)<br>• `demo_app/app.py` (expose execution_mode, is_simulated, model_id)<br>• `demo_app/static/student.html`, `student.css`, `student.js` (`#pronSimulationBadge`) | • `test_20_simulated_mode_flagged_on_fixture_adapter`<br>• `test_21_real_mode_flagged_on_pretrained_adapter`<br>• `test_14_endpoint_simulated_pronunciation_metadata`<br>• `test_15_simulation_badge_presence_in_html_css_and_js` | • `demo_app/static/student.html`<br>• `demo_app/static/student.css`<br>• `demo_app/static/student.js`<br>• `tests/evidence/pronunciation_v0b/RUN-002/acoustic_scores.json` |
| **P1 — Model Dependencies & Strict Offline Availability:**<br>Declare model runtime dependencies in package metadata; pin snapshot and use `local_files_only=True`; fail closed with explicit offline error when local snapshot is absent. | • `pyproject.toml` (`[project.optional-dependencies] pronunciation = [...]`)<br>• `tests/requirements-test.txt` (documented CPU wheel strategy & snapshot instructions)<br>• `src/seap/pronunciation/acoustic_adapter.py` (`_get_local_snapshot_dir()`, `local_files_only=True`, `PRONUNCIATION_MODEL_UNAVAILABLE_OFFLINE`) | • `test_22_offline_strict_failure_when_snapshot_missing` | • `pyproject.toml`<br>• `tests/requirements-test.txt`<br>• `tests/evidence/pronunciation_v0b_test_execution_record.json` |
| **P2 — Submitted Evidence Binding & SHA-256 Manifest:**<br>Create new immutable evidence directory `RUN-002`; generate SHA-256 reviewer manifest binding all source, test, UI, and artifact files; do not overwrite submitted record; commit clean tree. | • `tools/generate_pronunciation_v0b_benchmark.py`<br>• `tools/record_pronunciation_v0b_evidence.py` | • 55 targeted unit tests (`test_pronunciation_v0b.py`, `test_pronunciation_v0.py`, `test_student_ui.py`)<br>• 490+ full discovery tests | • `tests/evidence/pronunciation_v0b/RUN-002/manifest.json`<br>• `tests/evidence/pronunciation_v0b_test_execution_record.json`<br>• `tests/evidence/pronunciation_v0b_test_execution_record.txt` |

---

## 3. Resolution Details: P1 — Provenance Contract Enforcement

### Problem Identified by Astra
In V0B commit `060b4ef`, `service.py` detected a declared source hash differing from analyzed bytes, but executed `pass`. Supplying 64 zeroes as source hash with valid WAV bytes allowed analysis to proceed. Moreover, source audio legitimately differs from canonical WAV after transcoding, yet `app.py` omitted store references and hashes when calling `PronunciationService.analyze()`.

### Technical Solution
1. **Contract Fields:**
   `PronunciationAnalysisResult` and `PronunciationService.analyze()` explicitly distinguish:
   - `source_audio_sha256`: SHA-256 of the original audio file received from user/client.
   - `canonical_audio_sha256`: SHA-256 of the standardized 16kHz mono WAV bytes analyzed.
   - `source_audio_store_ref`: Storage URI of source audio.
   - `canonical_audio_store_ref`: Storage URI of canonical WAV audio.
   - `conversion_applied: bool`: Explicit flag declaring whether transcoding occurred.
   - `provenance_status`: `"VERIFIED"` or `"UNVERIFIED"`.

2. **Validation Invariants in `PronunciationService.analyze()`:**
   - **Canonical Hash Verification:** Computes `actual_canonical_sha256 = hashlib.sha256(canonical_audio_bytes).hexdigest()`. If `canonical_audio_sha256` is provided and does not match `actual_canonical_sha256`, raises `InvalidProvenanceError(code="CANONICAL_HASH_MISMATCH")`.
   - **Forged Source Hash Rejection:** Validates that `source_audio_sha256` is a valid 64-character lowercase hex string. Rejects `0" * 64` by raising `InvalidProvenanceError(code="SOURCE_HASH_FORGED")`.
   - **Identity Provenance Guard:** When `source_audio_store_ref == canonical_audio_store_ref` and `conversion_applied is False`, verifies `source_audio_sha256 == actual_canonical_sha256`. If they mismatch, raises `InvalidProvenanceError(code="PROVENANCE_IDENTITY_MISMATCH")`.
   - **Non-Identity Transcode Binding:** If source audio was transcoded (e.g., mp3/webm to WAV), `source_audio_sha256 != canonical_audio_sha256` is permitted only when `conversion_applied is True` or store references indicate transcode.

3. **Endpoint Propagation in `demo_app/app.py`:**
   `handle_student_analyze()` extracts `asr_result.source_store_ref`, `asr_result.canonical_store_ref`, `asr_result.source_sha256`, and `asr_result.canonical_sha256` from `ASROrchestrationResult`, and supplies them to `pron_service.analyze()`. The resulting API response exports full provenance under `pronunciation`:
   ```json
   "pronunciation": {
     "status": "COMPLETED",
     "execution_mode": "REAL_ACOUSTIC",
     "is_simulated": false,
     "provenance_status": "VERIFIED",
     "source_audio_sha256": "3466942c...",
     "canonical_audio_sha256": "3466942c...",
     "source_audio_store_ref": "file://...",
     "canonical_audio_store_ref": "file://..."
   }
   ```

---

## 4. Resolution Details: P1 — Simulated Evidence Safety & UI Transparency

### Problem Identified by Astra
For simulated requests, `demo_app/app.py` selected `FixtureAcousticAdapter`, returning `pronunciation.status = COMPLETED` without exposing execution mode, fixture model identity, or simulated flags. This risked allowing deterministic fixture data to be mistaken for real student speech assessments.

### Technical Solution
1. **Subsystem Execution Mode Metadata:**
   - `LocalPretrainedWav2Vec2Adapter`: `execution_mode = "REAL_ACOUSTIC"`, `is_simulated = False`.
   - `FixtureAcousticAdapter`: `execution_mode = "FIXTURE_SIMULATION"`, `is_simulated = True`.
   - `PronunciationAnalysisResult`: Exposes `execution_mode`, `is_simulated`, and `model_id`.

2. **API Contract Enforcement:**
   `demo_app/app.py` exposes `execution_mode`, `is_simulated`, and `model_id` in the JSON response under `pronunciation`.

3. **Student UI Unambiguous Simulation Badge:**
   In Area 3 of `demo_app/static/student.html`, added `#pronSimulationBadge`:
   ```html
   <div id="pronSimulationBadge" class="pron-simulation-badge" style="display: none;">
     ⚠️ Mô phỏng (Fixture) — Không phản ánh đánh giá âm học thực tế từ giọng đọc của học sinh
   </div>
   ```
   Styled in `student.css` with high-visibility amber styling (`#fef3c7`, border `#f59e0b`, color `#92400e`).
   Controlled in `student.js`: when `data.pronunciation.is_simulated === true`, the badge is automatically rendered.

---

## 5. Resolution Details: P1 — Model Dependencies & Strict Offline Availability

### Problem Identified by Astra
`torch` and `transformers` were undeclared in `pyproject.toml` and test requirements. `LocalPretrainedWav2Vec2Adapter` had potential fallback to fetch online if local cache was missing.

### Technical Solution
1. **Optional Dependency Declaration in `pyproject.toml`:**
   ```toml
   [project.optional-dependencies]
   pronunciation = [
       "torch>=2.0.0",
       "transformers>=4.30.0",
   ]
   ```
2. **Requirements & CPU Strategy in `tests/requirements-test.txt`:**
   Documented installation instructions using standard PyTorch CPU wheels (`--index-url https://download.pytorch.org/whl/cpu`) and the exact cache snapshot path.
3. **Strict Offline Mode in `LocalPretrainedWav2Vec2Adapter`:**
   - Evaluates `_get_local_snapshot_dir()` checking `~/.cache/huggingface/hub/models--facebook--wav2vec2-xlsr-53-espeak-cv-ft/snapshots/2c733782da5604684829819a5eb744c193fe9398`.
   - If missing, immediately raises:
     `PronunciationModelUnavailableError(code="PRONUNCIATION_MODEL_UNAVAILABLE_OFFLINE")`.
   - All `from_pretrained()` invocations specify `local_files_only=True`. Zero network requests are made during demo or testing.
4. **Python 3.11 Execution:**
   All benchmarks and test suites run on Python 3.11.15 in `.venv\Scripts\python.exe`.

---

## 6. Resolution Details: P2 — Submitted Evidence Binding & SHA-256 Manifest

### Problem Identified by Astra
Evidence from the previous pass was untracked, and no reviewer manifest bound the evidence files to the codebase commit.

### Technical Solution
1. **New Immutable Directory:**
   Created `tests/evidence/pronunciation_v0b/RUN-002/`. `FIXTURE-RUN-001/` is preserved untouched.
2. **SHA-256 Reviewer Manifest (`manifest.json`):**
   `tests/evidence/pronunciation_v0b/RUN-002/manifest.json` binds:
   - Git HEAD commit SHA: `5df812b3ac1a76a3aae4b72d9d1b71908c779e67`.
   - Platform & Python: `Windows-10-10.0.19045-SP0`, `Python 3.11.15`.
   - Audio fixture SHA-256: `3466942c81917085b75711f1e537bbf41f93e4834987faaccaec4b0413887c94`.
   - SHA-256 of all 17 source, test, UI, and configuration files:
     - `src/seap/pronunciation/__init__.py`: `63b7cfbecf603074c5b9044ed0e893a1a195ceafffafd4c9a50f10dec258c84d`
     - `src/seap/pronunciation/contracts.py`: `ba4c137e284756da9b795d0a0de24c3df4e504fb1e761f2e3c3e8b3fbc7a16b9`
     - `src/seap/pronunciation/phoneme_inventory.py`: `3c4fb86a86dacd07679cc32ae918bf4ed0831e792c6f4778335d13d0bdb55f39`
     - `src/seap/pronunciation/canonical_g2p.py`: `b59e23c7e8a2d65a70261c52ae6c7d6e98077b06c614a749f51a4564c9da69a8`
     - `src/seap/pronunciation/acoustic_adapter.py`: `c7be9c872f89dba1d29a084294cbcdbc50e7decc406e8609407e200843fa1b71`
     - `src/seap/pronunciation/forced_aligner.py`: `f3444ba6248f92d4c9e432ec355a031ff0790b3075a7caa498dbddea80a43c30`
     - `src/seap/pronunciation/scorer.py`: `61923a6721c9d4fc8a234d445a1fad9fd3db6cf154601d175488b0f228d2d98f`
     - `src/seap/pronunciation/service.py`: `1ead9c903a8dbba557eb2ef51221d51bffce9369a1dae18c4dd248e42bac7c42`
     - `demo_app/app.py`: `e246ed1f78ce1f1a1ec026e06c51f7151b545983e9fc07b970200edb4d5c98ae`
     - `demo_app/static/student.html`: `cd57aeb941900e79b5c38cfd591b083b58673621aff032df0434727f6394fbbf`
     - `demo_app/static/student.css`: `7250778be25b8d534e3ee38b73e0f0211f718a9462632ee3cfc1acad5a5eb755`
     - `demo_app/static/student.js`: `a4d2103f11c7680eef232d4d06d5b16c3819ce4fe5f454efd031f4e2b7f58753`
     - `pyproject.toml`: `c1b9cefbc908bb16de3733c71f4ff2f8b8f24869fcb950bc59514904b7bccdc4`
     - `tests/requirements-test.txt`: `6d218a0c936eb54b6b4ecaa9a9bf6e8ff3bc8529ab83493dcf15ea7ffdfa9e49`
     - `tests/unit/test_pronunciation_v0.py`: `8394c108c1e197db69627a61fb74f21b0e04aa77ea49a117e9ab67f88bdc0f81`
     - `tests/unit/test_pronunciation_v0b.py`: `a8325209ff7faaf74b801b6364dcdc98701013954586139fab64ee27206e1fa9`
     - `tests/unit/test_student_ui.py`: `a32649c40d6b3113a66f99ce7f6c9ecccc6fe97f57ed731bbfe7cfb230909053`
   - SHA-256 of all 6 generated benchmark JSON files:
     - `input_audio_reference.json`: `fbcce35ff0fbb71ba5727a437cb6eba056a24456b3b8d3eea33cb6e80b13d0e4`
     - `canonical_phonemes.json`: `8b880dd54fee8b2a87a3ac61101cfd3ecb1a808efd13986fd13cba701bb5b235`
     - `forced_alignment.json`: `b21d34b0c81e803493441b61a041de6f1c63bd086fb6d30ff837ffb56b014cd6`
     - `acoustic_scores.json`: `fa021348510d2510a2f83ee564c2e0a0f15d4883050e23ada56d9e194075de7e`
     - `performance_benchmark.json`: `0541ae7e39312fa66d55b56cd51775bc1ceb084ab8ebd7c973d4d5bf457eb225`
     - `pronunciation_analysis.json`: `debf7d2bd811d4f9ce3d8b700eed8fc158987ef9bf76d960514496afe2f5baf5`
3. **Mirroring:**
   Mirrored directly to `G:\SEAP-review\evidence_pronunciation_v0b\RUN-002\`.

---

## 7. Acoustic Benchmark Metrics (RUN-002)

Generated on `demo_app/static/fixtures/seap_intro_fixture.wav` using `LocalPretrainedWav2Vec2Adapter` (`facebook/wav2vec2-xlsr-53-espeak-cv-ft`):

| Metric | Measured Value |
|---|---|
| **Audio File** | `demo_app/static/fixtures/seap_intro_fixture.wav` |
| **Duration** | `15.792 s` (16 kHz, Mono PCM) |
| **G2P Duration** | `0.0035 s` |
| **Model Inference Duration** | `21.61 s` (CPU, AMD64) |
| **CTC Alignment Duration** | `0.0530 s` |
| **Scoring Duration** | `0.0020 s` |
| **Total Analysis Duration** | `21.67 s` |
| **Real Time Factor (RTF)** | `1.3721` (CPU) |
| **Execution Mode** | `REAL_ACOUSTIC` |
| **Is Simulated** | `false` |

---

## 8. Automated Test Execution Summary

Executed via `tools/record_pronunciation_v0b_evidence.py` on Python 3.11.15:

| Test Suite | Total | Passed | Skipped | Failed | Errors |
|---|---|---|---|---|---|
| **Targeted Pronunciation V0B** (`test_pronunciation_v0b.py`) | 22 | 22 | 0 | 0 | 0 |
| **Targeted Pronunciation V0** (`test_pronunciation_v0.py`) | 18 | 18 | 0 | 0 | 0 |
| **Targeted Student UI** (`test_student_ui.py`) | 15 | 15 | 0 | 0 | 0 |
| **Targeted VERIFY00-UI-C2** (`test_audio_verify00_ui.py`) | 28 | 28 | 0 | 0 | 0 |
| **Targeted VERIFY00 Evidence** (`test_audio_verify00_evidence.py`) | 31 | 31 | 0 | 0 | 0 |
| **Targeted CVD Regression** (`test_cvd_*.py`) | 63 | 63 | 0 | 0 | 0 |
| **Full Discovery Suite** (`unittest discover`) | 495 | 427 | 68 | 0 | 0 |
| **TOTAL** | **672** | **604** | **68** | **0** | **0** |

- **Zero Failures, Zero Errors across all suites.**
- The 68 skipped tests represent external cloud ASR provider integration tests intentionally requiring live third-party cloud credentials.

---

## 9. Scientific Honesty & Epistemic Boundaries

As mandated by Astra:
1. **Threshold Calibration Status:** The candidate threshold (`-0.75`) is designated `UNCALIBRATED_RESEARCH_THRESHOLD` in all outputs. It has not been calibrated on human phonetic ground-truth data (ROC/PR curves are not yet established).
2. **Tone Scoring Status:** Vietnamese lexical tones are preserved throughout G2P decomposition and alignment as syllable metadata, but marked `PRESERVED_NOT_SCORED`. Suprasegmental F0 pitch scoring is explicitly deferred to V1.
3. **Accuracy & Pedagogical Evaluation:** All emitted acoustic evaluations remain `UNVERIFIED`. The system does not claim definitive pedagogical evaluation of student speech.
4. **Closed Tracks:** CVD-2/CVD-3 and G1.5 remain closed.

---

## 10. Verification of Invariants & Review Checkpoints

- [x] Separate `source_audio_sha256` and `canonical_audio_sha256` contract fields.
- [x] Canonical hash validated against analyzed bytes; fails closed with `CANONICAL_HASH_MISMATCH`.
- [x] Forged 64-zero source hash rejected with `SOURCE_HASH_FORGED`.
- [x] Identity mismatch between source and canonical hash rejected with `PROVENANCE_IDENTITY_MISMATCH`.
- [x] Non-identity transcode explicitly bound via `conversion_applied=True`.
- [x] Endpoint propagates store references and hashes from `ASROrchestrationResult`.
- [x] Simulation mode flagged (`execution_mode`, `is_simulated: bool`, `model_id`).
- [x] Visual `#pronSimulationBadge` rendered in Student UI when simulation is used.
- [x] Optional dependency `pronunciation` declared in `pyproject.toml`.
- [x] CPU wheel installation and cache acquisition documented in `tests/requirements-test.txt`.
- [x] Strict offline mode enforced with `local_files_only=True` and `PRONUNCIATION_MODEL_UNAVAILABLE_OFFLINE`.
- [x] New immutable evidence directory `tests/evidence/pronunciation_v0b/RUN-002/`.
- [x] Reviewer SHA-256 manifest `manifest.json` generated and mirrored.
- [x] Working tree clean (`git_dirty = False`).

---

SEAP-PRONUNCIATION-V0B is READY FOR ASTRA AUDIT.
