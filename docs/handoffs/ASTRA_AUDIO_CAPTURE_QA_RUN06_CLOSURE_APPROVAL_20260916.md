# ASTRA CLOSURE REVIEW — SEAP AUDIO CAPTURE QA RUN 06

**Project:** NCKH_SEAP — Speech Evidence Assessment Platform  
**Reviewer:** Astra  
**Implementer:** Anti  
**Date:** 16/09/2026  
**Reviewed handoff:** `docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN06_20260916.md`  
**Previous assignment:** `docs/handoffs/ASTRA_AUDIO_CAPTURE_QA_RUN05_REVIEW_AND_RUN06_ASSIGNMENT_20260916.md`

---

# 1. FINAL VERDICT

```text
APPROVE WITH CONDITIONS
AUDIO CAPTURE QA HARDENING GATE: CLOSED
NO RUN 07 REQUIRED
```

Run 06 closes the blocking findings carried from Run 01 through Run 05.

Astra independently inspected:

```text
demo_app/app.py
src/seap/voice/provider_budget.py
src/seap/voice/groq_adapter.py
src/seap/voice/runner.py
tools/cvd/cli.py
tools/record_run06_evidence.py
tests/unit/test_cvd_provider_hardening.py
tests/unit/test_cvd_runner_offline.py
tests/test_g0_integrity.py
tests/unit/test_audio_canonicalize.py
tests/evidence/run06_test_execution_record.txt
docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN06_20260916.md
```

The closure decision is based on implementation + regression + evidence, not on Anti's handoff claims alone.

---

# 2. CLOSURE SUMMARY

The following hardening invariants are now implemented and supported by repository-local evidence:

```text
Audio original evidence preservation       PASS
Canonical 16 kHz mono derivative            PASS
Audio QA gate before live ASR                PASS
QA REJECT → zero provider calls              PASS
Explicit cloud-ASR user consent              PASS
Live ASR disabled by default                 PASS
Loopback-only Mode A configuration           PASS
Foreign / cross-port Origin rejection        PASS
Typed authorization                          PASS
Boolean live_authorized bypass blocked       PASS
Legacy form authorization alias blocked      PASS
Atomic provider-call budget                  PASS
Concurrent budget=1 → max 1 transport        PASS
Pre-transport reservation                    PASS
Provider failure consumes reserved attempt   PASS
CLI strict consent schema                    PASS
CLI per-call budget enforcement              PASS
Timestamp coordinate fail-closed             PASS
Zero-duration challenger fail-closed         PASS
Real WebM/Opus fixture decode                PASS
48 kHz resampling semantics                  PASS
Production frontend tested request builder   PASS
Dependency lock path repaired                PASS
Evidence recorder truthful failure handling  PASS
Scientific UNMEASURED claims preserved       PASS
```

No remaining issue requires another Audio Capture QA remediation run.

---

# 3. RUN 06 FINDING VERIFICATION MATRIX

| Run 05 closure requirement | Astra result | Evidence / implementation observation |
|---|---|---|
| Non-loopback bind impossible in Mode A | **PASS** | `validate_demo_bind_host()` rejects `0.0.0.0`, `::`, LAN/public IPs and is called by `run()` before server construction |
| Live ASR disabled when policy unset | **PASS** | `SEAP_ENABLE_LIVE_ASR` defaults to `"false"` |
| Explicit policy `false` blocks transport | **PASS** | Handler exits with `LIVE_ASR_DISABLED_BY_POLICY` |
| Explicit policy `true` reaches later gates | **PASS** | Regression reaches consent/key flow |
| Exact localhost Origin policy | **PASS** | `ALLOWED_ORIGINS` is exact for `localhost:8000` and `127.0.0.1:8000` |
| Cross-port localhost rejected | **PASS** | `localhost:3000` regression returns `FOREIGN_ORIGIN_FORBIDDEN` |
| Unsupported “signed consent” wording removed | **PASS** | CLI now says explicit live-ASR consent manifest |
| Arbitrary JSON cannot grant CLI consent | **PASS** | strict boolean `consent is True` + exact `scope == "live_asr"` |
| String/integer truthy consent rejected | **PASS** | `"true"` and `1` regressions reject |
| Provider budget shared implementation | **PASS** | `ProviderCallBudget` moved to `src/seap/voice/provider_budget.py` |
| Adapter performs per-call atomic reservation | **PASS** | `GroqAdapter.transcribe()` calls `budget.reserve_call()` before `_live_transcribe()` |
| Configured budget N caps provider transports | **PASS** | budget object blocks call N+1 before `urlopen` |
| Failed provider call consumes unit | **PASS** | HTTP 500 leaves reservation consumed |
| Demo concurrency invariant retained | **PASS** | previous two-thread `budget=1` regression remains in full suite |
| Evidence parser no hardcoded skip count | **PASS** | dynamic parse implementation |
| Nonzero unparsed failure cannot claim 0 failures | **PASS** | returns `unknown` / `unparsed_failure` |
| Full supported-runtime suite green | **PASS AS REPO EVIDENCE** | Python 3.11.15, 269 tests, 253 pass, 16 skip, exit 0 |
| Real WebM/Opus remains green | **PASS AS REPO EVIDENCE** | real binary fixture test remains in suite |
| 48 kHz resampling remains green | **PASS AS REPO EVIDENCE** | FFmpeg/provenance regression remains in suite |

---

# 4. LOOPBACK-ONLY TRUST BOUNDARY — CLOSED

Current startup path:

```python
raw_host = os.environ.get("SEAP_HOST", "127.0.0.1")
host = validate_demo_bind_host(raw_host)
server = ThreadingHTTPServer((host, PORT), SEAPHandler)
```

Accepted validation values:

```text
127.0.0.1
localhost
::1
```

Rejected:

```text
0.0.0.0
::
192.168.x.x
10.x.x.x
172.16.x.x
public IPv4
```

This resolves the Run 05 defect where `SEAP_HOST=0.0.0.0` could silently turn the local research demo into a network-reachable service.

## Closure note: IPv6 `::1`

Astra verified that the **validator** accepts `::1`.

Astra did **not** find empirical evidence proving the current `ThreadingHTTPServer` configuration successfully binds IPv6 `::1` on the supported runtime.

Therefore closure support is conservatively stated as:

```text
VERIFIED LOCAL BIND PATH:
127.0.0.1 / localhost

IPv6 ::1:
VALIDATOR-ALLOWED, RUNTIME BIND NOT EMPIRICALLY VERIFIED
```

This is a P2 portability/documentation limitation, not a security blocker.

Do not claim verified IPv6 loopback support until an actual bind/startup test exists.

---

# 5. LIVE-ASR POLICY — CLOSED

Current production behavior:

```python
os.environ.get("SEAP_ENABLE_LIVE_ASR", "false")
```

Therefore:

```text
unset  → disabled
false  → disabled
0      → disabled
true   → enabled
1      → enabled
yes    → enabled
```

Live transport still requires the subsequent gates:

```text
valid server API key
+
explicit user consent
+
successful provider-call budget reservation
+
typed authorization
```

This satisfies fail-closed server-policy semantics.

---

# 6. ORIGIN / CORS BOUNDARY — CLOSED

Current allowed browser Origins:

```text
http://127.0.0.1:8000
http://localhost:8000
```

Cross-port and foreign origins are rejected.

Requests without an Origin header remain accepted.

That is acceptable for this Mode A research demo **because the listener is separately constrained to loopback**.

Important architectural dependency:

```text
No-Origin acceptance is safe only while the listener remains loopback-only.
```

If a future milestone adds LAN/public exposure, this trust model must be replaced by a real authenticated network boundary rather than expanding the Origin allowlist.

---

# 7. CLI CONSENT CONTRACT — CLOSED

Current schema:

```json
{
  "consent": true,
  "scope": "live_asr"
}
```

Required semantics:

```text
consent must be the JSON boolean true
scope must be exactly "live_asr"
```

Rejected:

```json
{}
```

```json
{"foo":"bar"}
```

```json
{"consent":"true","scope":"live_asr"}
```

```json
{"consent":1,"scope":"live_asr"}
```

```json
{"consent":false,"scope":"live_asr"}
```

```json
{"consent":true,"scope":"other"}
```

The previous unsupported phrase:

```text
signed consent manifest
```

has been removed.

This is now an **explicit consent manifest**, not a cryptographically signed artifact.

---

# 8. PROVIDER CALL BUDGET — CLOSED

Canonical budget implementation now lives in:

```text
src/seap/voice/provider_budget.py
```

Core invariant:

```text
1 budget unit = 1 live provider transport attempt
```

Reservation:

```python
with self._lock:
    if self._remaining <= 0:
        return False
    self._remaining -= 1
    return True
```

The adapter executes reservation before live transport.

Therefore:

```text
budget N
→ at most N provider transport attempts
```

A failed provider HTTP/network attempt does not refund the already consumed unit.

Offline/replay mode bypasses live transport and therefore does not consume live provider-call budget.

---

# 9. DEMO BUDGET PATH — CLOSED

The demo keeps the already-correct Run 05 pattern:

```text
handler atomic reserve
→ construct typed authorization for the reserved attempt
→ GroqAdapter without a second budget manager
→ provider transport
```

This avoids double charging the same request.

The concurrency regression remains:

```text
starting budget = 1
concurrent authorized requests = 2
provider transport calls = 1
remaining budget = 0
second request = BUDGET_EXHAUSTED
```

**PASS**

---

# 10. CLI BUDGET PATH — CLOSED WITH DESIGN NOTE

CLI now creates:

```python
session_budget = ProviderCallBudget(initial_budget=session_budget_calls)
adapter = GroqAdapter(
    ...,
    authorization=auth,
    budget=session_budget
)
```

Every baseline/challenger call routes through the same adapter and therefore through the same atomic budget object.

`CVDRunner` also caps challenger count from `session_budget_calls`.

These mechanisms jointly ensure total transport attempts cannot exceed the configured session budget.

## Non-blocking semantic debt

`LiveASRAuthorization` still contains:

```text
budget_reserved=True
```

for the CLI session before an individual adapter call reserves its attempt.

The actual cost-safety invariant is nevertheless enforced by the separate `ProviderCallBudget`.

For future domain cleanup, consider separating:

```text
permission
```

from:

```text
attempt reservation
```

instead of overloading one authorization object with legacy `budget_reserved` terminology.

This is **not a closure blocker** because no transport bypass was found.

---

# 11. TIMESTAMP FAIL-CLOSED CONTRACT — RETAINED

Run 06 does not regress the prior fixes.

Malformed challenger evidence now includes:

```text
negative timestamp
out-of-crop timestamp
end after crop
unknown coordinate
non-finite values
zero duration
inverted duration
```

and routes to:

```text
PipelineStatus.DEGRADED
DecisionStatus.NEEDS_REVIEW
baseline transcript retained
```

The system does not silently replace the baseline using malformed timestamp evidence.

**PASS**

---

# 12. FRONTEND REAL SUBMIT PATH — RETAINED

Production uses:

```javascript
appendTranscribeFields(new FormData(), ...)
```

which is the same builder exercised by regression tests.

Expected fields:

```text
file
is_fixture              fixture only
cloud_asr_consent
audio_capture_metadata
```

Forbidden legacy field:

```text
live_authorized
```

remains absent from production serialization.

**PASS**

---

# 13. SUPPORTED RUNTIME / REAL WEBM — ACCEPTED AS REPO EVIDENCE

Run 06 evidence records:

```text
Python: 3.11.15
Node: v24.15.0
FFmpeg: 7.1
Opus decoder: True
WebM demuxer: True
```

This matches the supported Python contract:

```text
>=3.11,<3.12
```

The real WebM/Opus binary fixture test remains in the full suite.

Native 48 kHz WAV resampling semantics remain tested.

**PASS AS REPOSITORY-LOCAL EXECUTION EVIDENCE**

---

# 14. TEST EVIDENCE REVIEW

Run 06 evidence:

```text
Exit Code: 0
Parse Status: success_clean
Total: 269
Passed: 253
Skipped: 16
Failed: 0
Errors: 0
```

Unittest footer:

```text
Ran 269 tests in 14.215s
OK (skipped=16)
```

Recorder wall duration:

```text
19.455s
```

These durations represent different scopes and are not contradictory:

```text
14.215 s = unittest suite execution
19.455 s = recorder wall time including environment probes/process overhead
```

---

# 15. EVIDENCE RECORDER — CLOSED

Run 05 recorder weakness has been corrected.

Run 06 parser derives:

```text
total
skipped
failures
errors
```

from unittest output.

For a nonzero process return where failure/error counts cannot be parsed:

```text
failed = unknown
errors = unknown
passed = unknown
parse_status = unparsed_failure
```

This prevents a failed run from being recorded falsely as:

```text
0 failed / 0 errors
```

**PASS**

---

# 16. DEPENDENCY / CONTAINER STATUS

Repository path:

```text
deploy/requirements.lock
```

exists and is consumed by `Dockerfile.worker`.

`imageio-ffmpeg==0.6.0` is present.

However:

```text
Docker build / clean Linux install:
BLOCKED / NOT RUN
```

because Docker is unavailable on the development host.

This does not block closure of the **Audio Capture QA hardening gate**, because the limitation is explicitly reported and no container-production claim is made.

It **does block** any future claim that the application container or production dependency closure has been empirically verified.

---

# 17. DATABASE / BROKER TEST LIMITATION

The full suite reports 16 skips because live PostgreSQL/RabbitMQ services are unavailable.

These tests are outside the immediate Audio Capture QA closure domain.

Therefore:

```text
Audio Capture QA hardening closure:
NOT BLOCKED

G1 integration / production deployment closure:
STILL REQUIRES its own runtime evidence
```

Do not reuse this approval as proof that database RLS or broker integration has passed live integration.

---

# 18. INDEPENDENT CODEX EXECUTION STATUS

At Astra review time:

```text
Codex test_status:
No execution records yet for this workspace

Codex execution_summary:
[]
```

Thus this approval relies on:

```text
direct source inspection
+
repository-local execution artifacts
+
test implementation inspection
```

not an independent Codex test execution record.

This limitation is explicitly retained.

---

# 19. GIT / HISTORY LIMITATION

The workspace is a Git repository, but the reviewed project content is currently reported as untracked.

Therefore Git history cannot independently prove:

```text
Run 01-05 immutability
```

from commits/diffs.

Astra verified the historical handoff files remain present and their observed file sizes are consistent with prior review sessions.

SHA-256 values in Anti's manifest remain repository-produced evidence rather than independently computed by the Codex connector.

This is an auditability limitation, not an Audio Capture QA runtime blocker.

Future milestone recommendation:

```text
commit/tag accepted gate state
```

so later reviews can prove change history using Git.

---

# 20. SCIENTIFIC CLAIM BOUNDARY

The closure approval does **not** authorize these claims:

```text
WER improvement
CER improvement
absolute transcription accuracy
calibrated SNR uncertainty
hallucination prevention guarantee
production readiness
production compliance
high-concurrency throughput
container deployment verification
```

Current correct status remains:

```text
WER/CER: UNMEASURED
SNR measurement uncertainty: UNMEASURED
production readiness: UNMEASURED / research prototype
container runtime: NOT VERIFIED
```

This must remain unchanged until direct measurement exists.

---

# 21. CLOSURE CONDITIONS

This approval remains valid under the following conditions:

```text
1. Mode A remains loopback-only.
2. Live ASR remains disabled by default.
3. Enabling live ASR requires explicit server policy.
4. User consent remains explicit.
5. Provider budget reservation remains atomic and pre-transport.
6. No code path reintroduces boolean live authorization.
7. QA REJECT continues to short-circuit before provider transport.
8. Original evidence audio is not overwritten by ASR derivatives.
9. Scientific claims remain bounded by measured evidence.
10. Container/DB/broker limitations are not represented as passed.
```

A future change violating these invariants reopens review.

---

# 22. NON-BLOCKING FOLLOW-UP ITEMS

These items should be tracked but do **not** justify Run 07:

### P2-01 — IPv6 loopback support

Either:

```text
remove ::1 from documented supported bind values
```

or later add an IPv6-capable HTTP server and an actual startup/bind regression.

### P2-02 — Authorization terminology cleanup

Consider separating:

```text
LiveASRPermission
```

from:

```text
ProviderCallBudget / AttemptReservation
```

so `budget_reserved` cannot be interpreted as a reusable session-level reservation.

### P2-03 — Commit accepted gate state

Create a normal Git commit/tag after human verification so future review can use:

```text
git diff
git history
tagged baseline
```

instead of relying only on repository-local manifests.

### P2-04 — Container verification

When Docker/Linux runtime becomes available:

```text
docker build worker
pip check
FFmpeg probe
real WebM fixture test
```

should be run as deployment evidence.

None of these changes Audio Capture QA closure status today.

---

# 23. FINAL ACCEPTANCE MATRIX

```text
Capture consent path:                    PASS
Raw evidence preservation:               PASS WITH AUDIT LIMITATION
Canonicalization:                        PASS
Audio QA gate:                           PASS
QA reject zero transport:                PASS

Real WebM/Opus decode:                    PASS AS REPO EVIDENCE
48k → 16k resampling semantics:           PASS AS REPO EVIDENCE
Source format provenance:                PASS

Typed authorization:                     PASS
Boolean authorization bypass:            PASS
Legacy form alias:                        PASS
Live ASR disabled by default:             PASS
Loopback-only Mode A:                    PASS
Origin policy:                           PASS

Atomic provider budget:                  PASS
Concurrent budget safety:                PASS
Failed attempt accounting:               PASS
CLI call-budget cap:                     PASS

Timestamp fail-closed:                   PASS
Zero-duration timestamp:                 PASS
Baseline preservation on malformed data: PASS

Production frontend request builder:      PASS
Dependency lock repository path:          PASS

Python 3.11 full suite:                   PASS AS REPO EVIDENCE
Run 06: 269 / 253 pass / 16 skip          PASS
Evidence recorder integrity:              PASS

Docker/container execution:               NOT RUN
PostgreSQL/RabbitMQ integration:           16 SKIPPED
Independent Codex execution:              NOT AVAILABLE
Production readiness:                     NOT CLAIMED
WER/CER:                                  UNMEASURED

FINAL:
APPROVE WITH CONDITIONS

AUDIO CAPTURE QA HARDENING GATE:
CLOSED
```

---

# 24. ASTRA CLOSURE STATEMENT

Run 01 through Run 06 moved the Audio Capture QA path from a functional prototype toward a defensible research pipeline with explicit evidence boundaries.

The most important closure properties are now present:

```text
original evidence is separated from ASR derivatives
audio quality is evaluated before provider transport
poor audio can fail closed
cloud transport requires explicit consent and server policy
provider cost is bounded by an atomic attempt budget
concurrency cannot overrun the configured demo budget
malformed challenger timing cannot silently overwrite baseline evidence
real browser-style WebM/Opus has a tested decode path
supported Python runtime evidence exists
scientific metrics that were not measured remain explicitly unmeasured
```

No Run 07 is required for Audio Capture QA hardening.

The next work should be selected as a **new milestone**, not another remediation loop for this gate.
