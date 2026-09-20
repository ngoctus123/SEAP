# ANTI HANDOFF REPORT
## SEAP-AUDIO-VERIFY00B — Paired Audio Evidence Protocol & Audio 2 Readiness

- **Date:** 2026-09-20
- **Author:** Anti (Paired Voice AI & AppSec Engineer)
- **Reviewer:** Astra
- **Assignment:** [`ASTRA_SEAP_AUDIO_VERIFY00B_ANTI_ASSIGNMENT_20260920.md`](file:///G:/SEAP-review/ASTRA_SEAP_AUDIO_VERIFY00B_ANTI_ASSIGNMENT_20260920.md)
- **Git Commit:** `fe0e403d2de252a35fd8ad5b95b8d067993fd8d2`
- **Working Tree:** Clean (`nothing to commit, working tree clean`)

---

## 1. Files Changed & Added

| Status | File Path | Description |
| :--- | :--- | :--- |
| **MODIFIED** | `.gitignore` | Exclude `demo_app/evidence_store/*` raw audio from git; track `.gitkeep` |
| **MODIFIED** | `src/seap/voice/groq_adapter.py` | Formalize OS-neutral `User-Agent: SEAP-Voice-Client/1.0`, zero fake OS platform claims |
| **NEW** | `demo_app/evidence_store/.gitkeep` | Anchor directory structure for local evidence store |
| **NEW** | `src/seap/voice/audio_verify_store.py` | Core VERIFY00B evidence protocol, schema validation, non-overwriting runs, probability audit, advisory-only CVD |
| **NEW** | `tools/audio_verify00_runner.py` | Single-command CLI & guided interactive wizard for Human Lead Audio 2 execution |
| **NEW** | `tests/unit/test_audio_verify00_evidence.py` | 10 mandatory unit tests covering hashes, sanitization, probability auditing, uncertain spans, phase non-overwrite, CVD advisory-only, and User-Agent invariants |
| **NEW** | `tests/evidence/audio_verify00/CASE-001/case_manifest.json` | Manifest preserving Audio 1 as `PARTIAL_HISTORICAL` with target spans |
| **NEW** | `tests/evidence/audio_verify00/CASE-001/script.txt` | Preserved intended script for Audio 1 |
| **NEW** | `tests/evidence/audio_verify00/CASE-001/before/run.json` | Known facts of Audio 1 (SHA-256 `c3e7ed...`, `source = HUMAN_OBSERVATION`) |
| **NEW** | `tests/evidence/audio_verify00/CASE-001/before/human_verbatim.json` | Human verbatim recording omission of 'a' and ambiguous transition span |
| **NEW** | `tests/evidence/audio_verify00/CASE-001/before/cvd_result.json` | Shadow advisory result documenting flags without transcript replacement |
| **NEW** | `tests/evidence/audio_verify00/CASE-001/feedback/reviewer_assessment.json` | Reviewer classification `SPEAKER_ERROR` and feedback before Take 02 |

---

## 2. User-Agent Root Cause & Final Implementation

### Root Cause Analysis
During the first real audio test, requests from the SEAP backend to Groq Cloud endpoint (`https://api.groq.com/openai/v1/audio/transcriptions`) using Python standard library `urllib` were rejected at the Cloudflare edge:
- **Default Header:** `User-Agent: Python-urllib/3.11`
- **Result:** Cloudflare Error 1010 / HTTP 403 Forbidden (automated scraping / bot signature blocklist).
- **Audio 1 Historical Note:** Because raw HTTP logs were not preserved during that browser session, this fact is formally classified as: `source = HUMAN_OBSERVATION` (no fabricated logs).

### Final Implementation & Constraints
In `src/seap/voice/groq_adapter.py`:
- Defined `DEFAULT_SEAP_USER_AGENT = "SEAP-Voice-Client/1.0"`.
- Removed all platform-falsifying strings (e.g. `(Windows NT 10.0; Win64; x64)`).
- `GroqAdapter` sends strictly `User-Agent: SEAP-Voice-Client/1.0`.
- Verified live against `https://api.groq.com/openai/v1/models`: returns **HTTP 200 OK**.
- Verified in unit test `test_groq_request_uses_seap_user_agent` and `test_groq_request_does_not_claim_fake_windows_platform`.

---

## 3. Evidence Storage Schema & Safety Invariants

Evidence is persisted under `tests/evidence/audio_verify00/`:

```text
CASE-XXX/
    case_manifest.json
    script.txt

    before/
        run.json
        provider_raw_sanitized.json
        normalized_asr.json
        cvd_result.json
        human_verbatim.json

    feedback/
        reviewer_assessment.json

    after/
        run.json
        provider_raw_sanitized.json
        normalized_asr.json
        cvd_result.json
        human_verbatim.json

    comparison/
        before_after_comparison.json
```

### Protocol Safety Invariants Enforced by `AudioVerifyStore`
1. **Zero Raw Audio in Git:** Raw audio bytes reside exclusively in `demo_app/evidence_store/<hash>.raw` (ignored by git). `run.json` references `audio_sha256`, `canonical_audio_sha256`, and relative store path.
2. **Phase Non-Overwriting:** `store_phase_run()` strictly partitions runs into `before/` and `after/`. Writing a duplicate run without `force=True` raises `FileExistsError`.
3. **No Probability Synthesis:** If Groq omits `probability` in `words[]` (or omits `words[]` entirely), `word_probability_present` is recorded as `false`. `normalized_asr.json` sets `confidence = None` without fabricating synthetic values (e.g., 1.0 or 0.5).
4. **Secret Sanitization:** `provider_raw_sanitized.json` redacts any `Authorization`, `api_key`, `bearer`, or `token` values while preserving verbatim structural keys (`text`, `segments`, `words`, `avg_logprob`, `no_speech_prob`).
5. **Human Verbatim & Uncertain Spans:** `human_verbatim.json` supports structured `uncertain_spans` (`start_sec`, `end_sec`, `status = "UNCERTAIN"`, `human_note`). Words are never forced into the transcript if the human ear cannot verify them.
6. **CVD Advisory-Only Invariant:** Under VERIFY00, `is_shadow: true` is strictly enforced. `resolved_transcript` is guaranteed identical to `baseline_transcript`. Automated token replacement/insertion is blocked.
7. **Paired Comparison:** `comparison/before_after_comparison.json` binds the exact `before_run_id` and `after_run_id`, diffs word tokens against human verbatim, and computes target span outcomes.

---

## 4. Audio 1 Historical Preservation Status (`CASE-001`)

Per Section 12, Audio 1 is preserved under `tests/evidence/audio_verify00/CASE-001/`:
- **Status:** `PARTIAL_HISTORICAL`
- **Audio Reference:** `c3e7ed9519666d808d3aef8d71040257dc641f4a69a0a5c5ba857808a543c6a9.raw` (869,326 bytes).
- **Target Spans:** `["I am a student", "technology", "I am"]`.
- **Classification:** `SPEAKER_ERROR` (speaker omitted `a` in `I am student`; ASR correctly transcribed spoken words).
- **Ambiguous Span:** Documented as `UNCERTAIN` between 14.5s and 16.0s (unclear intermediate vocalization).
- **Source Integrity:** All facts derived from session observation rather than machine logs are explicitly labeled `source = "HUMAN_OBSERVATION"`. Zero synthetic provider responses were generated.

---

## 5. Exact Workflow for Human Lead to Run Audio 2

The Human Lead can execute Audio 2 using either **Guided Interactive Wizard** or **Direct Subcommands**:

### Option A: Guided Interactive Wizard (Fastest & Recommended)
Open PowerShell and run:
```powershell
.\.venv\Scripts\python.exe tools/audio_verify00_runner.py interactive
```
The wizard will guide step-by-step:
1. Enter Case ID (`CASE-002`) and Intended Script (`I am a student...`).
2. Prompt for path to Take 01 audio (`take01.wav` or `.raw`), automatically run Whisper Large-v3-Turbo, and save `before/` artifacts.
3. Prompt for verbatim transcript heard and any uncertain spans.
4. Prompt for classification (`SPEAKER_ERROR`, `ASR_ERROR`, etc.) and feedback given to speaker.
5. Prompt for path to Take 02 audio (`take02.wav` or `.raw`), run ASR, and save `after/` artifacts.
6. Prompt for Take 02 verbatim transcript heard.
7. Automatically build and print `before_after_comparison.json`.

### Option B: Scripted CLI Subcommands
```powershell
# 1. Initialize CASE-002
.\.venv\Scripts\python.exe tools/audio_verify00_runner.py init-case --case-id CASE-002 --script "I am a student" --target-spans "I am a student"

# 2. Run Take 01 (BEFORE)
.\.venv\Scripts\python.exe tools/audio_verify00_runner.py run-phase --case-id CASE-002 --phase before --audio-file path/to/take01.wav

# 3. Record Human Verbatim (Take 01)
.\.venv\Scripts\python.exe tools/audio_verify00_runner.py enter-human --case-id CASE-002 --phase before --transcript "I am student"

# 4. Record Reviewer Assessment
.\.venv\Scripts\python.exe tools/audio_verify00_runner.py enter-feedback --case-id CASE-002 --classification SPEAKER_ERROR --feedback "Pronounce 'a' clearly"

# 5. Run Take 02 (AFTER)
.\.venv\Scripts\python.exe tools/audio_verify00_runner.py run-phase --case-id CASE-002 --phase after --audio-file path/to/take02.wav

# 6. Record Human Verbatim (Take 02)
.\.venv\Scripts\python.exe tools/audio_verify00_runner.py enter-human --case-id CASE-002 --phase after --transcript "I am a student"

# 7. Generate Comparison
.\.venv\Scripts\python.exe tools/audio_verify00_runner.py compare --case-id CASE-002
```

---

## 6. Targeted Test Results

Targeted execution of `tests/unit/test_audio_verify00_evidence.py`:

```text
test_before_after_phases_are_not_overwritten ... ok
test_comparison_references_exact_run_ids ... ok
test_cvd_cannot_auto_replace_during_verify00 ... ok
test_groq_request_does_not_claim_fake_windows_platform ... ok
test_groq_request_uses_seap_user_agent ... ok
test_human_uncertain_span_is_preserved ... ok
test_missing_word_probability_is_recorded_not_synthesized ... ok
test_provider_raw_response_is_sanitized ... ok
test_same_case_can_store_before_and_after_runs ... ok
test_verify00_run_artifact_contains_git_and_audio_hashes ... ok

Ran 10 tests in 1.256s
OK
```

Targeted execution of CVD regression suite (`test_cvd_provider_hardening.py`, `test_cvd_contracts.py`, `test_cvd_policy.py`):
```text
Ran 63 tests in 1.330s
OK
```

---

## 7. Full Test Discovery Suite Results

Full discovery suite command:
```powershell
.\.venv\Scripts\python.exe -c "import sys, unittest; sys.path.insert(0, 'src'); sys.path.insert(0, '.'); sys.path.insert(0, 'demo_app'); unittest.main(module=None, argv=['', 'discover', '-v', '-s', 'tests', '-t', '.'])"
```

**Result:**
```text
Ran 391 tests in 53.011s

OK (skipped=1)
```
- **Total Tests:** 391 (381 existing + 10 new)
- **Passed:** 390
- **Skipped:** 1 (`test_g1_pg_broker_integration.py` — RabbitMQ daemon not running on host; expected and documented)
- **Failed:** 0
- **Errors:** 0

---

## 8. Final Git State

- **Git HEAD SHA:** `fe0e403d2de252a35fd8ad5b95b8d067993fd8d2`
- **Branch:** `master`
- **Status:**
```text
On branch master
Your branch is ahead of 'origin/master' by 5 commits.
nothing to commit, working tree clean
```

---

## 9. SHA-256 Manifest of Changed & Evidence-Schema Files

```text
826d50e562e6cc9db6c98f623d9d942ac22a546af729a91be3691851271626b1  .gitignore
bd84960da9b16e49a6173f825f2083671e300dd241c054c64da9a6d6adce4f35  src/seap/voice/groq_adapter.py
9cd8b70246f0fc540b7f9fa075181a10f93c0e633cd0ebfd478d645f2ac97dbf  src/seap/voice/audio_verify_store.py
4dab0688c335de3608421aef2d8ec7ae807000f7bc2445415256f2fd267f8023  tools/audio_verify00_runner.py
5050ab2134f2c7101647624c08ddac68bac2f881decb60a404953d344ebd14c9  tests/unit/test_audio_verify00_evidence.py
0ac49250b7994853dbbb855aa24c61ed8f5020ae2bb2cc2c4a9a82ad7d76554b  demo_app/evidence_store/.gitkeep
72aa528ad11a14d16ace16ad0debcab029c857365eb6b8b3c6ab9f37a852d42c  tests/evidence/audio_verify00/CASE-001/case_manifest.json
49fca99ea17f6e63fda59dd1fb21079dc19408aa3c35441ac24c843adfd0f93b  tests/evidence/audio_verify00/CASE-001/script.txt
07adfe7871ad0ad2619d4de4952fb231f951894605450a653d2d1da19ec473b5  tests/evidence/audio_verify00/CASE-001/before/run.json
943986c4e25b05000414903463351a1767d1bf6c09431ecf988901f20bba5d92  tests/evidence/audio_verify00/CASE-001/before/human_verbatim.json
edd3bcda12134595b5b6adcc0aa2bade9d42d1a03b8bbd5087c910e4e1c4dcb3  tests/evidence/audio_verify00/CASE-001/before/cvd_result.json
43dc6d80f8151c264b516c319bb49c8c77661e807a397eb917fe1a10e2c60d55  tests/evidence/audio_verify00/CASE-001/feedback/reviewer_assessment.json
```

---

## 10. Known Limitations & Research Boundaries

1. **Audio 1 Raw Provider Response:** The raw JSON returned by Groq during Audio 1 was visible only in browser DevTools and was not captured to disk; it is preserved as `PARTIAL_HISTORICAL` with facts attributed to `source = HUMAN_OBSERVATION`.
2. **Evaluation Boundary:** In accordance with Section 17, no WER conclusions, model tuning, threshold changes, or RAG integrations were opened. CVD is strictly locked in advisory/shadow mode.
3. **Execution Gate:** Anti has strictly stopped after preparation. Audio 2 has NOT been run by Anti.

---

SEAP-AUDIO-VERIFY00B is READY FOR ASTRA AUDIT / AUDIO-2 READINESS VERDICT.
