# ASTRA REVIEW — SEAP AUDIO CAPTURE QA RUN 02

**Project:** NCKH_SEAP — Speech Evidence Assessment Platform  
**Reviewer:** Astra  
**Implementer:** Anti  
**Date:** 16/09/2026  
**Run reviewed:** `ANTI_AUDIO_CAPTURE_QA_RUN02_20260916.md`

## 1. Final Decision

```text
REQUEST CHANGES
RUN 02 NOT ACCEPTED
```

Run 02 có tiến bộ kỹ thuật đáng kể và đã khắc phục thật nhiều finding của Run 01. Tuy nhiên chưa đạt acceptance gate vì vẫn còn mismatch giữa handoff claim, implementation và evidence.

Đặc biệt, câu:

```text
Toàn bộ 22 điểm đánh giá ... đã được thực thi đầy đủ
```

tại `docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN02_20260916.md:16`

hiện chưa được evidence hỗ trợ đầy đủ.

---

## 2. Những phần Astra xác nhận đã sửa đúng

| Hạng mục | Kết quả Astra |
|---|---|
| Strict gate comparison | PASS |
| 10 dB / 5 dB được báo MISMATCH trung thực | PASS |
| `snr_uncertainty_db = null` | PASS |
| SNR được mô tả là uncalibrated proxy | PASS |
| Không còn claim WER/CER khi chưa đo | PASS |
| Benchmark có REJECT short-circuit branch | PASS |
| Runner REJECT test kiểm `adapter.transcribe.call_count == 0` | PASS |
| Demo handler test kiểm `make_groq_request.call_count == 0` | PASS |
| Browser metadata `sampleRate/channelCount ?? null` | PASS |
| Có `requested_constraints` | PASS |
| Có `actual_mime_type` | PASS |
| Raw request bytes được persist content-addressed | PARTIAL PASS |
| `ASRSegmentEvidence` runtime validation | PASS |
| Challenger target-aware consistency | PASS |
| Risk-ranked Top-K implementation | PASS |
| DC offset regression | PASS |
| Local clipping regression | PASS |
| S01/S05 methodology disclaimer | PASS |
| CVDRunner canonicalize input trước QA | PASS |
| Test execution artifact có command/env/exit/stdout/timestamp | PASS AS REPO EVIDENCE |
| Codex independent execution record | NOT AVAILABLE |

Benchmark hiện ghi đúng:

```text
Clean → PASS / PASS → MATCH
20 dB → PASS / PASS → MATCH
10 dB → PASS / WARN → MISMATCH
5 dB  → WARN / REJECT → MISMATCH
```

`audio_testbed/paired_benchmark_report.json` cũng giữ:

```text
WER = null
CER = null
ASR effect unmeasured
```

Đây là cải thiện đúng về scientific integrity.

---

# 3. P0 BLOCKER — Browser WebM/Opus vẫn chưa được kiểm thử thật

Run 01 yêu cầu tối thiểu:

```text
real WebM/Opus fixture
+ ffmpeg capability probe
+ real canonicalization test
```

Run 02 hiện có:

`tests/unit/test_audio_canonicalize.py:86-116`

nhưng fixture thực tế chỉ là vài byte giả lập EBML header:

```python
webm_bytes = b"\x1aE\xdf\xa3..."
```

và success case mock toàn bộ `subprocess.run()`, sau đó mock tự ghi một canonical WAV ra output.

Như vậy test chứng minh:

```text
code branch được gọi
```

chứ chưa chứng minh:

```text
FFmpeg runtime
→ decode được MediaRecorder WebM/Opus thật
→ canonical WAV hợp lệ
```

Ngoài ra `probe_audio_decoder_capabilities()` chỉ dùng:

```python
shutil.which("ffmpeg")
```

rồi coi WebM/Opus là supported.

Có binary `ffmpeg` không đồng nghĩa build đó chắc chắn hỗ trợ decoder/container cần thiết.

## Required fix

Run 03 phải có ít nhất một binary fixture WebM/Opus thực, tốt nhất được tạo tương đương browser MediaRecorder.

Phải chạy:

```text
real WebM/Opus bytes
→ real ffmpeg process
→ canonical WAV
→ verify:
   16 kHz
   mono
   PCM16
   duration sane
   non-empty audio
```

Nếu runtime không support thì test phải SKIP/BLOCKED có lý do rõ ràng và `/api/status` không được claim support chỉ dựa vào việc tìm thấy executable.

---

# 4. P0 BLOCKER — `actual_mime_type = null` làm browser recording crash

Run 02 đã sửa đúng metadata:

`demo_app/static/app.js:266+`

```javascript
const actualMime = mediaRecorder.mimeType || selectedMime || null;
```

nhưng trong `onstop` lại dùng:

```javascript
actualMime.includes('ogg')
actualMime.includes('mp4')
```

Nếu browser không cung cấp MIME và `selectedMime` cũng rỗng:

```text
actualMime = null
```

thì:

```text
null.includes(...)
```

sẽ throw JavaScript runtime error.

Đây chính là case mà Run 02 vừa cố hỗ trợ bằng unknown/null semantics.

## Required fix

Giữ metadata:

```javascript
actual_mime_type: null
```

nhưng tách giá trị dùng cho branching:

```javascript
const mimeForLogic = actualMime || '';

const ext =
    mimeForLogic.includes('ogg') ? 'ogg'
  : mimeForLogic.includes('mp4') ? 'mp4'
  : mimeForLogic.includes('webm') ? 'webm'
  : 'bin';
```

Phải thêm regression test hoặc testable helper cho:

```text
actualMime = null
```

Không được fix bằng cách bịa `"audio/webm"` trở lại.

---

# 5. P0 BLOCKER — Run 01 hash/immutability evidence đang tự mâu thuẫn

Run 02 manifest khai báo tại:

`docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN02_20260916.md:159`

```text
ANTI_AUDIO_CAPTURE_QA_RUN01_20260916.md
size = 27,249 bytes
SHA-256 = df1f9454...
```

Nhưng reviewer connector hiện đọc chính file đó và báo:

```text
sizeBytes = 17,214
totalLines = 171
```

Đây là mismatch lớn, không phải khác biệt BOM vài byte.

Ngoài ra Git workspace hiện ở trạng thái gần như toàn bộ project là:

```text
untracked
```

nên câu lệnh:

```text
git status -- docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN01_20260916.md
```

không thể chứng minh file “không thay đổi so với Run 01 baseline”.

Do đó trạng thái hiện tại phải là:

```text
RUN01 HASH MANIFEST: PRESENT
CURRENT SIZE: DOES NOT MATCH MANIFEST
HISTORICAL IMMUTABILITY: NOT VERIFIED
```

Không được claim:

```text
Run 01 giữ nguyên vẹn
```

cho tới khi mismatch này được giải thích.

## Required fix

Anti phải xác minh lại raw file hiện tại bằng SHA-256 và byte size.

Nếu hash hiện tại khác Run 01 baseline:

```text
không sửa lịch sử để che mismatch
```

mà phải ghi audit note giải thích file đã thay đổi lúc nào, vì sao và recovery strategy.

Nếu manifest Run 02 đơn giản ghi sai size/hash thì tạo manifest mới đúng dữ liệu thực.

---

# 6. P1 BLOCKER — Demo live path vẫn bypass authorization boundary

Run 01 finding #18 yêu cầu không làm yếu:

```text
consent
live authorization
budget
```

Run 02 handoff đánh:

```text
RESOLVED (Fail-closed on Missing Key)
```

tại `ANTI_AUDIO_CAPTURE_QA_RUN02_20260916.md:37`.

Nhưng `demo_app/app.py:328` vẫn gọi trực tiếp:

```python
make_groq_request(...)
```

Trong khi `src/seap/voice/groq_adapter.py:79-84` có guard:

```python
if not self.live_authorized:
    raise GroqASRError(...)
```

Kiểm tra API key tồn tại không tương đương authorization.

Do đó finding #18 **chưa resolved**.

## Required fix

Demo live path phải đi qua cùng authorization boundary với production adapter, hoặc live mode phải disabled khi authorization object chưa hợp lệ.

Ví dụ architecture:

```text
HTTP Handler
→ Audio QA
→ LiveASRAuthorization
→ budget check
→ GroqAdapter
→ transport
```

Không:

```text
HTTP Handler
→ API key prefix
→ raw make_groq_request()
```

Phải có test:

```text
API key present
live_authorized = false
→ transport.call_count == 0
```

---

# 7. P1 BLOCKER — Malformed timestamp vẫn có đường bị bỏ qua im lặng

`convert_timestamp_coordinate()` đã cải thiện và có thể raise `ValueError`.

Tuy nhiên trong `src/seap/voice/runner.py:751-757`:

```python
try:
    ...
except ValueError:
    continue
```

Nếu challenger word khai báo `UTTERANCE_GLOBAL` nhưng timestamp không hợp lệ với crop window, evidence đó chỉ bị bỏ qua.

Pipeline không nhất thiết chuyển sang:

```text
DEGRADED
```

và decision không nhất thiết thành:

```text
NEEDS_REVIEW
```

Đây chưa đúng yêu cầu Run 01:

```text
Malformed timestamp
→ fail/degrade có cấu trúc
→ không silently sửa/bỏ dữ liệu
```

## Required fix

Không `continue` im lặng.

Tối thiểu phải:

```text
pipeline_status = DEGRADED
decision = NEEDS_REVIEW
rationale = MALFORMED_CHALLENGER_TIMESTAMP
```

và không sử dụng challenger result đó để auto-replace transcript.

Ngoài ra `convert_timestamp_coordinate()` hiện vẫn clamp chênh lệch âm nhỏ trong tolerance 50 ms về `0.0`.

Nếu tolerance này là policy cố ý thì phải document + test rõ.

Nếu không có requirement cho tolerance thì negative diff phải fail closed.

---

# 8. P1 — Risk-ranked Top-K có implementation nhưng thiếu regression proof

Implementation tại:

`src/seap/voice/runner.py:432+`

đã thực sự:

```text
calculate risk
→ sort descending
→ top-K theo budget
```

Astra xác nhận đây là cải thiện thật.

Tuy nhiên search toàn bộ `tests/unit` không tìm thấy regression trực tiếp cho:

```text
calculate_span_risk_score
BUDGET_CAP_REACHED
risk order
top-K order
```

Do đó hiện mới chứng minh bằng code inspection, chưa có regression chống tái phát.

## Required fix

Tạo test có ít nhất 4 spans:

```text
span A: token trước nhưng risk thấp
span B: token sau nhưng segment anomaly cao
span C: glossary critical
span D: low confidence
```

với budget:

```text
K = 2
```

assert rằng challenger được gọi cho 2 span risk cao nhất, không phải 2 span xuất hiện đầu tiên.

---

# 9. P1 — Provenance source format dùng filename extension thay vì detected bytes

`canonicalize_audio()` đã detect format bằng magic bytes:

```text
RIFF/WAVE
EBML/WebM
OggS
ftyp
fLaC
```

nhưng sau FFmpeg decode, provenance tại:

`src/seap/audio/canonicalize.py:306`

lại dùng:

```python
source_format = ext.lstrip(".")
```

Tức là provenance có thể phụ thuộc filename do client gửi.

Ví dụ:

```text
bytes thực = WebM
filename   = recording.wav
```

sau decode thành công, provenance có thể ghi:

```text
source_format = wav
```

dù magic bytes ban đầu đã xác nhận WebM.

Điều này làm yếu evidence/provenance integrity.

## Required fix

Dùng detected format từ bytes làm canonical source truth.

Filename extension chỉ nên là:

```text
declared_filename_extension
```

không phải observed source format.

---

# 10. P1 NEW — Native WAV downsampling chưa có anti-alias guarantee

`src/seap/audio/canonicalize.py:44` mô tả:

```text
band-limited linear interpolation
```

nhưng implementation thực tế là linear interpolation thông thường.

Linear interpolation không phải band-limited resampling.

Đặc biệt đường:

```text
48 kHz browser/device WAV
→ 16 kHz
```

có nguy cơ aliasing nếu không low-pass trước downsample.

Đây liên quan trực tiếp đến mục tiêu dự án:

```text
giảm sai số ASR do capture/canonicalization
```

Không chỉ là vấn đề wording.

## Required fix

Một trong hai:

```text
A. dùng FFmpeg/polyphase resampler cho tất cả sample-rate conversion
```

hoặc:

```text
B. dùng resampler có anti-alias filter được kiểm chứng
```

và bổ sung spectral regression.

Nếu tạm giữ algorithm hiện tại thì phải bỏ từ:

```text
band-limited
```

và không claim fidelity vượt implementation.

---

# 11. Test Evidence Assessment

Repo-local artifact:

```text
tests/evidence/run02_test_execution_record.txt
```

có:

```text
Timestamp
Environment
Command
Exit Code
stdout
stderr
```

và ghi:

```text
Ran 218 tests in 9.781s
OK (skipped=16)
```

Do đó Astra công nhận:

```text
REPO-LOCAL EXECUTION EVIDENCE: PRESENT
```

Tuy nhiên Codex harness hiện vẫn trả:

```text
No execution records yet for this workspace.
```

nên:

```text
INDEPENDENT HARNESS VERIFICATION: NOT AVAILABLE
```

Điều này không tự động có nghĩa 218 tests là sai.

Nhưng Run 02 không được mô tả repo-local artifact như independent reviewer execution.

---

# 12. Benchmark Assessment

Current scientific status:

```text
Strict comparison: PASS
Honest mismatch reporting: PASS
Fake ±2 dB uncertainty removed: PASS
Unmeasured WER claims removed: PASS
S01/S05 confound disclaimer: PASS
Estimator calibration: NOT DONE
Gate calibration: NOT DONE
ASR degradation experiment: NOT MEASURED
```

Hai mismatch:

```text
10 dB target → PASS instead of expected WARN
5 dB target  → WARN instead of expected REJECT
```

không phải lý do để giả sửa report.

Đây là evidence rằng:

```text
current gate thresholds / current proxy
chưa được calibration đủ để phân tầng noise như expectation
```

Run 03 phải giữ nguyên tính trung thực này.

---

# 13. Required Run 03 Scope

Anti tạo mới:

```text
docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN03_20260916.md
```

Không sửa Run 01 hoặc Run 02 để viết lại lịch sử.

Run 03 bắt buộc giải quyết:

```text
P0-01  Real WebM/Opus fixture + real decode test
P0-02  actualMime=null browser regression
P0-03  Run01 hash/size manifest inconsistency

P1-01  demo authorization/budget boundary
P1-02  malformed timestamp → DEGRADED/NEEDS_REVIEW
P1-03  risk-ranking regression test
P1-04  provenance uses observed magic format
P1-05  resampling anti-alias correctness / claim correction
```

Sau đó chạy full suite và tạo execution evidence mới.

---

# 14. Acceptance Gate for Run 03

Astra chỉ xem xét APPROVE khi:

```text
real WebM/Opus bytes actually decode in supported runtime
unknown MIME does not crash browser path
no invented MIME/sample rate/channel metadata
Run01 integrity evidence is internally consistent
demo cannot call live Groq using API-key-only authorization
malformed timestamps cannot silently disappear
Top-K risk order has regression coverage
provenance source format cannot be spoofed by filename extension
resampling path has honest and technically correct semantics
full suite remains green
handoff claims do not exceed evidence
```

---

# 15. Final Status

```text
RUN 02: REQUEST CHANGES

Scientific integrity fixes:       PASS
Benchmark reporting:              PASS
QA short-circuit implementation:  PASS
Provider evidence validation:     PASS
Risk-ranking implementation:      PASS
Browser WebM proof:               FAIL
Browser null-MIME safety:         FAIL
Live authorization boundary:      FAIL
Timestamp fail-closed semantics:  PARTIAL FAIL
Historical hash evidence:         FAIL / INCONSISTENT
Risk-ranking test coverage:       INCOMPLETE
Provenance source-format truth:    FAIL
Independent harness execution:    NOT AVAILABLE

OVERALL:
NOT APPROVED
```