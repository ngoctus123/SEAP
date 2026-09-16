# ASTRA REVIEW — SEAP AUDIO CAPTURE QA RUN 05
## + RUN 06 CLOSURE ASSIGNMENT FOR ANTI

**Project:** NCKH_SEAP — Speech Evidence Assessment Platform  
**Reviewer:** Astra  
**Implementer:** Anti  
**Date:** 16/09/2026  
**Reviewed handoff:** `docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN05_20260916.md`  
**Previous assignment:** `docs/handoffs/ASTRA_AUDIO_CAPTURE_QA_RUN04_REVIEW_AND_RUN05_ASSIGNMENT_20260916.md`

---

# 1. FINAL DECISION

```text
REQUEST CHANGES
RUN 05 NOT ACCEPTED
```

Run 05 đã đóng được phần lớn blocker kỹ thuật của Run 04. Đặc biệt, Astra xác nhận trực tiếp từ implementation:

```text
Atomic provider-call budget              PASS
Concurrent budget=1 → exactly one call   PASS
Attempt budget reserved pre-transport    PASS
Failed provider attempt consumes budget  PASS
QA reject consumes zero budget           PASS
No-consent consumes zero budget           PASS
Derived authorization property           PASS
Boolean live_authorized cannot bypass    PASS
Legacy form alias no longer grants auth  PASS
Zero-duration timestamp fail-closed      PASS
Production frontend uses tested builder  PASS
requirements.lock now exists             PASS
Python 3.11 repo-local evidence           PASS
Real WebM/Opus repo-local evidence        PASS
Scientific claims remain bounded          PASS
```

Run 05 **không còn blocker ở Audio QA / WebM / resampling / concurrency budget**.

Tuy nhiên chưa thể APPROVE gate vì còn ba nhóm finding trực tiếp liên quan tới trust boundary và correctness of evidence:

```text
P0/P1  local-only network policy is not actually guaranteed
P1     live policy is opt-out instead of explicit opt-in
P1     CLI "signed consent manifest" is not signed or strictly validated
P1     CLI reuses one budget_reserved authorization across multiple transports
P2     evidence recorder hardcodes portions of summary accounting
```

---

# 2. REVIEW METHOD

Astra review theo chuỗi:

```text
Run 05 assignment
→ Run 05 handoff claims
→ production implementation
→ tests
→ repo-local execution evidence
→ trust boundary
→ live CLI path
→ dependency path
→ evidence generator
```

Current independent Codex harness status:

```text
test_status:
No execution records yet for this workspace

execution_summary:
[]
```

Therefore:

```text
REPO-LOCAL TEST EVIDENCE: PRESENT
INDEPENDENT CODEX EXECUTION: NOT AVAILABLE
```

Astra không coi việc Codex harness unavailable là lỗi của Anti, nhưng không được mô tả repo-local execution như independent reviewer execution.

---

# 3. RUN 05 VERDICT MATRIX

| Area | Verdict | Notes |
|---|---|---|
| Atomic `ProviderCallBudget` | **PASS** | `threading.Lock`, compare-and-reserve atomic |
| Budget reserve before transport | **PASS** | Reservation happens before `GroqAdapter.transcribe()` |
| Concurrent budget regression | **PASS** | `budget=1`, two threads, exactly one transport |
| Failed transport consumes reservation | **PASS** | 500 path leaves budget decremented |
| Unauthorized request budget invariant | **PASS** | zero consumption |
| QA reject budget invariant | **PASS** | zero consumption |
| Typed auth derived property | **PASS** | `authorized` cannot be passed by caller |
| Boolean authorization bypass | **PASS** | boolean `True` no longer authorizes live call |
| Legacy form alias | **PASS** | ignored, does not grant consent |
| Timestamp zero duration | **PASS** | explicit `cw_e <= cw_s` |
| Frontend shared request builder | **PASS** | production calls `appendTranscribeFields` |
| requirements.lock existence | **PASS** | Dockerfile path now resolves |
| Container execution | **BLOCKED / NOT RUN** | correctly disclosed |
| Python 3.11 local suite | **PASS AS REPO EVIDENCE** | 254 total / 238 pass / 16 skip |
| Local-only listener guarantee | **FAIL** | `SEAP_HOST` can override loopback |
| Explicit live-ASR enable policy | **FAIL** | default is currently `"true"` |
| Same-origin claim | **PARTIAL FAIL** | origin validation checks hostname only |
| CLI consent contract | **FAIL** | arbitrary non-empty JSON can grant consent |
| CLI “signed” manifest claim | **FAIL / UNSUPPORTED** | no signature verification |
| CLI per-attempt budget reservation | **PARTIAL FAIL** | one `budget_reserved=True` auth reused |
| Evidence summary parser | **PARTIAL FAIL** | skipped/fail/error accounting partly hardcoded |

---

# 4. CONFIRMED PASS — ATOMIC BUDGET

Run 05 fixed the most important Run 04 blocker correctly.

Actual implementation:

```python
class ProviderCallBudget:
    def __init__(self, initial_budget):
        self._lock = threading.Lock()
        self._remaining = int(initial_budget)

    def reserve_call(self):
        with self._lock:
            if self._remaining <= 0:
                return False
            self._remaining -= 1
            return True
```

Handler order:

```text
QA
→ server policy
→ API key
→ consent
→ atomic reserve
→ typed authorization
→ provider transport
```

This eliminates the previous check-then-decrement race.

## Concurrency evidence

Regression:

```text
budget = 1
two simultaneous requests
expected provider call_count = 1
one HTTP 200
one HTTP 429 BUDGET_EXHAUSTED
final budget = 0
```

The test implementation does exercise concurrent threads and a delayed mock transport.

**ASTRA VERDICT: PASS**

---

# 5. CONFIRMED PASS — ATTEMPT BUDGET SEMANTICS IN DEMO HANDLER

Run 05 also corrected the previous post-success decrement design.

Current path:

```text
reserve_server_budget()
→ budget decremented
→ call provider
```

Provider HTTP 500 test verifies:

```text
starting budget: 2
transport attempts: 1
ending budget: 1
```

No refund occurs after transport failure.

This matches:

```text
1 budget unit = 1 provider transport attempt
```

for the demo HTTP handler.

**ASTRA VERDICT: PASS**

---

# 6. P0/P1 BLOCKER — “LOCAL-ONLY MODE” IS NOT ACTUALLY ENFORCED

Run 05 handoff states:

```text
Server binds strictly to 127.0.0.1
```

Actual `run()`:

```python
host = os.environ.get("SEAP_HOST", "127.0.0.1")
server = ThreadingHTTPServer((host, PORT), SEAPHandler)
```

This means the process can be launched with:

```text
SEAP_HOST=0.0.0.0
```

or a LAN address.

Therefore the invariant:

```text
local-only
```

is configurable away without switching to an authenticated network mode.

This violates the Mode A closure requirement from Run 05 assignment:

```text
bind host = 127.0.0.1
same-origin only
```

## Why origin validation does not repair this

`is_origin_allowed()` currently does:

```python
origin = self.headers.get("Origin")
if not origin:
    return True
```

A non-browser HTTP client can omit `Origin`.

Therefore if someone runs:

```text
SEAP_HOST=0.0.0.0
```

a remote client may send:

```text
POST /api/transcribe
(no Origin header)
cloud_asr_consent=true
```

and origin filtering is bypassed by design.

Browser Origin controls are not a network authorization boundary for non-browser clients.

## Required fix

For Mode A, one of the following:

### Preferred

Remove external host override entirely:

```python
HOST = "127.0.0.1"
```

### Acceptable

Validate host and fail startup if non-loopback:

```text
127.0.0.1
::1
localhost
```

only.

Reject:

```text
0.0.0.0
::
192.168.x.x
10.x.x.x
public IP
```

with a clear startup error.

If Anti wants network mode later, that must be a separate explicit mode with authentication.

---

# 7. P1 BLOCKER — LIVE ASR POLICY IS NOT EXPLICIT OPT-IN

Run 05 assignment required an explicit server policy enabling cloud ASR.

Current code:

```python
server_live_asr_enabled = os.environ.get(
    "SEAP_ENABLE_LIVE_ASR",
    "true"
).lower() in ("true", "1", "yes")
```

Therefore:

```text
environment variable missing
→ policy considered enabled
```

This is not fail-closed.

It is an opt-out policy, not explicit opt-in.

## Required behavior

Use:

```python
os.environ.get("SEAP_ENABLE_LIVE_ASR", "false")
```

or equivalent.

Expected:

```text
unset   → disabled
false   → disabled
0       → disabled
true    → enabled
1       → enabled
```

Live cloud transport should require all:

```text
loopback-safe runtime
AND explicit SEAP_ENABLE_LIVE_ASR=true
AND valid server API key
AND user consent
AND reserved attempt budget
```

## Mandatory test

```text
SEAP_ENABLE_LIVE_ASR absent
→ zero provider calls
→ LIVE_ASR_DISABLED_BY_POLICY
```

Current tests only prove explicit `"false"` disables it.

That is insufficient for explicit opt-in semantics.

---

# 8. P1 — CURRENT ORIGIN CHECK IS LOCALHOST-ORIGIN, NOT STRICT SAME-ORIGIN

Handoff claims:

```text
same-origin
```

Actual check:

```python
parsed.hostname in ("127.0.0.1", "localhost")
```

This accepts origins such as:

```text
http://localhost:3000
http://localhost:9999
https://localhost:4443
```

while the demo is served at:

```text
http://localhost:8000
```

Those are **cross-origin** under browser origin semantics because origin includes:

```text
scheme + host + port
```

This is not the same as remote exposure if listener is truly loopback-only, so Astra classifies it below the `SEAP_HOST` issue.

However the claim must match code.

## Run 06 options

### Option A — simplest

No CORS needed at all for a same-origin demo.

Do not emit `Access-Control-Allow-Origin`.

### Option B

Explicit allowlist:

```text
http://127.0.0.1:8000
http://localhost:8000
```

Only.

Do not claim same-origin while validating hostname only.

---

# 9. P1 BLOCKER — CLI “SIGNED CONSENT MANIFEST” IS NOT SIGNED

CLI help text:

```text
--consent Path to signed live consent manifest
```

But implementation only loads JSON.

There is no:

```text
signature
public key
HMAC
certificate
detached signature
JWS/JWT verification
cryptographic verification
```

Therefore the word:

```text
signed
```

is unsupported.

This is a scientific/security claim mismatch.

## Required fix

Choose one:

### Option A — recommended for current scope

Rename it honestly:

```text
explicit live consent manifest
```

and validate a strict schema.

### Option B

Actually implement signature verification.

Do not implement crypto merely to satisfy wording if the project does not require signed manifests yet.

For this gate, Option A is preferred.

---

# 10. P1 BLOCKER — ARBITRARY NON-EMPTY JSON CAN GRANT CLI CONSENT

Current CLI validation:

```python
if not isinstance(consent_data, dict) or not consent_data:
    reject

if consent_data.get("authorized") is False
   or consent_data.get("consent") is False:
    reject

live_auth = True
```

Therefore all of these can pass:

```json
{"foo": "bar"}
```

```json
{"student": "abc"}
```

```json
{"consent": "banana"}
```

```json
{"authorized": "yes"}
```

as long as no exact boolean `False` appears.

The code then constructs:

```python
LiveASRAuthorization(
    consent_granted=True,
    provider_allowed=True,
    budget_reserved=True,
    ...
)
```

So typed authorization is non-forgeable at the dataclass level, but the **input validation feeding it is permissive**.

This undermines the Run 05 claim:

```text
explicit user authorization with budget
```

## Required CLI consent schema

At minimum require exact:

```json
{
  "consent": true,
  "scope": "live_asr"
}
```

Recommended optional fields:

```text
issued_at
operator
audio_asset_ref
purpose
```

But do not overbuild.

Rules:

```text
consent must be boolean true
scope must equal "live_asr"
unknown/missing required fields must not imply consent
```

Reject:

```text
{}
{"foo":"bar"}
{"consent":false}
{"consent":"true"}
{"consent":1}
{"consent":true,"scope":"other"}
```

---

# 11. P1 — CLI REUSES ONE `budget_reserved=True` AUTHORIZATION ACROSS MULTIPLE PROVIDER CALLS

Current CLI creates once:

```python
auth = LiveASRAuthorization(
    consent_granted=True,
    provider_allowed=True,
    budget_reserved=True,
    budget_remaining=session_budget_calls,
)
```

Then one `GroqAdapter` is passed to `CVDRunner`.

`CVDRunner` may perform:

```text
1 baseline call
+
N challenger calls
```

using the same adapter and the same authorization object.

The runner does cap challengers using:

```python
max_challengers =
    min(MAX_CHALLENGER_CALLS, session_budget_calls - 1)
```

So the number of calls is bounded.

That part is useful.

However the typed authorization semantics now say:

```text
budget_reserved=True
```

while no reservation object is consumed per transport call.

This creates two competing concepts:

```text
demo handler:
budget_reserved = one attempt already reserved

CLI:
budget_reserved = session has some call budget
```

One field should not mean both.

## Required Run 06 design decision

Do not over-engineer; pick one model and make it consistent.

### Recommended

Separate:

```text
permission
from
attempt budget
```

For example:

```text
LiveASRPermission
  consent_granted
  provider_allowed

ProviderCallBudget
  reserve_call()
```

Each live transport must have a successful attempt reservation.

The reusable `ProviderCallBudget` should live under:

```text
src/seap/voice/
```

rather than `demo_app/` if both demo and CLI use it.

### Alternative

If `LiveASRAuthorization` is intended as a session authorization, rename:

```text
budget_reserved
```

to terminology that does not claim per-call reservation, and make per-call accounting separately explicit.

Acceptance invariant:

```text
N configured call units
→ never more than N provider transport attempts
```

for CLI as well as demo.

---

# 12. CONFIRMED PASS — TYPED AUTHORIZATION OBJECT

Current dataclass:

```python
@dataclass(frozen=True)
class LiveASRAuthorization:
    consent_granted: bool
    provider_allowed: bool
    budget_reserved: bool
    budget_remaining: int

    @property
    def authorized(self):
        return (
            self.consent_granted
            and self.provider_allowed
            and self.budget_reserved
        )
```

Caller cannot inject:

```text
authorized=True
```

as an independent field.

Tests prove:

```text
consent=false → unauthorized
provider_allowed=false → unauthorized
boolean live_authorized=True → unauthorized
```

**ASTRA VERDICT: PASS**

The remaining issue is not the derived property itself; it is how the CLI creates the object.

---

# 13. CONFIRMED PASS — LEGACY `live_authorized` FORM FIELD

Backend still recognizes the literal part in parser, but does:

```python
pass
```

and does not convert it to consent.

Regression proves:

```text
live_authorized=true
without cloud_asr_consent
→ HTTP 403
→ zero transport
```

This satisfies the security invariant.

For code cleanliness, the branch may be removed later, but it is not a blocker.

**ASTRA VERDICT: PASS**

---

# 14. CONFIRMED PASS — TIMESTAMP CONTRACT

Runner now checks:

```python
if cw_e <= cw_s:
```

before overlap logic.

Zero-duration challenger timestamp yields:

```text
PipelineStatus.DEGRADED
DecisionStatus.NEEDS_REVIEW
baseline transcript retained
ZERO_OR_NEGATIVE_DURATION_TIMESTAMP
```

Test verifies baseline preservation.

**ASTRA VERDICT: PASS**

---

# 15. CONFIRMED PASS — PRODUCTION FRONTEND BUILDER

Production click handler now directly invokes:

```javascript
appendTranscribeFields(new FormData(), ...)
```

The exported helper used in Node regression is therefore the same field builder used by the real submit path.

Fields:

```text
file
is_fixture             only for fixture
cloud_asr_consent
audio_capture_metadata
```

No:

```text
live_authorized
```

**ASTRA VERDICT: PASS**

---

# 16. DEPENDENCY / CONTAINER PATH

Run 04 blocker:

```text
Dockerfile referenced missing deploy/requirements.lock
```

is fixed.

Current workspace contains:

```text
deploy/requirements.lock
```

and `Dockerfile.worker` copies it.

It contains:

```text
imageio-ffmpeg==0.6.0
```

Container execution is explicitly reported:

```text
BLOCKED / NOT RUN
```

because Docker is unavailable.

That disclosure is correct.

## Important limitation

The lockfile header itself states:

```text
Status: Pending empirical closure verification via clean install + pip check in Linux container
```

Therefore Astra accepts only:

```text
repository dependency path repaired
```

not:

```text
container verified
production dependency closure verified
```

**ASTRA VERDICT: PASS WITH DOCUMENTED LIMITATION**

No need to block Run 06 on Docker availability.

---

# 17. P2 — EVIDENCE RECORDER SUMMARY ACCOUNTING IS PARTLY HARDCODED

`tools/record_run05_evidence.py` initializes:

```python
passed_count = 0
skipped_count = 16
failed_count = 0
error_count = 0
```

It parses:

```text
total count
skip count
```

but does not actually parse failure/error counts.

If the suite exits nonzero, the generated machine record can still state:

```text
failed = 0
errors = 0
```

even when that is false.

Current Run 05 evidence has:

```text
Exit Code: 0
Ran 254 tests
OK (skipped=16)
```

so the current green result is internally consistent.

But the recorder itself is not robust enough for future failure evidence.

## Required fix

Parse from unittest output:

```text
failures=N
errors=N
skipped=N
```

when present.

Defaults must be:

```text
0
```

not a project-specific hardcoded skip count.

If parser cannot determine a count, use:

```text
null / unknown
```

rather than fabricate zero.

---

# 18. RUN 05 REPO-LOCAL TEST EVIDENCE

Artifact records:

```text
Python: 3.11.15
Node: v24.15.0
FFmpeg: 7.1
Opus decoder: True
WebM demuxer: True
Exit Code: 0
```

Suite output:

```text
Ran 254 tests in 14.655s
OK (skipped=16)
```

Recorder wall duration:

```text
19.856s
```

These two durations are not contradictory:

```text
14.655s = unittest suite time
19.856s = evidence recorder wall time including probes/process overhead
```

**ASTRA VERDICT: REPO-LOCAL EVIDENCE ACCEPTED**

Independent Codex harness remains unavailable.

---

# 19. RUN 06 — CLOSURE ASSIGNMENT

Anti must create:

```text
docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN06_20260916.md
```

This is a **closure run**.

Do not add new Audio QA product features.

Do not rewrite Run 01-05 history.

---

# PHASE A — ENFORCE LOCAL-ONLY MODE

## A1. Loopback-only listener

Mode A must not be configurable into LAN/public exposure.

Preferred:

```text
127.0.0.1 fixed
```

or validate `SEAP_HOST` strictly.

Allowed only:

```text
127.0.0.1
localhost
::1
```

Non-loopback must abort startup/config validation.

## A2. Add pure validation helper

Do not require starting a real server in unit tests.

Example:

```python
validate_demo_bind_host(host)
```

Test it directly.

## A3. Mandatory tests

```text
127.0.0.1 accepted
localhost accepted
0.0.0.0 rejected
:: rejected
192.168.1.5 rejected
10.0.0.2 rejected
```

---

# PHASE B — FAIL-CLOSED LIVE SERVER POLICY

Change default:

```text
SEAP_ENABLE_LIVE_ASR absent
→ disabled
```

Only exact accepted truthy values enable it.

Mandatory tests:

```text
unset → disabled / zero transport
false → disabled / zero transport
true → allowed to proceed to other gates
```

Do not hardcode env true in production startup.

---

# PHASE C — ORIGIN CLAIM ACCURACY

Choose one.

## C1. Preferred

Same-origin app, no CORS response header.

or

## C2. Exact localhost origin allowlist

Example:

```text
http://127.0.0.1:8000
http://localhost:8000
```

Do not validate hostname only and call it same-origin.

No-Origin requests may remain allowed **only because the listener is guaranteed loopback-only**.

Document this dependency explicitly.

---

# PHASE D — CLI CONSENT CONTRACT

## D1. Remove unsupported “signed” wording

Unless cryptographic signature verification exists.

Preferred help:

```text
Path to explicit live-ASR consent manifest
```

## D2. Strict schema

Minimum:

```json
{
  "consent": true,
  "scope": "live_asr"
}
```

Use strict boolean comparison:

```python
consent_data.get("consent") is True
```

and exact scope match.

## D3. Mandatory negative tests

Reject:

```json
{}
{"foo":"bar"}
{"consent":false,"scope":"live_asr"}
{"consent":"true","scope":"live_asr"}
{"consent":1,"scope":"live_asr"}
{"consent":true,"scope":"other"}
```

## D4. Positive test

Accept:

```json
{"consent":true,"scope":"live_asr"}
```

provided all other live gates are satisfied.

---

# PHASE E — UNIFY BUDGET SEMANTICS ACROSS DEMO AND CLI

Current demo semantics are correct.

Do not regress them.

Resolve the CLI ambiguity where one:

```text
budget_reserved=True
```

authorization object is reused for multiple calls.

Required invariant:

```text
configured budget N
→ no more than N live provider transport attempts
```

including:

```text
baseline
challenger 1
challenger 2
...
```

Preferred architecture:

```text
src/seap/voice/provider_budget.py
  ProviderCallBudget
  reserve_call()
```

reused by demo and CLI/CVD live flow.

Do not count offline replay.

Do not consume budget for:

```text
QA reject
missing consent
policy disabled
pre-transport validation failure
```

Do consume a unit once provider transport begins.

---

# PHASE F — EVIDENCE RECORDER HARDENING

Create/update recorder so summary is derived from output.

Required:

```text
default skipped=0
default failures=0
default errors=0
```

Parse counts when present.

For nonzero exit:

```text
do not emit false 0-failure / 0-error claims
```

Record:

```text
exit code
raw stderr
parsed counts
parse status
```

---

# 20. RUN 06 MANDATORY REGRESSION TESTS

At minimum:

```text
1.  demo_bind_host_loopback_127_allowed
2.  demo_bind_host_localhost_allowed
3.  demo_bind_host_0_0_0_0_rejected
4.  demo_bind_host_lan_ip_rejected
5.  live_asr_policy_unset_zero_transport
6.  live_asr_policy_false_zero_transport
7.  live_asr_policy_true_reaches_next_gate
8.  foreign_origin_rejected
9.  cross_port_origin_rejected_if claiming same-origin
10. cli_empty_consent_manifest_rejected
11. cli_arbitrary_json_consent_rejected
12. cli_string_true_consent_rejected
13. cli_wrong_scope_consent_rejected
14. cli_explicit_boolean_true_live_asr_consent_accepted
15. cli_budget_N_caps_total_provider_attempts_at_N
16. cli_failed_provider_attempt_consumes_one_budget_unit
17. demo_concurrent_budget_one_allows_exactly_one_transport
18. zero_duration_challenger_timestamp_degrades
19. production_form_builder_has_no_live_authorized
20. real_webm_opus_supported_runtime
21. native_48k_resampling_engine_semantics
22. evidence_parser_failure_counts_are_truthful
```

Full suite must remain green on Python 3.11.

---

# 21. DEFINITION OF DONE — RUN 06

```text
[ ] Demo cannot bind non-loopback in Mode A
[ ] SEAP_ENABLE_LIVE_ASR defaults disabled
[ ] Missing policy flag produces zero transport
[ ] Origin policy matches claim exactly
[ ] No-Origin allowance depends on enforced loopback listener
[ ] CLI no longer claims signed manifest without signature verification
[ ] Arbitrary non-empty JSON cannot grant consent
[ ] CLI consent requires boolean true + correct scope
[ ] CLI total provider attempts cannot exceed configured budget
[ ] Budget semantics are consistent and documented
[ ] Demo atomic concurrency budget remains green
[ ] Timestamp fail-closed remains green
[ ] Frontend production builder remains green
[ ] Python 3.11 evidence remains green
[ ] Real WebM/Opus remains green
[ ] Resampling semantics remain green
[ ] Evidence recorder does not fabricate failure/error counts
[ ] Container status remains honestly BLOCKED if Docker unavailable
[ ] WER/CER remain UNMEASURED unless actually benchmarked
[ ] Old Run 01-05 handoffs remain unchanged
```

---

# 22. FORBIDDEN SHORTCUTS

Anti must NOT:

```text
- keep SEAP_HOST=0.0.0.0 possible and call the mode local-only
- rely on Origin header as network authentication
- keep SEAP_ENABLE_LIVE_ASR default true
- set policy=true automatically when GROQ_API_KEY exists
- call an unsigned JSON document "signed"
- accept arbitrary non-empty consent JSON
- accept string "true" as boolean consent
- mark consent_granted=True before strict manifest validation
- reuse one per-attempt reservation indefinitely
- delete working concurrency protection
- move budget decrement back after successful transport
- hardcode expected skip/failure/error counts in evidence
- claim container verification without Docker execution
- modify old handoffs to erase prior findings
- add WER/CER/SNR uncertainty claims without measurement
```

---

# 23. RUN 06 HANDOFF FORMAT

`ANTI_AUDIO_CAPTURE_QA_RUN06_20260916.md` must contain:

```text
1. Executive summary
2. Run 05 finding → Run 06 fix matrix
3. Exact files changed
4. Loopback-only bind contract
5. Live-ASR server policy contract
6. Origin/CORS contract
7. CLI consent manifest schema
8. CLI budget/accounting contract
9. Demo concurrency regression result
10. Supported runtime versions
11. Full test result
12. Evidence recorder methodology
13. Container verification status
14. Remaining limitations
15. SHA-256 manifest
16. Explicit UNMEASURED claims
```

---

# 24. ACCEPTANCE GATE FOR RUN 06

Astra will consider closing the Audio Capture QA hardening gate when:

```text
non-loopback demo bind is impossible in Mode A
live cloud ASR is disabled by default
explicit server enable flag is required
CLI consent cannot be forged with arbitrary JSON
" signed " wording matches actual cryptographic behavior
CLI provider-call budget is bounded consistently
demo concurrency budget remains atomic
evidence recorder reports failures truthfully
full Python 3.11 suite is green
real WebM/Opus path remains green
scientific claims remain evidence-bounded
```

If those pass, no additional hardening run should be opened merely for cosmetic issues.

---

# 25. FINAL STATUS

```text
RUN 05: REQUEST CHANGES

Atomic budget:                         PASS
Concurrent budget safety:              PASS
Pre-transport reservation:             PASS
Failure consumes attempt budget:       PASS
QA/no-consent zero budget:             PASS

Typed derived authorization:           PASS
Boolean authorization bypass:          PASS
Legacy form alias behavior:            PASS

Timestamp zero-duration:               PASS
Production frontend builder:           PASS

requirements.lock path:                PASS
Container verification:                BLOCKED / HONESTLY DISCLOSED
Python 3.11 repo evidence:              PASS
Real WebM/Opus repo evidence:           PASS

Strict local-only listener:             FAIL
SEAP_HOST non-loopback override:        FAIL
Live server policy explicit opt-in:     FAIL
Same-origin claim accuracy:             PARTIAL FAIL

CLI "signed" consent claim:             FAIL
CLI arbitrary JSON consent:             FAIL
CLI per-attempt reservation semantics:  PARTIAL FAIL

Evidence recorder accounting:           PARTIAL FAIL
Independent Codex execution:            NOT AVAILABLE

OVERALL:
NOT APPROVED
```

---

# 26. ASTRA CONCLUSION

Run 05 đã giải quyết đúng các lỗi khó nhất của Run 04:

```text
race condition
atomic attempt budget
post-transport accounting
timestamp fail-closed
frontend test/production drift
dependency file absence
```

Vì vậy Run 06 không phải một vòng sửa rộng.

Nó là **closure run**, chỉ cần đóng ba boundary cuối:

```text
1. Local-only + explicit server opt-in
2. Honest/strict CLI consent + consistent call-budget semantics
3. Truthful evidence recorder
```

Sau khi ba boundary này được chứng minh bằng code + regression + Python 3.11 evidence, Audio Capture QA hardening có thể được xem xét đóng.
