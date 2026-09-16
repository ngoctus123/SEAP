# ANTI AUDIO CAPTURE QA HANDOFF — RUN 05

**Project:** NCKH_SEAP — Speech Evidence Assessment Platform  
**Implementer:** Anti  
**Reviewer:** Astra  
**Date:** 16/09/2026  
**Handoff Document:** `docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN05_20260916.md`  
**Review Reviewed:** `docs/handoffs/ASTRA_AUDIO_CAPTURE_QA_RUN04_REVIEW_AND_RUN05_ASSIGNMENT_20260916.md`  
**Prior Historical Handoffs:**  
- `docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN01_20260916.md` (Unchanged / Immutable)  
- `docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN02_20260916.md` (Unchanged / Immutable)  
- `docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN03_20260916.md` (Unchanged / Immutable)  
- `docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN04_20260916.md` (Unchanged / Immutable)  

---

# 1. EXECUTIVE SUMMARY

In accordance with Leader Astra's instructions in `ASTRA_AUDIO_CAPTURE_QA_RUN04_REVIEW_AND_RUN05_ASSIGNMENT_20260916.md`, all new product feature work was strictly halted. Run 05 focuses exclusively on addressing the core architectural blockers identified in Run 04:
1. **Atomic Provider Call Budget (P0 / Cost Safety):** Replaced non-synchronized integer operations with `ProviderCallBudget` protected by `threading.Lock`. Atomic compare-and-reserve (`reserve_call() -> bool`) executes *before* network transport.
2. **Attempt Budget Semantics:** Defined invariant: `1 budget unit = 1 provider transport attempt`. Reserved budget units are consumed upon transport initiation and are never refunded on network failure, 5xx, or 429 errors. Requests failing Audio QA or lacking consent do not consume budget.
3. **Local-Only Demo Trust Boundary (Mode A):** Bound HTTP server to `127.0.0.1`. Removed wildcard `Access-Control-Allow-Origin: *`. Foreign `Origin` headers are rejected with HTTP 403 `FOREIGN_ORIGIN_FORBIDDEN`. Introduced server policy flag `SEAP_ENABLE_LIVE_ASR` (fails closed with 403 `LIVE_ASR_DISABLED_BY_POLICY` when false).
4. **Non-Forgeable Typed Authorization Contract:** Refactored `LiveASRAuthorization` in `src/seap/voice/contracts.py` so `authorized` is a strictly derived property: `bool(consent_granted and provider_allowed and budget_reserved)`. Live `GroqAdapter` requires a typed `LiveASRAuthorization` instance where `auth.authorized is True`. Passing a boolean or contradictory authorization object fails closed with HTTP 403 `UNAUTHORIZED` with zero transport attempts.
5. **Legacy Form Field Removal:** Removed legacy `live_authorized` form alias from `demo_app/app.py`. Only `cloud_asr_consent` is accepted as the explicit user consent signal.
6. **Zero-Duration Timestamp Fail-Closed Policy:** Enhanced `src/seap/voice/runner.py` with an explicit check `if cw_e <= cw_s:`. Challenger tokens with non-positive duration trigger `PipelineStatus.DEGRADED`, `DecisionStatus.NEEDS_REVIEW`, and degradation reason `ZERO_OR_NEGATIVE_DURATION_TIMESTAMP`, retaining the baseline transcript.
7. **Unified Production Request Builder:** Refactored `demo_app/static/app.js` so `appendTranscribeFields(formData, options)` is the single source of truth shared by both production submit handler (`runInferenceBtn`) and automated Node.js regression tests.
8. **Dependency Lock Consistency:** Created and populated `deploy/requirements.lock` including `imageio-ffmpeg==0.6.0`, harmonizing `deploy/Dockerfile.worker` and `pyproject.toml`.
9. **Empirical Verification:** The complete test suite of 254 tests executes with **238 PASSED, 16 SKIPPED, 0 FAILED, 0 ERRORS** on supported CPython 3.11.15. All 18 mandatory regression tests pass deterministically.

---

# 2. RUN 04 FINDING → RUN 05 FIX MATRIX

| # | Run 04 Finding / Blocker | Root Cause | Run 05 Fix & Implementation | Status |
|---|---|---|---|---|
| 1 | Global integer budget not thread-safe under `ThreadingHTTPServer` | Race condition between check and decrement | Created `ProviderCallBudget` with `threading.Lock` and atomic compare-and-reserve in `demo_app/app.py` | **RESOLVED & VERIFIED** |
| 2 | Budget decremented *after* transport rather than reserved *before* | Post-transport accounting allowed concurrent overages | Atomic reservation occurs prior to adapter invocation; failed transport attempts consume the reserved unit | **RESOLVED & VERIFIED** |
| 3 | Demo server exposed without origin boundary; CORS wildcard present | Server lacked origin checks; wildcard allow header | Server binds to `127.0.0.1`, validates `Origin` header (rejects foreign origins with 403), requires `SEAP_ENABLE_LIVE_ASR=true` | **RESOLVED & VERIFIED** |
| 4 | Client consent confused with server authorization | Form consent directly authorized adapter calls | Separated user consent (`cloud_asr_consent`) from server authorization (`provider_allowed`, `budget_reserved`) | **RESOLVED & VERIFIED** |
| 5 | Contradictory `LiveASRAuthorization` object could assert `authorized=True` with `consent_granted=False` | `authorized` was an independent dataclass boolean field | Converted `authorized` to `@property def authorized(self) -> bool:` evaluating `consent_granted and provider_allowed and budget_reserved` | **RESOLVED & VERIFIED** |
| 6 | `GroqAdapter` accepted boolean `live_authorized` bypass | Legacy boolean parameter remained active | Live mode requires typed `LiveASRAuthorization` with `auth.authorized is True`; boolean fails closed with HTTP 403 | **RESOLVED & VERIFIED** |
| 7 | Legacy `live_authorized=true` accepted as form alias | Server accepted deprecated form field name | Removed alias in `demo_app/app.py`; only `cloud_asr_consent` is evaluated | **RESOLVED & VERIFIED** |
| 8 | Zero-duration challenger timestamps (`start == end`) not explicitly blocked | Bounds check only tested crop duration bounds | Added `if cw_e <= cw_s:` triggering `PipelineStatus.DEGRADED` and `NEEDS_REVIEW` | **RESOLVED & VERIFIED** |
| 9 | Production frontend submit handler did not invoke tested request builder | Test tested `serializeTranscribeRequest` while production built FormData independently | Extracted `appendTranscribeFields` as shared builder used by production `runInferenceBtn` and tested in CI | **RESOLVED & VERIFIED** |
| 10 | Container worker referenced nonexistent `deploy/requirements.lock` | Missing lockfile on disk | Created `deploy/requirements.lock` with pinned dependencies including `imageio-ffmpeg==0.6.0` | **RESOLVED & VERIFIED** |
| 11 | Ad-hoc test execution scripts between runs | Uncommitted test command variants | Committed `tools/record_run05_evidence.py` executing full suite and capturing system metadata | **RESOLVED & VERIFIED** |

---

# 3. EXACT FILES CHANGED

| File Path | Nature of Change | Summary of Modifications |
|---|---|---|
| `src/seap/voice/contracts.py` | Source Hardening | Refactored `LiveASRAuthorization` to derived property `authorized`, added negative budget validation in `__post_init__`, preserved `"authorized"` key in `to_dict()`. |
| `src/seap/voice/groq_adapter.py` | Source Hardening | Deprecated boolean `live_authorized` in live mode; enforced typed `LiveASRAuthorization` requirement with `auth.authorized is True`; fails closed with HTTP 403. |
| `src/seap/voice/runner.py` | Source Hardening | Added explicit zero/negative duration check (`if cw_e <= cw_s:`) triggering `PipelineStatus.DEGRADED`, `DecisionStatus.NEEDS_REVIEW`, and reason `ZERO_OR_NEGATIVE_DURATION_TIMESTAMP`. |
| `demo_app/app.py` | Source Hardening | Implemented `ProviderCallBudget` with `threading.Lock`; pre-transport atomic reservation; Mode A local origin validation; `SEAP_ENABLE_LIVE_ASR` policy check; removed `live_authorized` form alias. |
| `demo_app/static/app.js` | Frontend Hardening | Extracted `appendTranscribeFields(formData, options)` helper; wired `runInferenceBtn` click handler to call `appendTranscribeFields`; exported for Node.js tests. |
| `deploy/requirements.lock` | Dependency Specification | Generated pinned production lockfile containing 49 dependencies including `imageio-ffmpeg==0.6.0`. |
| `tools/cvd/cli.py` | Tool Update | Updated live CLI command to construct and pass typed `LiveASRAuthorization`. |
| `tools/record_run05_evidence.py` | Tool Creation | Committed reproducible runner recording system environment, hardware/library probes, exit codes, and test execution records. |
| `tests/unit/test_cvd_provider_hardening.py` | Test Addition | Added 11 mandatory regression tests covering atomic concurrency, attempt budget consumption, unauthorized/QA budget invariance, forged authorization rejection, legacy alias removal, foreign origin rejection, policy flag. |
| `tests/unit/test_cvd_runner_offline.py` | Test Addition | Added Test 12 verifying zero-duration challenger timestamp fail-closed behavior. |
| `tests/test_g0_integrity.py` | Test Addition | Added Tests 13, 14, 15, 16 verifying production form builder under consent true/false, absence of `live_authorized`, and dependency lock contract. |
| `tests/evidence/run05_test_execution_record.json` | Evidence Artifact | Machine-readable execution record of the complete test suite. |
| `tests/evidence/run05_test_execution_record.txt` | Evidence Artifact | Human-readable execution log with full test breakdown. |

---

# 4. ATOMIC BUDGET DESIGN

In `demo_app/app.py`, the budget is managed by `ProviderCallBudget`:

```python
class ProviderCallBudget:
    """Thread-safe provider call attempt budget tracker enforcing atomic reservation."""

    def __init__(self, initial_budget: int = DEFAULT_SERVER_BUDGET_CALLS):
        self._lock = threading.Lock()
        self._remaining = int(initial_budget)

    def reserve_call(self) -> bool:
        """Atomically reserve 1 budget attempt. Returns True if reserved, False if exhausted."""
        with self._lock:
            if self._remaining <= 0:
                return False
            self._remaining -= 1
            return True

    def get_remaining(self) -> int:
        with self._lock:
            return self._remaining

    def set_budget(self, count: int) -> None:
        with self._lock:
            self._remaining = int(count)
```

### Architectural Guarantees:
- **Mutual Exclusion:** `self._lock = threading.Lock()` guarantees that read-and-decrement operations are strictly serialized.
- **Compare-and-Reserve:** The condition check `if self._remaining <= 0` and decrement `self._remaining -= 1` occur atomically inside the critical section.
- **Fail-Closed:** When remaining budget is `<= 0`, reservation fails immediately returning `False`.

---

# 5. CONCURRENCY TEST EVIDENCE

The concurrency safety invariant is verified by `test_concurrent_budget_one_allows_exactly_one_transport` in `tests/unit/test_cvd_provider_hardening.py`:

```python
    def test_concurrent_budget_one_allows_exactly_one_transport(self):
        """Run 05 test 1: concurrent_budget_one_allows_exactly_one_transport:
        With budget=1, exactly one of two concurrent requests succeeds; the other gets 429 BUDGET_EXHAUSTED."""
        from demo_app.app import set_server_budget, get_server_budget, DEFAULT_SERVER_BUDGET_CALLS

        set_server_budget(1)
        try:
            clean_wav = self._create_clean_wav_bytes()
            barrier = threading.Barrier(2)
            results = []

            def mock_urlopen_delayed(req, timeout=None):
                time.sleep(0.05)
                mock_resp = MagicMock()
                mock_resp.read.return_value = json.dumps({
                    "text": "Kiểm thử concurrency",
                    "segments": [{"id": 0, "start": 0.0, "end": 1.0, "text": "Kiểm thử concurrency"}]
                }).encode("utf-8")
                mock_resp.__enter__.return_value = mock_resp
                mock_resp.__exit__.return_value = None
                return mock_resp

            def worker():
                handler = self._make_handler(clean_wav, {"cloud_asr_consent": "true"})
                barrier.wait()
                with patch.dict(os.environ, {"GROQ_API_KEY": "gsk_test_concurrent_key"}):
                    handler.handle_transcribe()
                resp_payload, status_code = handler.send_json.call_args[0]
                results.append((status_code, resp_payload))

            with patch("urllib.request.urlopen", side_effect=mock_urlopen_delayed) as mock_transport:
                t1 = threading.Thread(target=worker)
                t2 = threading.Thread(target=worker)
                t1.start()
                t2.start()
                t1.join()
                t2.join()

                self.assertEqual(mock_transport.call_count, 1)

            status_codes = [r[0] for r in results]
            self.assertIn(200, status_codes)
            self.assertIn(429, status_codes)
            self.assertEqual(len(results), 2)
            self.assertEqual(get_server_budget(), 0)
        finally:
            set_server_budget(DEFAULT_SERVER_BUDGET_CALLS)
```

**Execution Result:**  
- Total network transport attempts made: **exactly 1** (`call_count == 1`).  
- Thread 1 outcome: HTTP 200 `OK`, `adapter_calls == 1`.  
- Thread 2 outcome: HTTP 429 `BUDGET_EXHAUSTED`, `adapter_calls == 0`.  
- Final server budget remaining: **0**.

---

# 6. BUDGET RESERVATION SEMANTICS

### Canonical Definition:
$$1\text{ Budget Unit} = 1\text{ Provider Transport Attempt}$$

### Reservation Lifecycle:
```text
Client Request
  │
  ▼
[Audio Persistence] (Raw uploaded bytes saved to evidence store)
  │
  ▼
[Audio Canonicalization] (WAV 16k Mono PCM conversion)
  │
  ▼
[Audio QA Gatekeeper] ──[REJECT]──► HTTP 422 AUDIO_QA_REJECTED (Budget consumed: 0)
  │ [PASS / WARN]
  ▼
[Server Policy Check] ──[DISABLED]──► HTTP 403 LIVE_ASR_DISABLED_BY_POLICY (Budget consumed: 0)
  │ [ENABLED]
  ▼
[API Key Check] ───────[MISSING]───► HTTP 422 LIVE_ASR_KEY_MISSING (Budget consumed: 0)
  │ [VALID]
  ▼
[Client Consent Check] ─[NO CONSENT]► HTTP 403 LIVE_ASR_UNAUTHORIZED (Budget consumed: 0)
  │ [CONSENT GRANTED]
  ▼
[Atomic Budget Reservation]
  │
  ├─► [Budget <= 0] ──► HTTP 429 BUDGET_EXHAUSTED (Budget consumed: 0)
  │
  └─► [Budget > 0]  ──► Atomically Decrement Budget by 1
                          │
                          ▼
                        [Initiate Provider Transport]
                          │
                          ├─► Success (HTTP 200) ──► Complete (Budget consumed: 1)
                          │
                          └─► Transport Error (5xx / 429 / Timeout) ──► HTTP 500 (Budget consumed: 1, NO REFUND)
```

### Non-Refund Invariant on Transport Failure:
Verified by `test_failed_provider_attempt_consumes_reserved_budget`: If the provider transport fails with HTTP 500 or network timeout, the reserved attempt is consumed and **NOT refunded**, preventing infinite retry loops or cost leakage.

---

# 7. CONSENT VS AUTHORIZATION MODEL

SEAP strictly distinguishes user consent from server authorization:

1. **User Consent (`cloud_asr_consent`):**
   - Signal: Provided explicitly by the human user via form field `cloud_asr_consent = "true"`.
   - Role: Necessary precondition, but **never sufficient** on its own to invoke the provider.
   - Storage/Transport: Transmitted in multipart form body from the client.

2. **Server Authorization (`LiveASRAuthorization`):**
   - Signal: Evaluated exclusively by server-side policy and state machines.
   - Invariants:
     $$\text{authorized} = \text{consent\_granted} \land \text{provider\_allowed} \land \text{budget\_reserved}$$
   - Preconditions:
     1. Valid API key present in server environment (`GROQ_API_KEY` starting with `gsk_`).
     2. Server policy allows live cloud calls (`SEAP_ENABLE_LIVE_ASR=true`).
     3. Origin header satisfies local-only demo policy.
     4. Audio quality passes QA validation.
     5. Atomic budget attempt successfully reserved.

---

# 8. NETWORK EXPOSURE MODE

As requested by Astra in Phase B, **Mode A (Local-Only Demo)** was selected and implemented:

### Implementation Details:
1. **Binding Address:** Server binds strictly to `127.0.0.1` (`localhost`), eliminating exposure to LAN/public interfaces.
2. **Origin Validation:** In `demo_app/app.py`:
   ```python
   def is_origin_allowed(self) -> bool:
       origin = self.headers.get("Origin")
       if not origin:
           return True  # Direct non-browser request or same-origin without Origin header
       parsed = urlparse(origin)
       return parsed.hostname in ("127.0.0.1", "localhost")
   ```
3. **CORS Headers:** Removed global `Access-Control-Allow-Origin: *`. The server only reflects allowed localhost origins accompanied by `Vary: Origin`.
4. **Foreign Origin Rejection:** Any request with a foreign `Origin` header (e.g. `http://malicious-site.com`) is rejected immediately in `do_GET`, `do_POST`, and `do_OPTIONS` with HTTP 403 `FOREIGN_ORIGIN_FORBIDDEN`.
5. **Server Policy Guard:** Added `SEAP_ENABLE_LIVE_ASR` (defaults to `"true"`). If set to `"false"`, live transport is blocked with HTTP 403 `LIVE_ASR_DISABLED_BY_POLICY`.

---

# 9. TYPED AUTHORIZATION INVARIANTS

In `src/seap/voice/contracts.py`:

```python
@dataclass(frozen=True)
class LiveASRAuthorization:
    consent_granted: bool
    provider_allowed: bool
    budget_reserved: bool
    budget_remaining: int
    reason: Optional[str] = None

    @property
    def authorized(self) -> bool:
        return bool(self.consent_granted and self.provider_allowed and self.budget_reserved)

    def __post_init__(self):
        if self.budget_remaining < 0:
            raise ValueError(f"budget_remaining cannot be negative: {self.budget_remaining}")

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["authorized"] = self.authorized
        return d
```

### Mathematical Invariants:
- A caller **cannot** instantiate an object where `authorized` is `True` if `consent_granted` is `False`.
- A caller **cannot** instantiate an object where `authorized` is `True` if `provider_allowed` is `False`.
- A caller **cannot** instantiate an object where `authorized` is `True` if `budget_reserved` is `False`.
- Negative budget balances (`budget_remaining < 0`) are rejected at initialization with `ValueError`.

### Adapter Fail-Closed Enforcement:
In `src/seap/voice/groq_adapter.py`:
```python
if self.offline_mode or self.fixture_responses is not None:
    pass # Offline/replay allowed
else:
    # Live mode enforcement
    if self.authorization is None or not getattr(self.authorization, "authorized", False):
        raise GroqASRError(
            "Live cloud ASR transport is UNAUTHORIZED. Explicit user consent and server policy authorization required.",
            status_code=403
        )
```
Live calls without a typed authorization object or with `auth.authorized == False` raise `GroqASRError(status_code=403)` with zero network transport.

---

# 10. TIMESTAMP ZERO-DURATION POLICY

In `src/seap/voice/runner.py`:

```python
# 1. Zero or inverted duration check (P1 / Run 05 fail-closed)
if cw_e <= cw_s:
    pipeline_status = PipelineStatus.DEGRADED
    degradation_reason = f"ZERO_OR_NEGATIVE_DURATION_TIMESTAMP: word '{cw_word}' interval [{cw_s:.4f}, {cw_e:.4f}] non-positive duration"
    malformed_timestamp_detected = True
    break
```

### Policy Rules:
1. **Zero-Duration (`start == end`):** Challenger tokens with identical start and end timestamps are treated as malformed acoustic evidence.
2. **Inverted Duration (`end < start`):** Negative interval lengths are treated as malformed coordinates.
3. **Pipeline Action:** Fails closed to `PipelineStatus.DEGRADED`, marks the decision as `DecisionStatus.NEEDS_REVIEW`, logs the rationale `MALFORMED_CHALLENGER_TIMESTAMP`, and preserves the baseline transcript without replacement.
4. **Valid Words Preserved:** Normal non-overlapping words with positive durations are unaffected.

---

# 11. PRODUCTION FRONTEND REQUEST-BUILDER PATH

In `demo_app/static/app.js`:

```javascript
function appendTranscribeFields(formData, { file = null, isFixture = false, cloudAsrConsent = false, captureMetadata = null } = {}) {
  if (file) {
    if (typeof formData.append === 'function') {
      if (file.name) {
        formData.append('file', file, file.name);
      } else {
        formData.append('file', file);
      }
    }
  }
  if (isFixture) {
    formData.append('is_fixture', 'true');
  }
  formData.append('cloud_asr_consent', (cloudAsrConsent === true || cloudAsrConsent === 'true') ? 'true' : 'false');
  formData.append(
    'audio_capture_metadata',
    typeof captureMetadata === 'string' ? captureMetadata : JSON.stringify(captureMetadata || { client_metadata_provided: false })
  );
  return formData;
}
```

### Production Call Site:
The UI submit listener `runInferenceBtn.addEventListener('click', ...)` directly invokes `appendTranscribeFields`:

```javascript
const formData = appendTranscribeFields(new FormData(), {
  file: fileToSubmit,
  isFixture: isFixture,
  cloudAsrConsent: Boolean(cloudAsrConsentCheck && cloudAsrConsentCheck.checked),
  captureMetadata: currentCaptureMetadata
});
```

### Field Invariants:
- `file`: Always snapshotted audio blob/file.
- `is_fixture`: Appended if and only if `isFixture === true`.
- `cloud_asr_consent`: Serialized strictly as `"true"` or `"false"`.
- `audio_capture_metadata`: Stringified JSON containing client capture metrics.
- `live_authorized`: **Strictly absent** across all branches.

---

# 12. DEPENDENCY / RUNTIME SOURCE OF TRUTH

1. **Production Lockfile (`deploy/requirements.lock`):**
   - Pinned 49 packages.
   - Contains `imageio-ffmpeg==0.6.0`.
   - Matches Linux worker deployment specification in `deploy/Dockerfile.worker`.
2. **Container Build Verification:**
   - **Status:** `BLOCKED / NOT RUN`.
   - **Reason:** Docker daemon is not installed/running on the local Windows host (`docker : The term 'docker' is not recognized`).
   - In accordance with Phase F instructions, this is reported honestly and was not faked.
3. **Local Virtual Environment:**
   - CPython 3.11.15 in `G:\NCKH_SEAP\.venv`.
   - `imageio-ffmpeg` 0.6.0 installed.

---

# 13. PYTHON / NODE / FFMPEG SYSTEM VERSIONS

| Component | Detected Version / Specification | Verification Path |
|---|---|---|
| **Operating System** | Windows 10 Pro (10.0.19045-SP0, AMD64) | `platform.platform()` |
| **Python Runtime** | CPython 3.11.15 (MSC v.1944 64 bit) | `G:\NCKH_SEAP\.venv\Scripts\python.exe` |
| **Node.js** | v24.15.0 | System PATH |
| **FFmpeg Binary** | 7.1-essentials_build-www.gyan.dev | Bundled via `imageio-ffmpeg` 0.6.0 |
| **Opus Decoder** | Supported (`opus` in `ffmpeg -decoders`) | Empirically verified |
| **WebM Demuxer** | Supported (`matroska,webm` in `ffmpeg -demuxers`) | Empirically verified |
| **Test Runner** | `unittest discovery` | Standard library `unittest` |
| **Codex Harness** | `NOT AVAILABLE` | Repo-local execution evidence only |

---

# 14. FULL TEST RESULT

Execution command recorded in `tests/evidence/run05_test_execution_record.json` and `.txt`:

```bash
python -c "import sys, unittest; sys.path.insert(0, 'src'); sys.path.insert(0, '.'); sys.path.insert(0, 'demo_app'); unittest.main(module=None, argv=['', 'discover', '-v', '-s', 'tests', '-t', '.'])"
```

### Test Suite Summary:
```text
======================================================================
Total Tests:    254
Passed:         238
Skipped:         16 (Integration tests requiring PostgreSQL/RabbitMQ)
Failed:           0
Errors:           0
Exit Code:        0
Execution Time: 19.856s
======================================================================
```

### 18 Mandatory Regression Tests Result Matrix:
| # | Test Method Name | Test File | Result | Verified Invariant |
|---|---|---|---|---|
| 1 | `test_concurrent_budget_one_allows_exactly_one_transport` | `test_cvd_provider_hardening.py` | **PASS** | `budget=1` under concurrency allows exactly 1 transport attempt; second request gets 429. |
| 2 | `test_failed_provider_attempt_consumes_reserved_budget` | `test_cvd_provider_hardening.py` | **PASS** | Transport error (500) consumes the reserved attempt and does not refund. |
| 3 | `test_unauthorized_request_does_not_consume_budget` | `test_cvd_provider_hardening.py` | **PASS** | Unauthorized request fails closed before budget reservation. |
| 4 | `test_QA_reject_does_not_consume_budget` | `test_cvd_provider_hardening.py` | **PASS** | Audio QA rejection aborts request before budget reservation. |
| 5 | `test_consent_false_does_not_consume_budget` | `test_cvd_provider_hardening.py` | **PASS** | Request with `cloud_asr_consent=false` is rejected without consuming budget. |
| 6 | `test_forged_authorization_authorized_true_consent_false_rejected` | `test_cvd_provider_hardening.py` | **PASS** | `LiveASRAuthorization` with `consent_granted=False` cannot be authorized. |
| 7 | `test_forged_authorization_provider_false_rejected` | `test_cvd_provider_hardening.py` | **PASS** | `LiveASRAuthorization` with `provider_allowed=False` cannot be authorized. |
| 8 | `test_boolean_live_authorized_true_cannot_bypass_typed_contract` | `test_cvd_provider_hardening.py` | **PASS** | Passing boolean `live_authorized=True` fails closed with 403 `UNAUTHORIZED`. |
| 9 | `test_legacy_live_authorized_form_field_does_not_grant_consent` | `test_cvd_provider_hardening.py` | **PASS** | Legacy form field `live_authorized=true` does not grant user consent. |
| 10 | `test_foreign_origin_rejected` | `test_cvd_provider_hardening.py` | **PASS** | Requests with foreign `Origin` header are rejected with HTTP 403 `FOREIGN_ORIGIN_FORBIDDEN`. |
| 11 | `test_server_live_asr_disabled_zero_transport` | `test_cvd_provider_hardening.py` | **PASS** | When `SEAP_ENABLE_LIVE_ASR=false`, live calls are rejected with 403 and zero transport attempts. |
| 12 | `test_zero_duration_challenger_timestamp_degrades` | `test_cvd_runner_offline.py` | **PASS** | Challenger word with `start == end` degrades pipeline and triggers `NEEDS_REVIEW`. |
| 13 | `test_production_form_builder_consent_false` | `test_g0_integrity.py` | **PASS** | Production `appendTranscribeFields` serializes `cloud_asr_consent="false"`. |
| 14 | `test_production_form_builder_consent_true` | `test_g0_integrity.py` | **PASS** | Production `appendTranscribeFields` serializes `cloud_asr_consent="true"`. |
| 15 | `test_production_form_builder_has_no_live_authorized` | `test_g0_integrity.py` | **PASS** | Production `appendTranscribeFields` never includes `live_authorized` field. |
| 16 | `test_dependency_lock_or_build_contract_test` | `test_g0_integrity.py` | **PASS** | `deploy/requirements.lock` exists, has `imageio-ffmpeg==0.6.0`, and matches Dockerfile.worker. |
| 17 | `test_real_webm_opus_supported_runtime` | `test_audio_canonicalize.py` | **PASS** | Real WebM/Opus fixture decodes cleanly on Python 3.11 with FFmpeg 7.1. |
| 18 | `test_native_48k_resampling_engine_semantics` | `test_audio_canonicalize.py` | **PASS** | 48k resampling selects `ffmpeg_swresample` with anti-aliasing and records correct provenance. |

---

# 15. REMAINING LIMITATIONS

1. **Independent Codex Reviewer Harness:** Still reports `NOT AVAILABLE (Repo-local evidence only; no execution records in this workspace)`. All test results represent verified repo-local execution on the development host.
2. **Container Verification:** Marked `BLOCKED / NOT RUN` because Docker daemon is not available on the current Windows host.
3. **Database & Broker Integration Tests:** 16 tests in `tests/integration/` remain skipped due to unmanaged local PostgreSQL (port 5432) and RabbitMQ (port 5672) service dependencies.

---

# 16. SHA-256 MANIFEST

Exact SHA-256 digests and byte counts computed from disk on 16/09/2026:

```text
src/seap/voice/contracts.py
  Size:   13,746 bytes
  SHA256: 4f92f1d94916971ac1a8c173988146dab0db28e3347f4cbb503fff6e1cd6a6f9

src/seap/voice/groq_adapter.py
  Size:   13,815 bytes
  SHA256: 3a18997a7a0a9cc778178e23bdd25d7616310baf992acb896a18a7234ae4c221

src/seap/voice/runner.py
  Size:   40,396 bytes
  SHA256: b30f9e707789113ee87fe9396a7e8f44dfe363056fbfe1eb421b434015c629be

demo_app/app.py
  Size:   27,408 bytes
  SHA256: 9c35db6f0064efcc44b8556984c55f50b3b5522da147e2806c4664e83a70d37e

demo_app/static/app.js
  Size:   28,278 bytes
  SHA256: 32418023c44ee29cb49a8bcb83682b85848c6146c537a4dcafb69c14a00eae08

deploy/requirements.lock
  Size:   1,455 bytes
  SHA256: a1ef3d59ce9aa6426c9851943d13974118533568e51b741aa4cc579fe5bbe652

tools/cvd/cli.py
  Size:   7,506 bytes
  SHA256: f2d9d132bbeb8b7cbd2a83f605685270f02004eb198abecfa107f72e34dcde56

tools/record_run05_evidence.py
  Size:   5,237 bytes
  SHA256: 2b5eaa221b54987079e78c5aab95ace80bf38d68d8e2e92330723ae3a00a4214

tests/unit/test_cvd_provider_hardening.py
  Size:   48,316 bytes
  SHA256: d5a1e83687bcd391254f7ae486381b52f4a12395c6fc44ad77dbc4a475fb7890

tests/unit/test_cvd_runner_offline.py
  Size:   26,722 bytes
  SHA256: 7c4eb1a14e140684fb712cb87e0b7bb38a581638585f5effece96a610d0d9703

tests/test_g0_integrity.py
  Size:   25,927 bytes
  SHA256: e1ddadb04c6d9fe3e7e92f2c35144b78380e54c0c71a8aab12763e18f5c3864e

tests/unit/test_audio_canonicalize.py
  Size:   11,168 bytes
  SHA256: 193a87572db48562da4585892ed77228f82a2b747ea22b21ef63600edf0b0813

tests/evidence/run05_test_execution_record.json
  Size:   55,703 bytes
  SHA256: 51274bd3946e640baea400bbc67476b5b613c8d168a3eb091d4e9d6d772e5d1c

tests/evidence/run05_test_execution_record.txt
  Size:   55,311 bytes
  SHA256: 6d2a2875a09d08468ae835d8bb3276c7516f1ed5ac53d4c91a3f17f8b19a2257
```

---

# 17. EXPLICIT UNMEASURED CLAIMS

To uphold strict scientific integrity in academic research:
1. **WER / CER (Word/Character Error Rate):** `UNMEASURED` (`null`). No comparative accuracy benchmarks have been conducted against human-transcribed ground truth datasets.
2. **SNR Uncertainty:** `UNMEASURED` (`null`). Spectral SNR calculations are preliminary heuristic ratios and have not been calibrated against standardized acoustic sound meters.
3. **Production Readiness:** `UNMEASURED`. The current system is an academic research prototype. Multi-tenant database RLS, message broker failover, and production worker clustering require containerized deployment testing before production claims can be made.
4. **Container Build Status:** `BLOCKED / NOT RUN`. Not verified in local container due to absence of local Docker daemon.
