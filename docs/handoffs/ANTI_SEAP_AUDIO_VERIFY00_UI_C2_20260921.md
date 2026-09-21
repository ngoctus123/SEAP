# ANTI HANDOFF REPORT
## SEAP-AUDIO-VERIFY00-UI-C2 — Minimal Contract Closure: Strict Canonical Validation & Strict Reference Identity

- **Gate:** `SEAP-AUDIO-VERIFY00-UI-C2`
- **Date:** 2026-09-21
- **Author:** Anti (Voice AI Integration Engineer & Backend Architect)
- **Reviewer:** Astra
- **Human Lead:** Lê Ngọc Tú
- **Assignment:** [`ASTRA_UI_C_AUDIT_AND_UI_C2_ASSIGNMENT_20260921.md`](file:///G:/SEAP-review/ASTRA_UI_C_AUDIT_AND_UI_C2_ASSIGNMENT_20260921.md)
- **Baseline HEAD:** `e4dbc1c` (UI-C documentation closure)
- **Tested Code HEAD (H_CODE):** `1e8f2c16dc38162f31d9e146819e9a5cd94cbeac` (tested clean, `tested_git_dirty = false`, `git_status_at_test = ""`)
- **Branch:** `master`
- **Status:** Complete & Ready for Audit

---

### 1. Baseline HEAD & Context of Audit Findings

```text
Baseline HEAD Observed by Astra: e4dbc1c (master @ e4dbc1c)
Repository: G:\NCKH_SEAP
Branch: master
Assignment: G:\SEAP-review\ASTRA_UI_C_AUDIT_AND_UI_C2_ASSIGNMENT_20260921.md
Prior Gate Verdict: SEAP-AUDIO-VERIFY00-UI-C : NOT ACCEPTED / MINIMAL FOLLOW-UP REQUIRED
Audio 2 Status: BLOCKED
```

Astra's architectural audit recognized that Strategy A and physical disk artifact tracking were successfully established in UI-C. However, three specific findings required minimal follow-up closure under `SEAP-AUDIO-VERIFY00-UI-C2`:
1. **UI-C-F01 (Blocking):** Canonical validation checked only `startswith(b"RIFF")`, failing to enforce full RIFF/WAVE container structure and SEAP canonical parameters (16kHz, mono, 16-bit PCM WAV).
2. **UI-C-F02 (Blocking):** `evidence_store_ref` allowed divergent paths if the file at the divergent path contained identical bytes/hash, violating the strict identity contract `evidence_store_ref == canonical_audio_store_ref`.
3. **UI-C-F03 (Documentation):** Stale hash in Section 10 of UI-C handoff markdown report (`c3e7ed...`) compared to actual regenerated disk artifact (`346694...`).

---

### 2. Tested Code HEAD (H_CODE)

```text
Tested Code HEAD (H_CODE): 1e8f2c16dc38162f31d9e146819e9a5cd94cbeac
Git Dirty Status at Test: false (tree was completely clean)
Git Status Short at Test: ""
Commit Message: feat(verify00-ui-c2): implement strict canonical WAV validation and strict legacy ref identity
```

Implementation changes contained in `H_CODE`:
1. [`src/seap/audio/canonicalize.py`](file:///G:/NCKH_SEAP/src/seap/audio/canonicalize.py):
   - Added authoritative `validate_canonical_wav(audio_bytes: bytes) -> None` using Python's standard library `wave` module.
   - Added boolean helper `is_canonical_seap_wav(audio_bytes: bytes) -> bool`.
2. [`src/seap/voice/audio_verify_store.py`](file:///G:/NCKH_SEAP/src/seap/voice/audio_verify_store.py):
   - Removed unsafe RIFF-only shortcut (`elif audio_bytes.startswith(b"RIFF")`).
   - Validated explicit `canonical_audio_bytes` using `validate_canonical_wav()`.
   - Verified that `audio_bytes` without explicit canonical bytes is only accepted directly if positively conforming to `is_canonical_seap_wav()`; otherwise automatically canonicalized via `canonicalize_audio()`.
   - Enforced strict reference identity: `evidence_store_ref == canonical_audio_store_ref`. Any divergence raises `ValueError` and prevents `run.json` creation.
3. [`tests/unit/test_audio_verify00_evidence.py`](file:///G:/NCKH_SEAP/tests/unit/test_audio_verify00_evidence.py):
   - Updated `setUp` and `test_15` to use authentic 16kHz mono 16-bit PCM WAV bytes generated via `wave.open()`.
4. [`tests/unit/test_audio_verify00_ui.py`](file:///G:/NCKH_SEAP/tests/unit/test_audio_verify00_ui.py):
   - Added 5 new negative regression tests (tests 24 to 28).
5. [`tools/record_verify00_ui_c2_evidence.py`](file:///G:/NCKH_SEAP/tools/record_verify00_ui_c2_evidence.py):
   - Dedicated UI-C2 evidence runner executing all 4 test suites and generating machine-readable records.

---

### 3. Canonical Validator Contract (C2-01)

The canonical validator is implemented in [`src/seap/audio/canonicalize.py`](file:///G:/NCKH_SEAP/src/seap/audio/canonicalize.py#L39-L74):

```python
def validate_canonical_wav(audio_bytes: bytes) -> None:
    """Validate that audio_bytes strictly adheres to SEAP Canonical WAV specifications:
    - Container: RIFF
    - Format: WAVE
    - Compression: PCM (uncompressed, comptype == 'NONE')
    - Channels: 1 (mono)
    - Sample Width: 2 bytes (16-bit PCM)
    - Sample Rate: 16000 Hz
    
    Raises:
        ValueError: If audio_bytes is not a valid SEAP canonical WAV.
    """
    if not isinstance(audio_bytes, (bytes, bytearray)):
        raise ValueError(f"Canonical audio must be bytes, got {type(audio_bytes).__name__}")
    if len(audio_bytes) < 44:
        raise ValueError(f"Canonical audio bytes too small for WAV header: {len(audio_bytes)} bytes (minimum 44)")
    if audio_bytes[:4] != b"RIFF" or audio_bytes[8:12] != b"WAVE":
        raise ValueError("Canonical audio must start with RIFF header and WAVE container format")

    try:
        with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
            channels = wf.getnchannels()
            width = wf.getsampwidth()
            framerate = wf.getframerate()
            comptype = wf.getcomptype()
    except Exception as e:
        raise ValueError(f"Canonical audio could not be parsed as valid WAV: {e}") from e

    if comptype != "NONE":
        raise ValueError(f"Canonical audio must be uncompressed PCM (comptype 'NONE'), got '{comptype}'")
    if channels != 1:
        raise ValueError(f"Canonical audio must be mono (1 channel), got {channels} channels")
    if width != 2:
        raise ValueError(f"Canonical audio must be 16-bit PCM (sample width 2 bytes), got width {width} bytes ({width * 8}-bit)")
    if framerate != 16000:
        raise ValueError(f"Canonical audio must have sample rate 16000 Hz, got {framerate} Hz")
```

---

### 4. Removed RIFF-Only Shortcut (C2-02)

In [`src/seap/voice/audio_verify_store.py`](file:///G:/NCKH_SEAP/src/seap/voice/audio_verify_store.py#L394-L417), the insecure `startswith(b"RIFF")` check was replaced with positive validation:

```python
# Authentic canonical bytes handling (C-04, C2-01, C2-02)
if canonical_audio_bytes is not None:
    # Caller supplied explicit canonical bytes -> MUST validate strict SEAP canonical format
    validate_canonical_wav(canonical_audio_bytes)
    canonical_audio_sha256 = hashlib.sha256(canonical_audio_bytes).hexdigest()
elif is_canonical_seap_wav(audio_bytes):
    # Source audio is ALREADY a valid SEAP canonical WAV (16kHz mono 16-bit PCM)
    canonical_audio_bytes = audio_bytes
    canonical_audio_sha256 = source_audio_sha256
else:
    # Source audio is non-canonical (e.g. WebM/Opus, 44.1kHz WAV, stereo WAV, 24-bit WAV)
    # Perform canonicalization to produce authentic 16kHz mono 16-bit PCM WAV
    canon_res = canonicalize_audio(audio_bytes, filename=filename)
    if canon_res.success and canon_res.canonical_bytes and is_canonical_seap_wav(canon_res.canonical_bytes):
        canonical_audio_bytes = canon_res.canonical_bytes
        canonical_audio_sha256 = hashlib.sha256(canonical_audio_bytes).hexdigest()
    else:
        raise ValueError(
            f"Audio input ('{filename}') is not canonical SEAP WAV and could not be canonicalized. "
            "Refusing dangerous fallback of relabeling arbitrary source bytes as canonical."
        )
```

**Guarantees:**
- Any audio supplied directly as `canonical_audio_bytes` that deviates from 16kHz mono 16-bit PCM raises `ValueError`.
- Any WAV source audio that is 44.1kHz, stereo, or 8/24-bit is never accepted directly as canonical; it is actively transcoded/downmixed via `canonicalize_audio()` to 16kHz mono 16-bit PCM WAV.

---

### 5. Strict `evidence_store_ref` Identity Contract (C2-03)

In [`src/seap/voice/audio_verify_store.py`](file:///G:/NCKH_SEAP/src/seap/voice/audio_verify_store.py#L451-L458):

```python
# 3. Contract: evidence_store_ref == canonical_audio_store_ref (C-02, C2-03)
if evidence_store_ref is not None and evidence_store_ref != resolved_canon_ref:
    raise ValueError(
        f"Strict contract violation: evidence_store_ref ('{evidence_store_ref}') must strictly equal "
        f"canonical_audio_store_ref ('{resolved_canon_ref}'). Divergent references are forbidden, "
        f"even if pointing to identical content."
    )
resolved_evidence_ref = resolved_canon_ref
```

**Guarantees:**
- Eliminates any content-based equivalence bypass.
- Any caller passing an `evidence_store_ref` that does not match `canonical_audio_store_ref` string-for-string raises `ValueError`.
- Because this check runs prior to writing `run.json`, no run file is created on rejection (atomic fail-closed).

---

### 6. New Negative Regression Tests (C2-04)

Added in [`tests/unit/test_audio_verify00_ui.py`](file:///G:/NCKH_SEAP/tests/unit/test_audio_verify00_ui.py#L848-L1045):

1. `test_24_canonical_validation_rejects_riff_non_wave`:
   - Passes RIFF container with non-WAVE form type (e.g. AVI).
   - Fails with `ValueError("Canonical audio must start with RIFF header and WAVE container format")`.
   - Confirms `run.json` is not persisted.
2. `test_25_valid_wav_44k_not_accepted_directly_as_canonical`:
   - Passes 44.1 kHz WAV as `canonical_audio_bytes`: raises `ValueError("sample rate 16000 Hz, got 44100 Hz")`. Confirms `run.json` not persisted.
   - Passes 44.1 kHz WAV as `audio_bytes`: successfully resampled to 16kHz WAV (`source_sha != canonical_sha`, verified `canon_file.getframerate() == 16000`).
3. `test_26_stereo_wav_not_accepted_directly_as_canonical`:
   - Passes stereo (2 channels) WAV as `canonical_audio_bytes`: raises `ValueError("mono (1 channel), got 2 channels")`. Confirms `run.json` not persisted.
   - Passes stereo WAV as `audio_bytes`: successfully downmixed to mono (`canon_file.getnchannels() == 1`).
4. `test_27_non_16bit_wav_not_accepted_directly_as_canonical`:
   - Passes 8-bit WAV as `canonical_audio_bytes`: raises `ValueError("16-bit PCM (sample width 2 bytes), got width 1 bytes (8-bit)")`. Confirms `run.json` not persisted.
   - Passes 8-bit WAV as `audio_bytes`: successfully converted to 16-bit PCM (`canon_file.getsampwidth() == 2`).
5. `test_28_divergent_evidence_store_ref_with_identical_bytes_rejected`:
   - Generates two distinct files `ref_a` and `ref_b` with identical canonical bytes.
   - Supplies `canonical_audio_store_ref = ref_a` and `evidence_store_ref = ref_b`.
   - Raises `ValueError("Strict contract violation: evidence_store_ref must strictly equal canonical_audio_store_ref")`.
   - Confirms `run.json` does not exist on disk.

---

### 7. Existing WebM Regression Result (C2-05)

`test_20_webm_opus_production_orchestration_provenance_and_serving` continues to pass cleanly with zero regression:
- Uses authentic fixture: [`tests/fixtures/sample_webm_opus.webm`](file:///G:/NCKH_SEAP/tests/fixtures/sample_webm_opus.webm).
- Runs through live REST endpoint `POST /api/verify00/cases/CASE-UI-001/phases/BEFORE-R8`.
- Verifies:
  - `source_sha != canonical_sha`
  - `source_audio_store_ref` resolves to disk artifact with matching hash.
  - `canonical_audio_store_ref` resolves to disk artifact with matching hash.
  - `evidence_store_ref == canonical_audio_store_ref`
  - `canonical_audio.wav` starts with RIFF/WAVE and is valid 16kHz mono 16-bit WAV.
  - Streaming `/audio` endpoint serves `Content-Type: audio/wav` with matching canonical hash.

---

### 8. CASE-SIM Current Mapping (C2-06, C2-07)

Accurate mapping verified directly against [`tests/evidence/audio_verify00/CASE-SIM-001/BEFORE/run.json`](file:///G:/NCKH_SEAP/tests/evidence/audio_verify00/CASE-SIM-001/BEFORE/run.json) and [`AFTER/run.json`](file:///G:/NCKH_SEAP/tests/evidence/audio_verify00/CASE-SIM-001/AFTER/run.json):

| Field | Value / Path | Verification Status |
| :--- | :--- | :---: |
| `source_audio_sha256` | `3466942c81917085b75711f1e537bbf41f93e4834987faaccaec4b0413887c94` | Exact Match |
| `source_audio_store_ref` | `demo_app/evidence_store/3466942c81917085b75711f1e537bbf41f93e4834987faaccaec4b0413887c94.raw` | File Exists on Disk & Tracked in Git |
| `canonical_audio_sha256` | `27111b568dffa789b0edd3a2a5c945dcf810f1d55b0997c19403788230c231ff` | Exact Match |
| `canonical_audio_store_ref`| `demo_app/evidence_store/27111b568dffa789b0edd3a2a5c945dcf810f1d55b0997c19403788230c231ff.raw` | File Exists on Disk & Tracked in Git |
| `evidence_store_ref` | `demo_app/evidence_store/27111b568dffa789b0edd3a2a5c945dcf810f1d55b0997c19403788230c231ff.raw` | Strict Identity Match (`== canonical_ref`) |

Both `.raw` files are force-tracked in git (`git ls-files demo_app/evidence_store/` confirms presence). No manual editing of hashes or references was performed.

---

### 9. Automated Test Results

Executed under Python 3.11.15 (`G:\NCKH_SEAP\.venv\Scripts\python.exe`):

| Test Suite | Total | Passed | Skipped | Failed | Errors | Duration | Result |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`targeted_verify00_ui_c2`** | 28 | 28 | 0 | 0 | 0 | 7.92s | **PASS** |
| **`targeted_verify00_evidence`** | 31 | 31 | 0 | 0 | 0 | 4.42s | **PASS** |
| **`cvd_regression`** | 63 | 63 | 0 | 0 | 0 | 1.04s | **PASS** |
| **`full_suite`** (discover) | 440 | 372 | 68 | 0 | 0 | 31.73s | **PASS** |

**Summary Metrics:**
- Total tests executed: **562** (440 full discovery + 122 targeted).
- Total failures: **0**.
- Total errors: **0**.
- Skipped tests in full discovery: **68** (PostgreSQL/RabbitMQ runtime unavailable, clearly attributed as runtime-blocked).
- Overall Exit Code: **0**.

---

### 10. Changed Files

| File | Change Type | Description |
| :--- | :---: | :--- |
| `src/seap/audio/canonicalize.py` | MODIFIED | Added `validate_canonical_wav` and `is_canonical_seap_wav` |
| `src/seap/voice/audio_verify_store.py` | MODIFIED | Removed RIFF shortcut, enforced canonical WAV validation, enforced strict `evidence_store_ref` identity |
| `tests/unit/test_audio_verify00_evidence.py` | MODIFIED | Updated `setUp` and test 15 to use authentic canonical WAV bytes |
| `tests/unit/test_audio_verify00_ui.py` | MODIFIED | Added tests 24-28 covering RIFF non-WAVE, 44.1kHz, stereo, 8-bit, and divergent ref rejection |
| `tools/record_verify00_ui_c2_evidence.py` | NEW | Dedicated test evidence runner for UI-C2 |
| `tests/evidence/verify00_ui_c2_test_execution_record.json` | NEW | Machine-readable test record |
| `tests/evidence/verify00_ui_c2_test_execution_record.txt` | NEW | Formatted test record text |
| `docs/handoffs/ANTI_SEAP_AUDIO_VERIFY00_UI_C2_20260921.md` | NEW | Official handoff report |

---

### 11. Known Limitations & Scope Lock Invariants

1. **Database & Message Broker Runtime Dependencies (68 Tests Skipped):**
   - 68 integration tests were skipped due to PostgreSQL (`localhost:5432`) and RabbitMQ (`localhost:5672`) services not running in local test environment. All unit tests pass with zero errors.
2. **CVD Advisory Mode:**
   - CVD continues to operate strictly in `ADVISORY / SHADOW ONLY` mode.
3. **Audio 2:**
   - Audio 2 is **NOT** open. The verdict belongs solely to Astra after auditing this UI-C2 report.

---

### 12. Final Git Status

```text
Repository Root: G:\NCKH_SEAP
Branch: master
Tested Code HEAD (H_CODE): 1e8f2c16dc38162f31d9e146819e9a5cd94cbeac
Working Tree Status at Test: CLEAN (tested_git_dirty = false, git_status_at_test = "")
All evidence files and handoff documentation committed and synchronized.
```

---

SEAP-AUDIO-VERIFY00-UI-C2 is READY FOR ASTRA AUDIT / AUDIO-2 READINESS VERDICT.
