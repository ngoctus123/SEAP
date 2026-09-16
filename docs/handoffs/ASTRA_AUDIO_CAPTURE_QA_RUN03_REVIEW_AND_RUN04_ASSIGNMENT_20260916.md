# ASTRA REVIEW — SEAP AUDIO CAPTURE QA RUN 03
## + RUN 04 ASSIGNMENT FOR ANTI

**Project:** NCKH_SEAP — Speech Evidence Assessment Platform  
**Reviewer:** Astra  
**Implementer:** Anti  
**Date:** 16/09/2026  
**Reviewed handoff:** `docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN03_20260916.md`  
**Previous review:** `docs/handoffs/ASTRA_AUDIO_CAPTURE_QA_RUN02_REVIEW_20260916.md`

---

# 1. FINAL DECISION

```text
REQUEST CHANGES
RUN 03 NOT ACCEPTED
```

Run 03 sửa được nhiều finding thật, đặc biệt:

- real WebM/Opus fixture đã xuất hiện;
- real FFmpeg decode test có repo-local execution evidence;
- null MIME crash đã được sửa;
- provenance magic-byte truth đã được sửa;
- risk-ranked Top-K đã có regression;
- negative pre-crop timestamp đã được chuyển sang `DEGRADED / NEEDS_REVIEW`;
- live path đã được chuyển từ raw transport sang `GroqAdapter`.

Tuy nhiên Run 03 **chưa đạt acceptance gate** vì còn blocker trên real-user path, runtime reproducibility, authorization/budget semantics, timestamp fail-closed và một claim resampling không khớp implementation.

Điểm quan trọng nhất: backend hiện yêu cầu explicit live authorization, nhưng frontend demo không gửi authorization/consent field nào. Vì vậy mic/upload thật từ UI hiện có thể bị HTTP 403 dù API key hợp lệ.

---

# 2. REVIEW METHOD

Astra đối chiếu:

```text
Run 02 acceptance gate
→ Run 03 handoff
→ implementation
→ regression tests
→ repo-local execution evidence
→ runtime contract
→ claim/evidence consistency
```

Reviewer không coi câu `RESOLVED` trong handoff là bằng chứng tự thân.

Codex harness hiện vẫn trả:

```text
No execution records yet for this workspace
```

Vì vậy:

```text
Repo-local execution evidence: PRESENT
Independent Codex harness execution: NOT AVAILABLE
```

---

# 3. RUN 03 FINDING MATRIX

| Finding từ Run 02 | Astra Run 03 verdict | Ghi chú |
|---|---|---|
| P0-01 Real WebM/Opus fixture + decode | **PARTIAL PASS** | Fixture thật và test thật có evidence; nhưng execution dùng Python ngoài runtime contract và FFmpeg discovery phụ thuộc package không khai báo |
| P0-02 `actualMime = null` safety | **PASS** | Helper + Node regression tồn tại |
| P0-03 Run 01 size/hash inconsistency | **PASS WITH LIMITATION** | Size hiện khớp 17,214 bytes; hash vẫn là repo-local claim, reviewer tooling không có raw-byte hashing primitive |
| P1-01 Authorization/budget boundary | **FAIL** | Adapter boundary có tiến bộ, nhưng UI không gửi consent; client tự khai `live_authorized`; budget manifest chưa tồn tại |
| P1-02 Timestamp fail-closed | **PARTIAL FAIL** | Negative pre-crop fixed; post-crop out-of-bounds vẫn `continue` im lặng; 50 ms tolerance vẫn còn ở runner |
| P1-03 Risk-ranked Top-K regression | **PASS** | Test K=2 với 4 spans đã có |
| P1-04 Provenance source-format truth | **PASS** | Magic bytes thắng filename extension |
| P1-05 Resampling semantics | **PARTIAL FAIL** | Code docstring trung thực hơn, nhưng Run 03 handoff lại claim FFmpeg được ưu tiên trong khi native WAV vẫn đi linear interpolation |

---

# 4. P0 BLOCKER — REAL MIC / UPLOAD UI PATH BỊ GÃY BỞI AUTHORIZATION CHANGE

Backend:

`demo_app/app.py`

khởi tạo:

```python
client_live_authorized = False
```

và từ chối live ASR nếu không nhận được authorization:

```text
LIVE_ASR_UNAUTHORIZED
HTTP 403
```

Trong khi frontend `demo_app/static/app.js` hiện append:

```javascript
formData.append('file', ...)
formData.append('is_fixture', ...)
formData.append('audio_capture_metadata', ...)
```

nhưng **không có**:

```javascript
formData.append('live_authorized', ...)
```

và trong toàn bộ `demo_app/static/` không có UI consent/authorization control.

## Consequence

Luồng người dùng thật:

```text
Browser mic/upload
→ FormData
→ backend
→ client_live_authorized = false
→ HTTP 403
```

kể cả khi:

```text
GROQ_API_KEY = valid
Audio QA = PASS/WARN
```

Đây là regression chức năng trên chính real microphone path mà assignment ban đầu yêu cầu bảo vệ.

## Why current test is insufficient

Run 03 có test:

```text
live_authorized = false
→ 403
→ 0 transport calls
```

Test này chứng minh reject path.

Nó **không chứng minh**:

```text
real frontend
→ explicit user consent
→ request serialization đúng
→ server authorization đúng
→ exactly 1 permitted transport call
```

## Required fix

Không được đơn giản hardcode:

```javascript
live_authorized = true
```

Frontend phải có explicit user action.

Tối thiểu:

```text
checkbox / consent control
"Cho phép gửi âm thanh tới dịch vụ ASR đám mây"
```

mặc định:

```text
unchecked
```

Chỉ khi user chọn thì request mới gửi consent.

---

# 5. P0 BLOCKER — TEST EVIDENCE CHẠY NGOÀI SUPPORTED PYTHON RUNTIME

`pyproject.toml` khai báo:

```toml
requires-python = ">=3.11,<3.12"
```

Production worker cũng dùng:

```text
Python 3.11.9
```

Nhưng Run 03 execution artifact ghi:

```text
Python Version: 3.14.5
```

Do đó câu:

```text
225 tests green
```

là evidence thật của **Python 3.14.5 environment**, nhưng chưa chứng minh supported runtime của project.

Đây là reproducibility gap.

## Additional FFmpeg dependency issue

Run 03 tìm FFmpeg qua:

```python
import imageio_ffmpeg
```

nhưng `imageio-ffmpeg` không nằm trong `pyproject.toml`.

Nghĩa là test local hiện pass nhờ một ambient package có sẵn trên máy Anti.

Production worker có system FFmpeg, nhưng Run 03 chưa chạy acceptance test trong runtime tương ứng đó.

## Required fix

Run 04 phải có execution evidence trên:

```text
Python 3.11.x
```

ưu tiên đúng:

```text
Python 3.11.9
```

và FFmpeg phải đến từ một dependency/runtime contract rõ ràng.

Preferred:

```text
worker container / environment tương đương deploy/Dockerfile.worker
```

Evidence phải ghi:

```text
python --version
ffmpeg -version
ffmpeg -decoders
ffmpeg -demuxers
test command
exit code
timestamp
```

Nếu `imageio_ffmpeg` là dependency chính thức thì phải khai báo nó; không được dựa vào package tình cờ có trên máy.

---

# 6. P1 BLOCKER — CONSENT, AUTHORIZATION VÀ BUDGET ĐANG BỊ TRỘN THÀNH MỘT BOOLEAN

`GroqAdapter.__init__()` hiện chỉ có:

```python
live_authorized: bool = False
```

nhưng error message lại nói:

```text
explicit opt-in authorization and budget manifest
```

Không có budget manifest nào trong adapter contract.

Backend demo còn cho phép:

```python
client_metadata.get("live_authorized") is True
```

Trong đó `client_metadata` là dữ liệu do client gửi lên.

Điều này có nghĩa client có thể tự khai:

```json
{"live_authorized": true}
```

và server coi đó là authorization.

## Required model

Phải phân biệt:

```text
User consent
!=
Server authorization
!=
Budget availability
```

Suggested boundary:

```text
Client
  └─ cloud_asr_consent = true/false

Server
  ├─ validate consent
  ├─ validate provider enabled
  ├─ validate request/session budget
  └─ derive LiveASRAuthorization

LiveASRAuthorization
  ├─ consent_granted
  ├─ provider_allowed
  ├─ budget_remaining
  └─ authorized

GroqAdapter
  └─ only transport if authorized == true
```

Không trust `live_authorized=true` trực tiếp từ arbitrary client JSON.

---

# 7. P1 — PERMISSIVE COMPATIBILITY WRAPPER VẪN LÀ BYPASS FOOTGUN

`demo_app/app.py` vẫn giữ:

```python
def make_groq_request(..., live_authorized=True):
```

Mặc dù handler hiện không dùng wrapper này nữa, default:

```text
live_authorized=True
```

làm hàm trở thành đường bypass dễ bị tái sử dụng sai trong tương lai.

## Required fix

Một trong hai:

```text
A. Xóa wrapper nếu không còn dùng
```

hoặc:

```text
B. default live_authorized=False
```

và bắt caller truyền authorization object/decision rõ ràng.

Không giữ helper security-sensitive với permissive default.

---

# 8. P1 BLOCKER — TIMESTAMP VẪN CÓ OUT-OF-BOUNDS PATH BỊ BỎ QUA IM LẶNG

Run 03 đã sửa case:

```text
UTTERANCE_GLOBAL timestamp < crop_start
→ ValueError
→ DEGRADED
→ NEEDS_REVIEW
```

Đây là sửa đúng.

Nhưng trong `src/seap/voice/runner.py` vẫn có:

```python
if cw_s < 0 or cw_s > crop_duration or cw_e > crop_duration + 0.05:
    continue
```

Tức là provider timestamp:

```text
sau crop window
```

vẫn có thể bị bỏ qua mà không:

```text
DEGRADED
NEEDS_REVIEW
structured rationale
```

Đây chính là một dạng out-of-bounds timestamp.

## Direct claim mismatch

Run 03 handoff nói:

```text
Loại bỏ ngưỡng dung sai 50ms
```

nhưng runner vẫn dùng:

```python
crop_duration + 0.05
```

Nên claim hiện tại chưa đúng hoàn toàn.

## Additional coordinate issue

`parse_words_from_groq()` nhận per-word coordinate string.

Nếu string không phải:

```text
crop_local
local
utterance_global
global
```

code hiện không raise; nó giữ coordinate mặc định.

Unknown coordinate không nên silently become valid coordinate.

## Required fix

Malformed / unknown / out-of-crop timestamp evidence phải đi theo:

```text
DEGRADED
→ NEEDS_REVIEW
→ no auto transcript replacement
```

Không `continue` im lặng.

---

# 9. P1 — RUN 03 RESAMPLING CLAIM KHÔNG KHỚP CODE

Run 03 handoff nói:

```text
Đối với môi trường có FFmpeg,
canonicalize ưu tiên swresample/soxr
```

Nhưng implementation native RIFF/WAV đi vào:

```python
if is_riff_wav:
    ...
    mono_samples = resample_pcm_16bit(...)
```

trước FFmpeg fallback.

Vì vậy:

```text
48 kHz WAV
+ FFmpeg available
```

vẫn dùng:

```text
unfiltered linear interpolation
```

chứ không ưu tiên FFmpeg.

## What was fixed correctly

Docstring của Python resampler hiện đã nói rõ:

```text
linear interpolation
non-band-limited
no anti-alias low-pass
```

Đây là scientific wording đúng.

## What remains wrong

Handoff lại đưa claim fidelity vượt implementation.

## Required fix

Preferred:

```text
Nếu sample_rate cần thay đổi và FFmpeg available
→ dùng FFmpeg resampler
```

Fallback khi FFmpeg unavailable:

```text
linear interpolation
+ provenance ghi rõ unfiltered fallback
```

Nếu Anti chưa implement route này trong Run 04 thì ít nhất phải xóa toàn bộ claim:

```text
FFmpeg is preferred for native WAV resampling
```

---

# 10. P1 — PIPELINE ORDER TRONG HANDOFF KHÔNG KHỚP IMPLEMENTATION

Run 03 architecture mô tả:

```text
Canonicalization
→ Audio QA
→ API key / authorization
→ ASR
```

Nhưng `demo_app/app.py` hiện kiểm missing API key **trước** canonicalization/QA.

Hệ quả:

```text
No API key
+ user upload audio
→ LIVE_ASR_KEY_MISSING
```

và user không nhận được Audio QA result cho audio đó.

Trong khi mục tiêu của module này là:

```text
Capture
→ Canonicalization
→ Audio Quality Gate
→ ASR
```

Audio QA nên độc lập với availability của provider.

## Required fix

Preferred order:

```text
receive audio
→ preserve raw evidence
→ canonicalize
→ Audio QA
→ if REJECT: stop
→ provider availability
→ consent
→ authorization
→ budget
→ ASR
```

---

# 11. ITEMS ASTRA CONFIRMS AS PASS

## 11.1 Null MIME safety

`resolveRecordingExtension(actualMime)` có safe fallback:

```text
null / undefined / "" → bin
```

và recording path không còn gọi `.includes()` trực tiếp trên `null`.

**Status: PASS**

## 11.2 Real WebM fixture exists

Workspace có:

```text
tests/fixtures/sample_webm_opus.webm
size = 10,048 bytes
```

**Status: PASS**

## 11.3 Real WebM decode repo-local evidence

Execution artifact ghi:

```text
test_canonicalize_real_webm_opus_fixture_end_to_end ... ok
```

**Status: PASS AS REPO-LOCAL EVIDENCE**

Runtime reproducibility vẫn phải sửa theo Section 5.

## 11.4 Risk-ranked Top-K

Regression có:

```text
4 spans
K = 2
```

và kiểm 2 span risk cao không bị budget cap.

**Status: PASS**

## 11.5 Provenance source format

External decoder provenance hiện dùng detected:

```text
source_format = source_format
```

thay vì filename extension.

Spoof test:

```text
WebM bytes + .wav filename
→ audio/webm
```

**Status: PASS**

## 11.6 Run 01 size discrepancy

Reviewer connector hiện đọc Run 01:

```text
17,214 bytes
```

khớp Run 03 handoff.

**Status: SIZE CONFLICT RESOLVED**

SHA-256 vẫn là:

```text
repo-local manifest evidence
```

vì reviewer connector hiện không có raw hashing primitive.

---

# 12. TEST EVIDENCE STATUS

Run 03 evidence artifact:

```text
Ran 225 tests
OK (skipped=16)
```

Astra xác nhận artifact có:

```text
timestamp
environment
command
exit code
stdout/stderr
```

Tuy nhiên:

```text
Supported Python runtime verification: FAIL / MISSING
Independent Codex harness run: NOT AVAILABLE
```

Do đó không được gọi Run 03 là independently verified full-suite acceptance.

---

# 13. RUN 04 — ASSIGNMENT FOR ANTI

Anti phải tạo:

```text
docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN04_20260916.md
```

Không sửa Run 01, Run 02 hoặc Run 03 để viết lại lịch sử.

---

## PHASE A — P0 REAL USER PATH RESTORATION

### A1. Add explicit cloud-ASR consent UI

Frontend phải có explicit consent control.

Requirements:

```text
default = false
user must actively opt in
fixture does not need cloud consent
real upload/mic requires consent before live cloud ASR
```

Recommended request field:

```text
cloud_asr_consent=true
```

Không gọi field client-side là:

```text
live_authorized
```

vì consent không phải server authorization.

### A2. Fix frontend request serialization

Test phải chứng minh:

```text
consent unchecked
→ request does not authorize cloud transport

consent checked
→ request contains explicit consent field
```

### A3. Add authorized-path handler test

Mock transport and assert:

```text
clean audio
+ API key
+ consent
+ server authorization
+ budget available
→ exactly 1 transport call
```

Không gọi network thật.

### A4. Add unauthorized-path test from frontend-compatible request

Assert:

```text
clean audio
+ API key
+ no consent
→ HTTP 403
→ 0 transport calls
```

### A5. Remove permissive wrapper

Delete unused `make_groq_request()` or change it to fail closed by default.

---

## PHASE B — AUTHORIZATION & BUDGET CONTRACT

### B1. Introduce server-derived authorization

Implement a typed object or equivalent explicit decision, for example:

```python
LiveASRAuthorization(
    consent_granted: bool,
    provider_allowed: bool,
    budget_remaining: int,
    authorized: bool,
    reason: str | None
)
```

### B2. Do not trust arbitrary client metadata

This must NOT authorize transport:

```json
{"live_authorized": true}
```

unless server policy independently authorizes it.

### B3. Budget enforcement

At minimum demo must have an explicit request/session call budget.

Test:

```text
budget = 0
→ 0 transport calls
→ structured BUDGET_EXHAUSTED result
```

### B4. Adapter boundary

Transport allowed only when server-derived authorization passes.

---

## PHASE C — TIMESTAMP CONTRACT COMPLETION

### C1. Out-of-crop timestamp must fail closed

Replace silent:

```python
continue
```

for malformed crop bounds with structured degradation.

### C2. Remove or formally define remaining 50 ms tolerance

Current:

```python
cw_e > crop_duration + 0.05
```

Either:

```text
remove
```

or provide:

```text
named constant
documented rationale
regression test
```

No hidden magic tolerance.

### C3. Reject unknown coordinate labels

Examples:

```text
coordinate = "banana"
coordinate = ""
coordinate = "provider_localish"
```

must not silently default.

Expected:

```text
ValueError / structured parse failure
→ DEGRADED
→ NEEDS_REVIEW
```

### C4. Required tests

Add:

```text
global timestamp before crop
global timestamp after crop
end > crop duration
unknown coordinate string
negative timestamp
NaN/Inf timestamp
```

For malformed cases:

```text
resolved transcript == baseline transcript
```

---

## PHASE D — SUPPORTED RUNTIME & REAL WEBM REPRODUCIBILITY

### D1. Run on Python 3.11

Required:

```text
Python >=3.11,<3.12
```

Preferred:

```text
3.11.9
```

### D2. Use declared FFmpeg runtime

Preferred validation environment:

```text
deploy/Dockerfile.worker-equivalent runtime
```

Record:

```text
ffmpeg version
Opus decoder available
Matroska/WebM demuxer available
```

### D3. No accidental dependency

If `imageio_ffmpeg` remains part of discovery:

```text
declare dependency explicitly
```

otherwise do not depend on it for acceptance.

### D4. Real WebM test behavior

Supported acceptance runtime:

```text
real fixture MUST PASS
```

Optional developer runtime without FFmpeg:

```text
SKIP/BLOCKED with explicit reason
```

Do not claim support when capability probe says unsupported.

---

## PHASE E — RESAMPLING TRUTH / QUALITY

Preferred implementation:

```text
Native WAV
→ if no sample-rate conversion needed:
     native path
→ if sample-rate conversion needed and FFmpeg available:
     FFmpeg resample
→ otherwise:
     Python linear fallback
     + provenance warning
```

Processing provenance should identify:

```text
resampler
anti_aliasing
engine
source_rate
target_rate
```

Example fallback:

```json
{
  "name": "resample",
  "engine": "python_linear_interpolation",
  "anti_aliasing": false,
  "from_sample_rate": 48000,
  "to_sample_rate": 16000
}
```

Required test:

```text
48k WAV + FFmpeg available
→ expected FFmpeg resampling path
```

If Anti chooses not to implement this in Run 04, handoff must remove any claim that FFmpeg is preferred for native WAV resampling.

---

## PHASE F — PIPELINE ORDER

Reorder demo handler to:

```text
raw evidence persistence
→ canonicalization
→ QA
→ reject if invalid
→ provider/key availability
→ consent
→ server authorization
→ budget
→ ASR
```

Required test:

```text
no API key
+ valid audio
→ QA still executes
→ response may say ASR unavailable
→ quality_report remains available
→ 0 provider calls
```

This keeps Audio QA independently testable.

---

## PHASE G — EVIDENCE

Generate:

```text
tests/evidence/run04_test_execution_record.txt
tests/evidence/run04_test_execution_record.json
```

Record:

```text
timestamp UTC
OS
Python full version
Node version if frontend test used
FFmpeg version
test command
exit code
stdout
stderr
passed/skipped/failed/error count
```

Benchmark scientific integrity must remain:

```text
snr_uncertainty_db = null until calibrated
WER/CER = null when unmeasured
10 dB / 5 dB mismatches remain reported honestly
no fabricated accuracy claim
```

---

# 14. RUN 04 MANDATORY REGRESSION TESTS

Minimum new/updated tests:

```text
1. frontend_consent_false_serialization
2. frontend_consent_true_serialization
3. handler_no_consent_zero_transport
4. handler_authorized_exactly_one_transport
5. handler_budget_zero_zero_transport
6. client_metadata_cannot_self_authorize
7. malformed_timestamp_before_crop_degrades
8. malformed_timestamp_after_crop_degrades
9. malformed_timestamp_end_after_crop_degrades
10. unknown_coordinate_degrades
11. real_webm_opus_supported_runtime
12. native_48k_resampling_engine_semantics
13. no_api_key_still_returns_QA_evidence
```

Existing tests must stay green.

---

# 15. DEFINITION OF DONE — RUN 04

Run 04 is reviewable only when all are true:

```text
[ ] Real demo mic/upload path can succeed after explicit consent
[ ] No consent → zero provider transport calls
[ ] Client cannot self-authorize via arbitrary metadata
[ ] Budget is represented and enforced
[ ] No permissive live_authorized=True helper default remains
[ ] Audio QA executes before provider availability decision
[ ] Out-of-crop timestamps cannot disappear silently
[ ] Unknown coordinate cannot silently default
[ ] Remaining timestamp tolerance is removed or formally justified
[ ] Tests run on supported Python 3.11 runtime
[ ] Real WebM/Opus decodes in declared supported runtime
[ ] FFmpeg dependency is reproducible, not accidental
[ ] Resampling handoff claims exactly match code
[ ] Full suite is green in supported runtime
[ ] Evidence artifact is generated
[ ] Historical Run 01/02/03 files remain unchanged
[ ] Handoff does not claim more than measured evidence
```

---

# 16. FORBIDDEN SHORTCUTS

Anti must NOT:

```text
- hardcode cloud consent to true
- trust client "live_authorized": true as server authorization
- fake a budget counter only inside a unit test
- patch tests to bypass authorization
- replace real WebM fixture with fake EBML header
- call mocked FFmpeg output "real decode"
- silently continue on malformed/out-of-bounds timestamp
- default unknown timestamp coordinate to local/global
- run only on Python 3.14 and call it supported-runtime evidence
- rely on undeclared ambient imageio_ffmpeg and call environment reproducible
- claim FFmpeg resampling when native WAV code still uses linear interpolation
- rewrite Run 01/02/03 history
- claim WER/CER when not measured
- restore fake SNR uncertainty
```

---

# 17. REQUIRED RUN 04 HANDOFF FORMAT

`ANTI_AUDIO_CAPTURE_QA_RUN04_20260916.md` must contain:

```text
1. Executive summary
2. Run 03 finding → code fix traceability matrix
3. Exact files changed
4. Consent / authorization / budget contract
5. Real frontend request flow
6. Timestamp failure semantics
7. Runtime versions
8. FFmpeg capability evidence
9. Full test result
10. New regression tests
11. Remaining limitations
12. SHA-256 manifest
13. Explicit claims that remain UNMEASURED
```

Do not write:

```text
all resolved
fully verified
production ready
```

unless evidence supports each phrase.

---

# 18. FINAL STATUS

```text
RUN 03: REQUEST CHANGES

Null MIME safety:                    PASS
Real WebM fixture existence:         PASS
Real WebM repo-local decode:         PASS
Supported-runtime WebM evidence:     FAIL / MISSING
Run01 size reconciliation:           PASS
Run01 hash independent verification: NOT AVAILABLE
Risk-ranked Top-K regression:        PASS
Provenance magic-byte truth:         PASS

Real frontend live path:             FAIL
Consent flow:                        FAIL / MISSING
Server authorization semantics:      PARTIAL FAIL
Budget enforcement:                  FAIL / MISSING
Timestamp pre-crop fail-closed:      PASS
Timestamp post-crop fail-closed:     FAIL
Unknown coordinate fail-closed:      FAIL
50 ms tolerance removal claim:       FALSE / INCOMPLETE
Resampling code wording:             PASS
Resampling handoff claim:            FAIL
Supported Python execution:          FAIL / MISSING
Independent Codex harness execution: NOT AVAILABLE

OVERALL:
NOT APPROVED
```

---

# 19. ASTRA REVIEW CONCLUSION

Run 03 là một bước tiến rõ so với Run 02 và nhiều sửa đổi là implementation thật, không phải chỉ sửa report.

Tuy nhiên chưa thể approve vì hiện có một lỗi có tính hệ thống:

```text
security guard được thêm vào
nhưng real frontend không có cách hợp lệ để đi qua guard
```

và execution evidence đang được tạo trên Python 3.14.5 trong khi project contract là Python 3.11.

Run 04 cần tập trung vào:

```text
REAL USER PATH
+ CONSENT/AUTHORIZATION/BUDGET
+ SUPPORTED RUNTIME
+ TIMESTAMP FAIL-CLOSED COMPLETION
+ CLAIM/EVIDENCE CONSISTENCY
```

Không mở thêm feature mới trước khi đóng các blocker này.
