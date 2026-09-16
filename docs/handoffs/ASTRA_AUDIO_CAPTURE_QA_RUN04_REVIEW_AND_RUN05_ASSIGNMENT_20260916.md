# ASTRA REVIEW — SEAP AUDIO CAPTURE QA RUN 04
## + RUN 05 ASSIGNMENT FOR ANTI

**Project:** NCKH_SEAP — Speech Evidence Assessment Platform  
**Reviewer:** Astra  
**Implementer:** Anti  
**Date:** 16/09/2026  
**Reviewed handoff:** `docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN04_20260916.md`  
**Previous assignment:** `docs/handoffs/ASTRA_AUDIO_CAPTURE_QA_RUN03_REVIEW_AND_RUN04_ASSIGNMENT_20260916.md`

---

# 1. FINAL DECISION

```text
REQUEST CHANGES
RUN 04 NOT ACCEPTED
```

Run 04 là bước tiến đáng kể và đã đóng được phần lớn blocker chức năng của Run 03:

```text
explicit consent UI                     PASS
real frontend consent field             PASS
Audio QA before provider availability   PASS
Python 3.11 execution evidence          PASS AS REPO-LOCAL EVIDENCE
real WebM/Opus runtime test              PASS AS REPO-LOCAL EVIDENCE
FFmpeg resampling preference             PASS
provenance resampler semantics           PASS
post-crop timestamp bounds               PASS
unknown coordinate fail-closed           PASS
scientific claims remain unmeasured      PASS
```

Tuy nhiên chưa thể APPROVE vì Run 04 còn các blocker liên quan trực tiếp đến:

```text
provider cost safety
concurrent request safety
authorization semantics
network exposure
typed authorization invariants
timestamp claim/evidence consistency
test-to-production-path fidelity
runtime/deployment reproducibility
```

Blocker nghiêm trọng nhất:

> Server sử dụng `ThreadingHTTPServer`, nhưng budget là một global integer không có lock/atomic reservation. Với `budget = 1`, hai request đồng thời có thể cùng nhìn thấy budget còn 1 và cùng gọi provider.

Ngoài ra Run 04 handoff gọi budget tracker là **thread-safe**, nhưng implementation hiện tại không có bất kỳ synchronization primitive nào.

---

# 2. REVIEW METHOD

Astra review theo:

```text
Run 03 acceptance gate
→ Run 04 handoff claims
→ production implementation
→ test implementation
→ repo-local execution evidence
→ security/concurrency invariants
→ reproducibility
→ claim/evidence consistency
```

Không coi:

```text
RESOLVED
PASS
thread-safe
server-derived authorization
```

trong handoff là bằng chứng tự thân.

Codex reviewer harness hiện vẫn trả:

```text
No execution records yet for this workspace
```

Do đó:

```text
REPO-LOCAL EXECUTION EVIDENCE: PRESENT
INDEPENDENT CODEX EXECUTION:   NOT AVAILABLE
```

Điều này không có nghĩa test Run 04 là giả hoặc fail. Nó chỉ giới hạn mức độ xác minh độc lập.

---

# 3. RUN 04 VERDICT MATRIX

| Run 04 item | Astra verdict | Reason |
|---|---|---|
| Consent checkbox mặc định unchecked | **PASS** | Có thật trong `index.html` |
| Real submit gửi `cloud_asr_consent` | **PASS** | Click handler production append field thật |
| Client metadata không tự authorize | **PASS / LIMITED** | Metadata JSON không được dùng; nhưng auth model còn vấn đề khác |
| Server call budget | **FAIL** | Không atomic/thread-safe; reserve sai thời điểm |
| Authorized exact-one transport sequential test | **PASS** | Sequential case đúng |
| Concurrent budget safety | **FAIL / UNTESTED** | Không lock, không concurrency regression |
| Audio QA trước API key | **PASS** | Code order đã đúng |
| Python 3.11 test evidence | **PASS AS REPO EVIDENCE** | Artifact ghi Python 3.11.15 |
| Real WebM/Opus test | **PASS AS REPO EVIDENCE** | Real fixture + FFmpeg runtime |
| 48k WAV FFmpeg resampling | **PASS** | Code preference đã đổi thật |
| Python fallback provenance | **PASS** | Ghi `anti_aliasing: false` |
| Timestamp before/after crop | **PASS** | Structured degradation |
| Unknown coordinate | **PASS** | Parser raise |
| Zero-duration timestamp | **FAIL / CLAIM MISMATCH** | Handoff claim fail-closed nhưng code không check |
| Typed authorization contract | **PARTIAL FAIL** | Object cho phép state mâu thuẫn |
| Adapter live boundary | **PARTIAL FAIL** | Vẫn nhận boolean `live_authorized` compatibility path |
| Network authorization surface | **FAIL** | `0.0.0.0` + CORS `*` + no identity/session/origin policy |
| Frontend serialization regression | **PARTIAL** | Test helper không phải exact production submit builder |
| Deploy dependency reproducibility | **FAIL / INCOMPLETE** | Dockerfiles reference missing `deploy/requirements.lock` |
| Scientific claim integrity | **PASS** | WER/CER/SNR uncertainty vẫn unmeasured |

---

# 4. P0 BLOCKER — SERVER BUDGET IS NOT THREAD-SAFE

Run 04 handoff claims:

```text
Added thread-safe server budget tracker
```

Implementation:

```python
_server_budget_remaining = DEFAULT_SERVER_BUDGET_CALLS

def get_server_budget():
    return _server_budget_remaining

def decrement_server_budget():
    if _server_budget_remaining > 0:
        _server_budget_remaining -= 1
```

Server runtime:

```python
ThreadingHTTPServer(...)
```

Không có:

```text
threading.Lock
RLock
Semaphore
atomic compare-and-decrement
reservation token
transaction
```

## Race condition

Với:

```text
budget = 1
```

hai threads có thể chạy:

```text
Thread A: get_server_budget() -> 1
Thread B: get_server_budget() -> 1

Thread A: constructs authorized object
Thread B: constructs authorized object

Thread A: provider transport
Thread B: provider transport

Thread A: decrement -> 0
Thread B: decrement sees 0 -> remains 0
```

Kết quả:

```text
budget configured: 1
provider calls:    2
```

Đây là budget bypass.

## Why current tests do not prove safety

Current tests kiểm:

```text
budget = 0
→ 0 calls
```

và:

```text
budget > 0
→ 1 sequential request
→ 1 call
```

Không có concurrent test.

## Required fix

Budget check + reservation phải là **một atomic operation**.

Recommended contract:

```python
class ProviderCallBudget:
    def reserve_call(self) -> BudgetReservation | None:
        with self._lock:
            if self._remaining <= 0:
                return None
            self._remaining -= 1
            return BudgetReservation(...)
```

Không dùng:

```text
get()
→ later decrement()
```

---

# 5. P0 BLOCKER — BUDGET IS DECREMENTED AFTER TRANSPORT, NOT BEFORE

Run 04 handoff says:

```text
Budget is decremented ... immediately prior to transport.
```

Actual implementation:

```text
adapter.transcribe(...)
→ successful return
→ decrement_server_budget()
```

Therefore if provider transport is attempted but returns:

```text
timeout
HTTP 429
network error
provider error
```

local budget is not consumed.

Nếu budget có mục tiêu:

```text
giới hạn provider transport calls / API-cost exposure
```

thì đây là sai semantics.

Một caller có thể tạo nhiều provider attempts thất bại mà budget không giảm.

## Required policy

Run 05 phải định nghĩa rõ:

```text
budget unit = provider transport attempt
```

Recommended safe behavior:

```text
authorize
→ atomically reserve budget
→ transport
```

Budget reservation không hoàn lại chỉ vì provider trả lỗi sau khi transport đã bắt đầu.

Nếu Anti muốn định nghĩa budget theo:

```text
successful transcription
```

thì phải đổi tên và không được gọi nó là call-budget/cost-safety budget.

Astra khuyến nghị **attempt budget**.

---

# 6. P0 BLOCKER — CURRENT “SERVER AUTHORIZATION” IS NOT A COMPLETE SERVER POLICY

Current server derives:

```text
consent = client boolean
provider_allowed = True
budget > 0
authorized = True
```

`provider_allowed=True` hiện được hardcode khi đi đến branch live ASR.

At the same time demo server:

```python
ThreadingHTTPServer(("0.0.0.0", PORT), ...)
```

and sends:

```http
Access-Control-Allow-Origin: *
```

There is no:

```text
authenticated user/session
server-side live-ASR enable flag
origin allowlist
CSRF protection
per-session authorization
per-user budget
```

## Important distinction

```text
User consent
!=
Server authorization
```

`cloud_asr_consent=true` là một client assertion.

Một HTTP client khác cũng có thể gửi:

```text
cloud_asr_consent=true
```

Nó không chứng minh request đó đến từ checkbox UI mà user vừa chọn.

CORS cũng không phải authorization mechanism.

## Risk

Nếu demo chạy trên network-reachable interface và host firewall cho phép:

```text
other client
→ POST /api/transcribe
→ cloud_asr_consent=true
→ consume server Groq key/budget
```

Budget hiện còn race condition nên blast radius lớn hơn.

## Run 05 allowed solutions

### MODE A — Recommended for current research demo

Make demo explicitly local-only:

```text
bind = 127.0.0.1
same-origin UI/API
remove Access-Control-Allow-Origin: *
reject foreign Origin when present
explicit server config enables live ASR
```

This is the smallest safe boundary for a local NCKH demo.

### MODE B — If LAN/network access is required

Add real server-side access control:

```text
authenticated session/token
origin policy
CSRF protection for browser session
per-session or per-user authorization
budget tied to trusted server identity/session
```

Anti must choose one mode and document it.

Do not remain in ambiguous:

```text
0.0.0.0
+ CORS *
+ no auth
+ server-side API key
```

state.

---

# 7. P1 BLOCKER — `LiveASRAuthorization` CAN REPRESENT CONTRADICTORY STATES

Current dataclass:

```python
LiveASRAuthorization(
    consent_granted: bool,
    provider_allowed: bool,
    budget_remaining: int,
    authorized: bool,
    reason: ...
)
```

There is no `__post_init__` invariant.

It is possible to construct:

```python
LiveASRAuthorization(
    consent_granted=False,
    provider_allowed=False,
    budget_remaining=1,
    authorized=True
)
```

Current `GroqAdapter.transcribe()` primarily checks:

```text
authorization.authorized
budget_remaining > 0
```

It does not independently require:

```text
consent_granted is True
provider_allowed is True
```

for this object.

Therefore a contradictory authorization object can authorize transport.

## Required fix

Preferred design:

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
        return (
            self.consent_granted
            and self.provider_allowed
            and self.budget_reserved
        )
```

Do not store a caller-controlled redundant `authorized` boolean.

Alternative:

```text
strict __post_init__ validation
```

that rejects contradictory states.

---

# 8. P1 — GROQ ADAPTER STILL HAS A BOOLEAN AUTHORIZATION BYPASS PATH

`GroqAdapter` still accepts:

```python
live_authorized: bool
```

and converts:

```text
True
→ authorization.authorized=True
→ budget_remaining=1
```

This bypasses the intended typed server-derived authorization contract.

There is also a compatibility wrapper:

```python
make_groq_request(... live_authorized=...)
```

Although default is now fail-closed, the permissive boolean path still exists.

CLI also constructs:

```python
GroqAdapter(... live_authorized=live_auth)
```

## Required fix

For live transport, use **one canonical authorization contract**.

Recommended:

```text
offline/replay:
    authorization not required

live:
    LiveASRAuthorization required
```

Remove or formally deprecate boolean authorization.

Update:

```text
demo
CLI
tests
other call sites
```

accordingly.

---

# 9. P1 — DIRECT LEGACY `live_authorized` FORM FIELD SHOULD BE REMOVED

Backend still contains backward compatibility:

```text
form field "live_authorized"
→ client_cloud_consent = True
```

Frontend Run 04 tests explicitly assert the client must **not** use a field called:

```text
live_authorized
```

Keeping this alias creates ambiguous audit semantics:

```text
authorization
vs
consent
```

and encourages old callers to treat client assertion as authorization.

## Required fix

Remove direct form alias:

```text
live_authorized
```

Only accept:

```text
cloud_asr_consent
```

for user consent.

Server authorization must remain a separate internal concept.

---

# 10. P1 — ZERO-DURATION CHALLENGER TIMESTAMP IS STILL SILENTLY IGNORED

Run 04 handoff claims:

```text
if cw_s >= cw_e
→ Fail Closed
```

But runner currently checks only:

```python
if cw_s < 0.0 or cw_s > crop_duration or cw_e > crop_duration:
    ...
```

There is no:

```python
if cw_e <= cw_s:
```

`CVDWordSpan` rejects:

```text
end < start
```

but allows:

```text
end == start
```

Then overlap becomes:

```text
0
```

and current runner path performs:

```python
if overlap <= 0:
    continue
```

So a zero-duration provider word can disappear silently.

## Required fix

For challenger timing evidence:

```text
end <= start
→ DEGRADED
→ NEEDS_REVIEW
→ baseline retained
```

Add explicit regression:

```text
start == end
```

Do not conflate this with a valid non-overlapping word elsewhere in the crop; valid non-target words may still be skipped normally.

---

# 11. P1 — FRONTEND SERIALIZATION TESTS DO NOT TEST THE EXACT PRODUCTION SUBMIT BUILDER

Tests call:

```javascript
serializeTranscribeRequest(...)
```

But production click handler creates a new `FormData()` and manually appends:

```text
file
is_fixture
cloud_asr_consent
audio_capture_metadata
```

It does not call `serializeTranscribeRequest()`.

Thus the helper and production code can drift.

Today they happen to match.

The tests do not prove they remain aligned.

## Required fix

Use one shared builder in production and tests.

Example:

```javascript
function appendTranscribeFields(formData, {
  isFixture,
  cloudAsrConsent,
  captureMetadata
}) {
   ...
}
```

Production handler must call this exact helper.

Node regression must call the same helper.

Alternative:

```text
real headless browser event test
```

but shared production builder is sufficient for this gate.

---

# 12. P1 — DEPLOY RUNTIME IS STILL NOT REPRODUCIBLE FROM CURRENT REPO

Run 04 correctly added:

```toml
imageio-ffmpeg>=0.5.1
```

to `pyproject.toml`.

However application Dockerfiles contain:

```dockerfile
COPY deploy/requirements.lock /app/requirements.lock
RUN pip install -r requirements.lock
...
RUN pip install --no-deps -e .
```

Current workspace has **no**:

```text
deploy/requirements.lock
```

Therefore the application Docker build path currently references a missing file.

This means:

```text
local Python 3.11 venv evidence: present
container dependency reproducibility: not established
```

There is also no `uv.lock` in the workspace.

## Required fix

Choose one dependency source of truth.

### Option A

Generate and commit:

```text
deploy/requirements.lock
```

consistent with `pyproject.toml`.

Then ensure it contains required runtime packages.

### Option B

Move container build to a locked `uv` workflow.

In either case:

```text
Dockerfile must not COPY a nonexistent lockfile.
```

If Docker runtime is unavailable during Run 05:

```text
do not claim container build verified
```

but at minimum repository dependency path must be internally consistent.

---

# 13. P2 — RUN 04 EVIDENCE IS NOT ONE-COMMAND REPRODUCIBLE

Run 02/03 had:

```text
tools/record_run02_evidence.py
tools/record_run03_evidence.py
```

Workspace currently has no:

```text
tools/record_run04_evidence.py
```

Run 04 evidence files exist and contain useful metadata, but the generation path is not preserved as a repo tool.

## Required fix

Run 05 must include:

```text
tools/record_run05_evidence.py
```

or equivalent committed reproducible command script.

It must emit:

```text
Python version
Node version
FFmpeg path/version
codec/demux probes
test command
exit code
stdout
stderr
counts
timestamp
```

---

# 14. P2 — TEST-RUNNER METADATA SHOULD MATCH ACTUAL RUNNER

Run 04 handoff mentions:

```text
Pytest 9.1.1
```

but evidence command actually runs:

```text
python -c "import unittest; ... unittest.main(...)"
```

and project dev dependency pins:

```toml
pytest==8.3.4
```

This does not invalidate unittest results.

But it is unnecessary evidence ambiguity.

## Required fix

Handoff should state:

```text
test runner used for acceptance = unittest discovery
```

If pytest is also tested, record a separate pytest command/output.

Do not cite ambient pytest version as if it produced the acceptance result.

---

# 15. ITEMS ASTRA CONFIRMS AS FIXED

## 15.1 Real consent UI

Checkbox exists:

```text
#cloudAsrConsentCheck
```

and is unchecked by default.

**PASS**

## 15.2 Production frontend currently sends consent

Real click handler reads:

```text
cloudAsrConsentCheck.checked
```

and appends:

```text
cloud_asr_consent = true/false
```

**PASS**

## 15.3 Audio QA before provider key

Handler order is now:

```text
raw persistence
→ canonicalization
→ QA
→ provider/key check
→ consent/auth/budget
→ transport
```

**PASS**

## 15.4 No-key path preserves QA evidence

Implementation returns:

```text
LIVE_ASR_KEY_MISSING
+ quality_report
+ provenance
+ adapter_calls = 0
```

after QA.

**PASS**

## 15.5 Timestamp pre/post crop

Runner now turns out-of-crop challenger timestamp into:

```text
DEGRADED
NEEDS_REVIEW
baseline retained
```

**PASS**

## 15.6 Unknown coordinate

Provider parser rejects unknown coordinate labels.

**PASS**

## 15.7 Native WAV 48k resampling

When FFmpeg exists:

```text
48k WAV
→ FFmpeg
→ 16k
→ provenance engine=ffmpeg_swresample
→ anti_aliasing=true
```

Fallback is honestly labeled:

```text
python_linear_interpolation
anti_aliasing=false
```

**PASS**

## 15.8 Supported Python evidence

Repo-local evidence records:

```text
Python 3.11.15
```

and acceptance test asserts Python 3.11.

**PASS AS REPO-LOCAL EVIDENCE**

## 15.9 Real WebM/Opus

Real binary fixture exists and repo-local evidence records successful decode.

**PASS AS REPO-LOCAL EVIDENCE**

## 15.10 Scientific integrity

Run 04 continues to state:

```text
WER/CER = UNMEASURED
SNR uncertainty = UNMEASURED
production readiness = UNMEASURED
```

**PASS**

---

# 16. RUN 05 — ASSIGNMENT FOR ANTI

Anti must create:

```text
docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN05_20260916.md
```

Do not edit historical:

```text
Run 01
Run 02
Run 03
Run 04
```

to rewrite history.

No new product feature work until the following blockers close.

---

# PHASE A — P0 ATOMIC PROVIDER BUDGET

## A1. Replace get/decrement split

Remove security-critical flow:

```text
get budget
→ authorize
→ transport
→ decrement
```

Implement:

```text
atomic reserve
→ authorization object
→ transport
```

## A2. Add thread synchronization

At minimum for current ThreadingHTTPServer:

```python
threading.Lock
```

or equivalent.

## A3. Define budget unit

Required definition:

```text
1 budget unit = 1 provider transport attempt
```

Document it.

## A4. Provider error semantics

After reservation, these still consume budget:

```text
timeout
HTTP 429
HTTP 5xx
network failure after transport initiation
malformed provider response after HTTP call
```

This is cost-safe.

Do not allow infinite failed attempts with unchanged budget.

## A5. Required concurrency test

Set:

```text
budget = 1
```

Launch two authorized requests concurrently.

Expected:

```text
provider transport call_count == 1
one request allowed
one request BUDGET_EXHAUSTED
remaining budget == 0
```

Use a barrier/sleep in mock transport so race is deterministic.

---

# PHASE B — P0 TRUST BOUNDARY

Anti must choose and implement exactly one mode.

## MODE A — Local-only demo (recommended)

Requirements:

```text
bind host = 127.0.0.1
same-origin only
no Access-Control-Allow-Origin: *
foreign Origin rejected when present
server config must explicitly enable live ASR
```

Suggested server config:

```text
SEAP_ENABLE_LIVE_ASR=true
```

Then:

```text
provider_allowed =
    valid_api_key
    AND server_live_asr_enabled
```

Consent remains:

```text
client user consent
```

Authorization remains:

```text
server policy decision
```

## MODE B — Network/LAN demo

Must include:

```text
trusted user/session authentication
origin policy
browser CSRF protection
per-session/user authorization
budget tied to trusted identity/session
```

No halfway implementation.

---

# PHASE C — AUTHORIZATION CONTRACT HARDENING

## C1. Make authorization derived, not caller asserted

Preferred:

```text
remove `authorized` field
derive it from invariant fields
```

or enforce strict `__post_init__`.

## C2. Required invariants

Transport can occur only if:

```text
consent_granted == true
provider_allowed == true
budget_reserved == true
```

Do not trust a contradictory object.

## C3. Remove boolean live authorization

Live `GroqAdapter` must require typed authorization.

Update:

```text
demo handler
tools/cvd/cli.py
unit tests
other live call sites
```

Replay/offline mode remains unaffected.

## C4. Remove legacy form alias

Backend must stop interpreting:

```text
live_authorized=true
```

as consent.

Accepted user field:

```text
cloud_asr_consent
```

only.

---

# PHASE D — TIMESTAMP CONTRACT COMPLETION

Add explicit zero-duration rule:

```text
challenger end <= start
→ DEGRADED
→ NEEDS_REVIEW
→ baseline retained
```

Required regression:

```text
start == end
```

Keep valid non-overlapping words distinct from malformed zero-duration timing.

Update Run 05 handoff to describe only implemented rules.

---

# PHASE E — FRONTEND PRODUCTION-PATH REGRESSION

Refactor so test and production share the exact same field-building logic.

Production must call the tested helper.

Required tests:

```text
consent false
consent true
fixture
capture metadata
```

Assert final field names exactly:

```text
file
is_fixture (fixture only)
cloud_asr_consent
audio_capture_metadata
```

Assert absent:

```text
live_authorized
```

---

# PHASE F — RUNTIME / DEPENDENCY REPRODUCIBILITY

Fix missing dependency lock path.

Minimum:

```text
Dockerfile no longer references nonexistent file
```

Preferred:

```text
generate deploy/requirements.lock
```

or adopt:

```text
uv.lock + frozen build workflow
```

Verify dependency source contains:

```text
imageio-ffmpeg
```

where required.

If Docker is available:

```text
build worker image
run Python version probe
run FFmpeg version probe
run real WebM test
```

If Docker unavailable:

```text
mark container verification BLOCKED / NOT RUN
```

Do not fake it.

---

# PHASE G — EVIDENCE

Add:

```text
tools/record_run05_evidence.py
```

Generate:

```text
tests/evidence/run05_test_execution_record.txt
tests/evidence/run05_test_execution_record.json
```

Record:

```text
timestamp UTC
OS
Python version
Node version
FFmpeg version/path
Opus decoder
WebM demuxer
test runner
test command
exit code
total/pass/skip/fail/error
stdout
stderr
```

Codex harness availability must be reported honestly.

---

# 17. RUN 05 MANDATORY REGRESSION TESTS

At minimum:

```text
1.  concurrent_budget_one_allows_exactly_one_transport
2.  failed_provider_attempt_consumes_reserved_budget
3.  unauthorized_request_does_not_consume_budget
4.  QA_reject_does_not_consume_budget
5.  consent_false_does_not_consume_budget
6.  forged_authorization_authorized_true_consent_false_rejected
7.  forged_authorization_provider_false_rejected
8.  boolean_live_authorized_true_cannot_bypass_typed_contract
9.  legacy_live_authorized_form_field_does_not_grant_consent
10. foreign_origin_rejected OR authenticated_network_mode_test
11. server_live_asr_disabled_zero_transport
12. zero_duration_challenger_timestamp_degrades
13. production_form_builder_consent_false
14. production_form_builder_consent_true
15. production_form_builder_has_no_live_authorized
16. dependency_lock_or_build_contract_test
17. real_webm_opus_supported_runtime
18. native_48k_resampling_engine_semantics
```

Existing full suite must remain green.

---

# 18. DEFINITION OF DONE — RUN 05

Run 05 is reviewable only when all are true:

```text
[ ] Budget reservation is atomic
[ ] Budget is safe under concurrent requests
[ ] Budget is reserved before provider transport
[ ] Failed provider transport attempts cannot bypass budget
[ ] Consent is not treated as server authorization
[ ] Server has an explicit provider-allowed policy
[ ] Demo network exposure mode is explicit and safe
[ ] Authorization object cannot represent contradictory authorized state
[ ] GroqAdapter live mode uses typed authorization contract
[ ] Legacy live_authorized form alias is removed
[ ] Zero-duration challenger timing fails closed
[ ] Production frontend uses the exact tested request builder
[ ] Dependency lock/build path is internally consistent
[ ] Python 3.11 evidence remains green
[ ] Real WebM evidence remains green
[ ] 48k resampling provenance remains correct
[ ] Scientific claims remain evidence-bounded
[ ] Historical Run 01-04 files remain unchanged
[ ] Run 05 evidence is reproducible with committed script
```

---

# 19. FORBIDDEN SHORTCUTS

Anti must NOT:

```text
- add a lock only in unit test
- serialize requests globally just to hide the race
- decrement budget after transport and call it attempt-budget
- reset budget automatically after every request
- hardcode authorized=True
- keep redundant authorized boolean without invariant validation
- treat cloud_asr_consent as authenticated identity
- use CORS wildcard as an authorization mechanism
- keep 0.0.0.0 exposure and call the demo local-only
- accept legacy live_authorized=true as consent
- make zero-duration timestamp silently continue
- test a helper unused by production and call production path verified
- invent deploy/requirements.lock evidence if no file/build exists
- call local venv test a verified container build
- edit old handoff files to erase historical findings
- add fake WER/CER claims
- restore fake SNR uncertainty
```

---

# 20. REQUIRED RUN 05 HANDOFF FORMAT

`ANTI_AUDIO_CAPTURE_QA_RUN05_20260916.md` must contain:

```text
1. Executive summary
2. Run 04 finding → Run 05 fix matrix
3. Exact files changed
4. Atomic budget design
5. Concurrency test evidence
6. Budget reservation semantics
7. Consent vs authorization model
8. Network exposure mode
9. Typed authorization invariants
10. Timestamp zero-duration policy
11. Production frontend request-builder path
12. Dependency/runtime source of truth
13. Python/Node/FFmpeg versions
14. Full test result
15. Remaining limitations
16. SHA-256 manifest
17. Explicit UNMEASURED claims
```

Do not claim:

```text
thread-safe
atomic
server-authorized
network-safe
container-verified
production-ready
```

without corresponding evidence.

---

# 21. ACCEPTANCE GATE FOR RUN 05

Astra will consider APPROVE only if:

```text
budget=1 cannot produce >1 provider attempt under concurrency
transport failure still consumes an already-reserved attempt budget
unauthorized/QA-rejected requests consume zero budget
live authorization cannot be forged with contradictory object state
client consent is separated from server policy
network exposure is constrained or authenticated
legacy authorization alias is removed
zero-duration timestamps fail closed
frontend regression test exercises production builder
dependency/build path references existing locked inputs
supported Python 3.11 full suite remains green
real WebM/Opus path remains green
resampling semantics remain evidence-backed
handoff claims exactly match code/evidence
```

---

# 22. FINAL STATUS

```text
RUN 04: REQUEST CHANGES

Real consent UI:                     PASS
Production consent serialization:    PASS
QA-before-provider ordering:         PASS
No-key QA evidence:                  PASS
Real WebM/Opus repo evidence:        PASS
Python 3.11 repo evidence:           PASS
48k FFmpeg resampling:               PASS
Resampling provenance:               PASS
Timestamp crop bounds:               PASS
Unknown coordinate handling:         PASS
Scientific claim integrity:          PASS

Budget existence:                    PASS
Budget atomicity:                    FAIL
Budget concurrency safety:           FAIL
Budget attempt semantics:            FAIL
Thread-safe claim:                    FALSE

Consent/auth separation:             PARTIAL FAIL
Network trust boundary:              FAIL
Authorization object invariants:      FAIL
Boolean adapter authorization path:  FAIL / LEGACY BYPASS
Legacy live_authorized form alias:    FAIL

Zero-duration timestamp:             FAIL
Timestamp handoff claim accuracy:     PARTIAL FAIL

Frontend helper tests:               PASS
Exact production-builder coverage:   FAIL / INCOMPLETE

Python dependency declaration:        PASS
Container dependency path:           FAIL / INCONSISTENT
Independent Codex execution:         NOT AVAILABLE

OVERALL:
NOT APPROVED
```

---

# 23. ASTRA REVIEW CONCLUSION

Run 04 đã sửa được hầu hết vấn đề chức năng và scientific-integrity của các vòng trước.

Điểm nghẽn hiện tại không còn nằm ở:

```text
WebM decode
Audio QA wiring
basic consent UI
basic timestamp conversion
```

mà nằm ở:

```text
CONCURRENCY
COST SAFETY
TRUST BOUNDARY
AUTHORIZATION INVARIANTS
REPRODUCIBILITY
```

Đây là đúng thời điểm phải dừng mở rộng feature và làm cứng boundary.

Run 05 phải tập trung vào:

```text
1. Atomic provider-call reservation
2. Safe local/network authorization boundary
3. Non-forgeable typed authorization contract
4. Complete timestamp fail-closed semantics
5. Production-path frontend regression
6. Reproducible dependency/build path
```

Sau khi các invariant này pass, Astra mới nên xem xét đóng Audio Capture QA hardening gate.
