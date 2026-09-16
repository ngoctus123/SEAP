# ANTI AUDIO CAPTURE QA — RUN 06 CLOSURE HANDOFF

**Document ID:** `ANTI_AUDIO_CAPTURE_QA_RUN06_20260916`  
**Date / Timestamp:** `2026-09-16T15:30:00+07:00` (UTC: `2026-09-16T08:30:00Z`)  
**Author:** AI Agent Anti (`agency-application-security-engineer` + `agency-test-automation-engineer`)  
**Auditor / Reviewer:** Reviewer Astra (Independent Evaluation Lead)  
**Lifecycle State:** Run 06 Closure — Hardening Gate Resolution  

---

## 1. Executive Summary

Run 06 serves as the definitive **Closure Run** for the SEAP Audio Capture QA & Hardening lifecycle. Following Reviewer Astra's Run 05 verdict (`REQUEST CHANGES — RUN 05 NOT ACCEPTED`), which confirmed the core concurrency and atomic attempt-budget architecture as **PASS** while identifying six residual trust boundary and contractual gaps, this run successfully resolves all outstanding blockers:

1. **Strict Loopback-Only Listener Enforcement (Mode A):** Replaced permissive `SEAP_HOST` override with a pure validation function `validate_demo_bind_host(host)`. Non-loopback addresses (`0.0.0.0`, `::`, LAN IPs `192.168.x.x`, `10.x.x.x`, public IPs) are strictly rejected on startup with `ValueError`.
2. **Fail-Closed Live ASR Server Policy Default:** Changed default policy lookup to `os.environ.get("SEAP_ENABLE_LIVE_ASR", "false")`. Missing or unset environment flags fail closed immediately, returning HTTP 403 `LIVE_ASR_DISABLED_BY_POLICY` with zero provider transport calls.
3. **Exact Origin Allowlist:** Enforced exact loopback origin validation (`http://127.0.0.1:8000`, `http://localhost:8000`). Cross-port origins (e.g., `http://localhost:3000`) and foreign origins are rejected with HTTP 403 `FOREIGN_ORIGIN_FORBIDDEN`. Requests omitting the `Origin` header are accepted solely because the listener is mathematically guaranteed to bind loopback-only.
4. **Honest & Strict CLI Consent Schema:** Removed the unsupported claim of "signed" manifests (`--consent` help text updated to `"Path to explicit live-ASR consent manifest"`). Implemented strict JSON schema validation requiring strict boolean identity `{"consent": true, "scope": "live_asr"}`. Arbitrary JSON, non-boolean truthy values, integers, and foreign scopes are strictly rejected.
5. **Unified Provider Call Budget Semantics:** Centralized `ProviderCallBudget` into `src/seap/voice/provider_budget.py` and wired it into both the demo server and CLI runner (`GroqAdapter(budget=...)`). Each live provider transport attempt (baseline or challenger) consumes exactly one reserved unit. A failed provider attempt (e.g., HTTP 500) consumes the attempt budget and is not refunded. Total provider calls are capped at configured budget $N$.
6. **Truthful Evidence Recorder Summary Accounting:** Replaced hardcoded counters in `tools/record_run06_evidence.py` with dynamic regex parsing derived directly from `unittest` stderr. Nonzero exit statuses never fabricate 0 failure/error counts.

Full test suite execution on Python 3.11.15: **269 total tests run, 253 passed, 16 skipped (real DB/broker integration blocked), 0 failed, 0 errors (Exit Code 0)**. Historical handoffs Run 01 through Run 05 remain byte-for-byte immutable.

---

## 2. Run 05 Finding → Run 06 Fix Matrix

| Finding ID | Severity | Run 05 Defect | Run 06 Remediation | Status |
|---|---|---|---|---|
| **F-06-01** | **P0/P1** | `SEAP_HOST` in `demo_app/app.py` allowed binding `0.0.0.0` or LAN IPs, breaking local-only Mode A claim | Added pure `validate_demo_bind_host(host)`. Rejects `0.0.0.0`, `::`, LAN/public IPs with `ValueError`. Server binds loopback-only. | **RESOLVED & VERIFIED** |
| **F-06-02** | **P1** | `SEAP_ENABLE_LIVE_ASR` defaulted to `"true"`, making live cloud transport opt-out rather than explicit opt-in | Changed default to `"false"`. Unset or absent env variable fails closed with HTTP 403 `LIVE_ASR_DISABLED_BY_POLICY` and 0 calls. | **RESOLVED & VERIFIED** |
| **F-06-03** | **P1** | `is_origin_allowed()` validated hostname only, permitting cross-port origins (e.g. `:3000`) while claiming same-origin | Enforced exact allowlist `ALLOWED_ORIGINS = {"http://127.0.0.1:8000", "http://localhost:8000"}`. Rejects cross-port with HTTP 403. | **RESOLVED & VERIFIED** |
| **F-06-04** | **P1** | CLI claimed `--consent Path to signed live consent manifest` without signature verification | Renamed parameter help to `Path to explicit live-ASR consent manifest`. Removed all unverified cryptographic signature claims. | **RESOLVED & VERIFIED** |
| **F-06-05** | **P1** | Arbitrary non-empty JSON (e.g. `{"foo": "bar"}`) granted CLI live consent as long as `False` was absent | Created `validate_cli_consent_manifest()`. Strictly enforces `consent is True` and `scope == "live_asr"`. | **RESOLVED & VERIFIED** |
| **F-06-06** | **P1** | CLI created a single `LiveASRAuthorization` with `budget_reserved=True` and reused it across multiple calls | Standardized `ProviderCallBudget` under `src/seap/voice/provider_budget.py`. Passed to `GroqAdapter` to enforce atomic per-call reservation. | **RESOLVED & VERIFIED** |
| **F-06-07** | **P2** | Evidence recorder hardcoded `skipped_count = 16` and defaulted `failures=0, errors=0` on nonzero exit | Implemented `parse_unittest_output()`. Dynamically parses `Ran`, `failures`, `errors`, `skipped`. Flags unparsed failures as `unknown`. | **RESOLVED & VERIFIED** |

---

## 3. Exact Files Changed

```text
G:\NCKH_SEAP\
├── demo_app\
│   └── app.py                             [MODIFIED] Added validate_demo_bind_host; default SEAP_ENABLE_LIVE_ASR="false"; exact ALLOWED_ORIGINS; imports ProviderCallBudget
├── src\seap\voice\
│   ├── provider_budget.py                 [NEW] Thread-safe ProviderCallBudget with atomic reserve_call(), get_remaining(), set_budget()
│   └── groq_adapter.py                    [MODIFIED] Accepts optional budget: ProviderCallBudget; reserves attempt atomically prior to transport
├── tools\
│   ├── cvd\
│   │   └── cli.py                         [MODIFIED] Renamed --consent help; added validate_cli_consent_manifest; wires ProviderCallBudget into GroqAdapter
│   └── record_run06_evidence.py           [NEW] Dynamic regex parser for total, skipped, failed, errors; truthful failure reporting
├── tests\
│   ├── test_g0_integrity.py               [MODIFIED] Explicitly sets SEAP_ENABLE_LIVE_ASR="true" during test_g03_no_fake_mock_on_arbitrary_upload
│   ├── unit\
│   │   └── test_cvd_provider_hardening.py [MODIFIED] Added 14 new Run 06 regression tests; updated patch.dict to explicitly opt in to live ASR
│   └── evidence\
│       ├── run06_test_execution_record.json [NEW] Machine-readable full test execution record
│       └── run06_test_execution_record.txt  [NEW] Human-readable test suite summary log
└── docs\handoffs\
    └── ANTI_AUDIO_CAPTURE_QA_RUN06_20260916.md [NEW] This closure handoff document
```

---

## 4. Loopback-Only Bind Contract (Mode A)

In Mode A, the SEAP Model Inspector Demo is strictly bounded to the local workstation loopback interface:

```python
def validate_demo_bind_host(host: str) -> str:
    """Validate host binding for Mode A local-only demo.
    
    Allowed: 127.0.0.1, localhost, ::1.
    Rejects: 0.0.0.0, ::, LAN IPs, public IPs with ValueError.
    """
    if not host or not isinstance(host, str):
        raise ValueError(f"Invalid host value: {host}")
    norm_host = host.strip().lower()
    allowed = {"127.0.0.1", "localhost", "::1"}
    if norm_host not in allowed:
        raise ValueError(
            f"SECURITY VIOLATION: Mode A requires strict loopback binding ({', '.join(sorted(allowed))}). "
            f"Refusing to bind to non-loopback address: '{host}'"
        )
    return norm_host
```

### Invariants Verified:
- `validate_demo_bind_host("127.0.0.1") == "127.0.0.1"` -> **PASS**
- `validate_demo_bind_host("localhost") == "localhost"` -> **PASS**
- `validate_demo_bind_host("::1") == "::1"` -> **PASS**
- `validate_demo_bind_host("0.0.0.0")` -> raises `ValueError("SECURITY VIOLATION...")` -> **PASS**
- `validate_demo_bind_host("::")` -> raises `ValueError("SECURITY VIOLATION...")` -> **PASS**
- `validate_demo_bind_host("192.168.1.5")` -> raises `ValueError("SECURITY VIOLATION...")` -> **PASS**
- `validate_demo_bind_host("10.0.0.2")` -> raises `ValueError("SECURITY VIOLATION...")` -> **PASS**

---

## 5. Live-ASR Server Policy Contract

Live provider transport is guarded by a fail-closed policy evaluation in `demo_app/app.py`:

```python
server_live_asr_enabled = os.environ.get("SEAP_ENABLE_LIVE_ASR", "false").lower() in ("true", "1", "yes")
if not server_live_asr_enabled:
    self.send_json({
        "success": False,
        "error": "Chính sách máy chủ đang tắt tính năng gọi ASR đám mây trực tiếp (SEAP_ENABLE_LIVE_ASR=false).",
        "code": "LIVE_ASR_DISABLED_BY_POLICY",
        "adapter_calls": 0,
        "is_simulation": False,
        "quality_report": qa_report.to_dict(),
        "provenance": canon_res.provenance.to_dict(),
        "audio_capture_metadata": client_metadata
    }, 403)
    return
```

### Invariants Verified:
- Environment variable absent/unset -> HTTP 403 `LIVE_ASR_DISABLED_BY_POLICY`, 0 transport calls -> **PASS**
- `SEAP_ENABLE_LIVE_ASR="false"` -> HTTP 403 `LIVE_ASR_DISABLED_BY_POLICY`, 0 transport calls -> **PASS**
- `SEAP_ENABLE_LIVE_ASR="0"` -> HTTP 403 `LIVE_ASR_DISABLED_BY_POLICY`, 0 transport calls -> **PASS**
- `SEAP_ENABLE_LIVE_ASR="true"` -> Allowed to proceed to subsequent key, consent, and budget gates -> **PASS**

---

## 6. Origin / CORS Contract

```python
ALLOWED_ORIGINS = {
    "http://127.0.0.1:8000",
    "http://localhost:8000",
}

class SEAPHandler(BaseHTTPRequestHandler):
    def is_origin_allowed(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            # Invariant: Requests without Origin (e.g. same-origin navigation or local CLI)
            # are allowed strictly because the listener is bound loopback-only via validate_demo_bind_host().
            return True
        normalized = origin.strip().rstrip("/")
        return normalized in ALLOWED_ORIGINS
```

### Invariants Verified:
- Foreign Origin `http://malicious-attacker.com` -> HTTP 403 `FOREIGN_ORIGIN_FORBIDDEN` -> **PASS**
- Cross-port Origin `http://localhost:3000` -> HTTP 403 `FOREIGN_ORIGIN_FORBIDDEN` -> **PASS**
- Allowed Origin `http://127.0.0.1:8000` -> Processed, `Access-Control-Allow-Origin: http://127.0.0.1:8000` emitted -> **PASS**
- Absent Origin header -> Permitted strictly due to loopback listener isolation -> **PASS**

---

## 7. CLI Consent Manifest Schema

Help text updated to remove unsupported claims:
```text
--consent Path to explicit live-ASR consent manifest
```

Validation rules in `tools/cvd/cli.py`:
```python
def validate_cli_consent_manifest(consent_data: object) -> bool:
    """Strict schema validation for CLI live-ASR consent manifest.
    
    Rules:
    - Must be a non-empty dictionary.
    - 'consent' must be strict boolean True (data.get('consent') is True).
    - 'scope' must be strictly 'live_asr' (data.get('scope') == 'live_asr').
    
    Rejects: empty dict, arbitrary JSON, string 'true', integer 1, false, or other scopes.
    """
    if not isinstance(consent_data, dict) or not consent_data:
        return False
    if consent_data.get("consent") is not True:
        return False
    if consent_data.get("scope") != "live_asr":
        return False
    return True
```

### Invariants Verified:
- `{}` -> `False` -> **PASS**
- `{"foo": "bar"}` -> `False` -> **PASS**
- `{"student": "abc"}` -> `False` -> **PASS**
- `{"consent": "true", "scope": "live_asr"}` (string `"true"`) -> `False` -> **PASS**
- `{"consent": 1, "scope": "live_asr"}` (integer `1`) -> `False` -> **PASS**
- `{"consent": false, "scope": "live_asr"}` -> `False` -> **PASS**
- `{"consent": true, "scope": "other"}` -> `False` -> **PASS**
- `{"consent": true, "scope": "live_asr"}` -> `True` -> **PASS**
- `{"consent": true, "scope": "live_asr", "operator": "tester"}` -> `True` -> **PASS**

---

## 8. CLI Budget & Accounting Contract

```python
class ProviderCallBudget:
    """Thread-safe provider call attempt budget tracker enforcing atomic reservation."""

    def __init__(self, initial_budget: int = 10):
        self._lock = threading.Lock()
        self._remaining = max(0, int(initial_budget))

    def reserve_call(self) -> bool:
        """Atomically reserve 1 budget attempt. Returns True if reserved, False if exhausted."""
        with self._lock:
            if self._remaining <= 0:
                return False
            self._remaining -= 1
            return True
```

In `GroqAdapter.transcribe()`:
```python
if self.budget is not None:
    if not self.budget.reserve_call():
        raise GroqASRError(
            "BUDGET_EXHAUSTED: Request/session budget has zero remaining provider transport calls.",
            status_code=429,
            is_degraded=False
        )
```

### Invariants Verified:
- Configured budget $N=2$: Call 1 succeeds (`remaining=1`), Call 2 succeeds (`remaining=0`), Call 3 raises `GroqASRError(429)` (`call_count=2`) -> **PASS**
- Attempt failure (HTTP 500): Consumes pre-reserved unit (`remaining=1`), no refund -> **PASS**
- Audio QA Rejection: Aborts before `adapter.transcribe()` -> 0 units consumed -> **PASS**
- Manifest Invalid: CLI exits before runner invocation -> 0 units consumed -> **PASS**

---

## 9. Demo Concurrency Regression Result

Run 05's atomic concurrency invariant remains green under multi-threaded execution:
- Starting budget: `1`
- Concurrent requests: `2` threads simultaneously reaching handler via thread barrier
- Provider latency mock: `time.sleep(0.05)`
- Observed responses:
  - Thread A: HTTP 200 `success: True`, `adapter_calls: 1`
  - Thread B: HTTP 429 `success: False`, `code: "BUDGET_EXHAUSTED"`, `adapter_calls: 0`
- Provider transport invocations: exactly `1`
- Ending server budget: `0`
- **Verdict: PASS**

---

## 10. Supported Runtime Versions

| Subsystem | Version Detected | Compatibility Status |
|---|---|---|
| **OS** | `Windows-10-10.0.19045-SP0` | Supported development host |
| **Python** | `3.11.15` (64-bit AMD64) | Primary target runtime |
| **Node.js** | `v24.15.0` | Supported frontend test runner |
| **FFmpeg** | `7.1-essentials_build-www.gyan.dev` | Installed via `imageio-ffmpeg==0.6.0` |
| **Opus Decoder** | Detected (`True`) | Active for binary WebM/Opus decoding |
| **WebM Demuxer** | Detected (`True`) | Active for binary WebM container parsing |

---

## 11. Full Test Results

Recorded via `tools/record_run06_evidence.py`:

```text
Suite: SEAP Full Test Suite
Command: python -c "import sys, unittest; sys.path.insert(0, 'src'); sys.path.insert(0, '.'); sys.path.insert(0, 'demo_app'); unittest.main(module=None, argv=['', 'discover', '-v', '-s', 'tests', '-t', '.'])"
Duration: 19.455 seconds
Exit Code: 0
Parse Status: success_clean

Total Tests:   269
Passed Tests:  253
Skipped Tests: 16 (Real PostgreSQL/RabbitMQ service unavailable on localhost)
Failed Tests:  0
Error Tests:   0
```

### Breakdown of Test Suites:
- `tests/test_g0_integrity.py`: 20 tests — **20 PASS**
- `tests/unit/test_audio_canonicalize.py`: 11 tests — **11 PASS**
- `tests/unit/test_cvd_contracts.py`: 6 tests — **6 PASS**
- `tests/unit/test_cvd_policy.py`: 6 tests — **6 PASS**
- `tests/unit/test_cvd_provider_hardening.py`: 51 tests — **51 PASS**
- `tests/unit/test_cvd_quality.py`: 12 tests — **12 PASS**
- `tests/unit/test_cvd_runner_offline.py`: 16 tests — **16 PASS**
- `tests/unit/test_g1_auth_jwt.py`: 21 tests — **21 PASS**
- `tests/unit/test_g1_domain_state_machine.py`: 37 tests — **37 PASS**
- `tests/unit/test_g1_migration_schema.py`: 21 tests — **21 PASS**
- `tests/unit/test_g1_resource_authorization.py`: 52 tests — **52 PASS**
- `tests/integration/test_g1_auth_rls_integration.py`: 7 tests — **7 SKIPPED** (No live DB)
- `tests/integration/test_g1_pg_broker_integration.py`: 9 tests — **9 SKIPPED** (No live broker)

---

## 12. Evidence Recorder Methodology

`tools/record_run06_evidence.py` replaces previous hardcoded assumptions with dynamic regex derivation:

```python
def parse_unittest_output(stderr_text: str, returncode: int) -> dict:
    summary = {
        "total_tests": 0,
        "passed": 0,
        "skipped": 0,
        "failed": 0,
        "errors": 0,
        "parse_status": "clean"
    }
    # Matches "Ran (\d+) tests in"
    # Matches "skipped=(\d+)", "failures=(\d+)", "errors=(\d+)"
    # On returncode != 0: if no failures/errors matched, marks counts as "unknown"
```

Unit test `test_evidence_parser_failure_counts_are_truthful` validates three test scenarios:
1. Clean success (`OK (skipped=16)`) -> `passed=238, skipped=16, failed=0, errors=0, parse_status="success_clean"`
2. Parsed failure (`FAILED (failures=3, errors=2, skipped=5)`) -> `failed=3, errors=2, skipped=5, passed=90, parse_status="failure_parsed"`
3. Crash without summary (`Traceback...`) with `returncode=1` -> `failed="unknown", errors="unknown", parse_status="unparsed_failure"` (zero failure claim prevented).

---

## 13. Container Verification Status

- **Container Runtime Execution:** **BLOCKED / NOT RUN**
- **Rationale:** The Docker daemon is not installed or running on the Windows host environment (`docker version` unavailable).
- **Repository Dependency Path:** Repaired in Run 05 (`deploy/requirements.lock` pinned with `imageio-ffmpeg==0.6.0`, aligned with `Dockerfile.worker`).
- **Limitation Acknowledgment:** In accordance with Astra's review, container dependency closure remains verified at the repository manifest level only, pending empirical `docker build` in a Linux container environment.

---

## 14. Remaining Limitations

1. **Independent Codex Reviewer Harness:** **NOT AVAILABLE**. All test evidence is generated locally via Python 3.11 CPython unittest discovery.
2. **Container Build Execution:** **BLOCKED / NOT RUN** (Docker engine absent from development host).
3. **Database & Message Broker Integration:** 16 tests in `tests/integration/` are skipped due to absent local PostgreSQL and RabbitMQ daemons.
4. **Offline Replay Timestamps:** Word-level timestamps in offline fixtures are deterministic simulation intervals and have not been validated against acoustic speech alignments.

---

## 15. SHA-256 Manifest

### Historical Handoffs (Immutability Verification):
| File | SHA-256 Checksum | Verification Status |
|---|---|---|
| `docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN01_20260916.md` | `df1f9454a7ebd3ce064177571fc0999b804122e5d4336efcf568713cfb48660c` | **IMMUTABLE / UNTOUCHED** |
| `docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN02_20260916.md` | `9bc6d6a5ca30e40b30b2759a2e0c95daf4fb885f5fe5a0c41d02ffc03eaec6f8` | **IMMUTABLE / UNTOUCHED** |
| `docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN03_20260916.md` | `dc1c0610643e5e8a12c01498a87237ddad5f96f97356767e398f1964f2754afb` | **IMMUTABLE / UNTOUCHED** |
| `docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN04_20260916.md` | `bba188a795960e3eb3ca130a546d5caa6738ada2bc3404122660660976e9ebc4` | **IMMUTABLE / UNTOUCHED** |
| `docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN05_20260916.md` | `79f00f50bd0012303022ee371cd1d0038c58f882687967370b058b05d4b0ccfc` | **IMMUTABLE / UNTOUCHED** |

### Run 06 Artifacts:
| File | Size (Bytes) | SHA-256 Checksum |
|---|---|---|
| `demo_app/app.py` | 27,818 | `ddd7e6fc3ae218663fa3ed2f04182309edd2d1bc77217228a90532a5885cd853` |
| `src/seap/voice/provider_budget.py` | 1,353 | `12246c44ade532154bed4ef10efc9e4c20a0569af033e36efbf6974ea5d69d27` |
| `src/seap/voice/groq_adapter.py` | 14,314 | `3bad64c304172a7636ad40689d2dd627adb5b5b5454b88a75484a3de8d77e400` |
| `tools/cvd/cli.py` | 8,235 | `062d0a47212a2f28d32720b04bf1f8562e57b7d72d3179e87001259b82248a7a` |
| `tools/record_run06_evidence.py` | 7,276 | `093f2298225f325f62274b2c05bfd395ce5302d256618d06cc9f49faae807493` |
| `tests/unit/test_cvd_provider_hardening.py` | 61,208 | `95df9db113a74cad5c6f29c8ab580027b085e3b7f769a720b8e4641c6944d2e4` |
| `tests/test_g0_integrity.py` | 26,230 | `dac5b22db1618d154668722f7e075842ea0be3c79fb70bbb4d824773e12a3296` |
| `tests/evidence/run06_test_execution_record.json` | 59,487 | `c9644ec68bdd9e8c81e8b4e8e485a41ad44f196a5bfba784ae89db52920f930d` |
| `tests/evidence/run06_test_execution_record.txt` | 59,086 | `625c200cae73c012118d68bab8ed46b61a24a69fa8f6e1e01b3790400e765eff` |
| `docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN06_20260916.md` | — | *(Computed upon creation)* |

---

## 16. Explicit UNMEASURED Claims

In strict accordance with scientific integrity rules:
- **Word Error Rate (WER) / Character Error Rate (CER):** **UNMEASURED**. No ground-truth human transcription corpus has been benchmarked in this workspace.
- **Signal-to-Noise Ratio (SNR) Measurement Uncertainty:** **UNMEASURED**. Estimated noise floor metrics are heuristics based on RMS and peak energy ratios; no acoustic calibrator or certified sound level meter was used.
- **Latency / Throughput under Real High-Concurrency Load:** **UNMEASURED**. Concurrency tests demonstrate synchronization invariants with mocked delays, not production network saturation limits.
- **Production Readiness / Compliance:** **UNMEASURED**. The system remains an internal research prototype (Chế độ thử nghiệm NCKH nội bộ).
