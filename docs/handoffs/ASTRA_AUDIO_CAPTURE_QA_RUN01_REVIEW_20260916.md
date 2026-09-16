# ASTRA REVIEW — AUDIO CAPTURE QA RUN 01

**Project:** NCKH_SEAP — Speech Evidence Assessment Platform  
**Reviewer / Leader:** Astra  
**Implementer:** Anti  
**Reviewed artifact:** `docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN01_20260916.md`  
**Review date:** 2026-09-16  
**Decision:** **REQUEST CHANGES — RUN 01 NOT ACCEPTED**

---

## 0. Executive decision

Run 01 có tiến bộ thực tế ở các điểm:

- real mic/upload path đã được nối qua canonicalization + Audio QA trước ASR trong `demo_app/app.py`;
- có canonical 16 kHz mono PCM derivative;
- có source/canonical SHA-256 trong provenance;
- clipping đã có PASS/WARN/REJECT semantics tốt hơn bản cũ;
- segment evidence đã được đưa vào contract;
- missing word probability không còn bị ép thành confidence;
- paired noise generator đã được thêm;
- browser capture metadata đã bắt đầu lấy `MediaStreamTrack.getSettings()`.

Tuy nhiên **chưa thể nghiệm thu** vì còn các lỗi P0/P1 ảnh hưởng trực tiếp tới tính đúng đắn khoa học, contract và bằng chứng kiểm thử.

---

# 1. P0 — Benchmark đang đánh dấu sai kết quả là “accurate”

## Evidence

Trong `audio_testbed/run_benchmark.py`, conditions định nghĩa:

```text
10 dB -> expected WARN
5 dB  -> expected REJECT
```

Nhưng report thực tế:

```text
10 dB -> PASS
5 dB  -> WARN
```

Trong `audio_testbed/paired_benchmark_report.json`:

```json
{
  "target_snr_db": 10.0,
  "quality_status": "PASS",
  "expected_gate": "WARN",
  "gate_decision_accurate": true
}
```

và:

```json
{
  "target_snr_db": 5.0,
  "quality_status": "WARN",
  "expected_gate": "REJECT",
  "gate_decision_accurate": true
}
```

Nguyên nhân nằm ở logic:

```python
"gate_decision_accurate": (
    qa_rep.quality_status in (
        cond["expected_gate"],
        "PASS" if cond["expected_gate"] == "WARN" else "WARN"
    )
)
```

Logic này cho phép lệch status nhưng vẫn đánh dấu `true`.

## Decision

**Không chấp nhận.**

Nếu expected là `WARN` mà actual là `PASS` thì phải là mismatch.

Nếu expected là `REJECT` mà actual là `WARN` thì phải là mismatch.

Không có khái niệm “gần đúng status” nếu chưa định nghĩa confusion-cost/policy tolerance từ trước.

## Required fix

Dùng strict comparison:

```python
gate_decision_matches_expected = (
    qa_rep.quality_status == cond["expected_gate"]
)
```

Nếu muốn có policy tolerance, tạo metric khác với tên rõ ràng và không gọi là accuracy.

---

# 2. P0 — Handoff tuyên bố “Gate CHÍNH XÁC” dù benchmark đang mismatch

Handoff Run 01 ghi cả bốn condition là:

```text
Độ chính xác Gate = CHÍNH XÁC
```

Trong khi chính JSON cho thấy:

```text
10 dB: expected WARN, actual PASS
5 dB: expected REJECT, actual WARN
```

Đây là claim không phù hợp evidence.

## Required fix

Run 02 phải báo trung thực:

```text
MATCH
MISMATCH
UNDEFINED_EXPECTATION
```

Không đổi expected label sau khi nhìn kết quả nếu không ghi đây là recalibration.

---

# 3. P0 — `±2 dB` uncertainty hiện chưa có cơ sở hiệu chuẩn

Code hardcode:

```python
"snr_uncertainty_db": 2.0
```

README/handoff cũng ghi:

```text
±2.0 dB
```

Nhưng paired data hiện có:

```text
Target 20 dB -> Estimated 24.31 dB -> error +4.31 dB
Target 10 dB -> Estimated 14.55 dB -> error +4.55 dB
Target  5 dB -> Estimated  9.94 dB -> error +4.94 dB
```

Ngay chính controlled data hiện tại đã nằm ngoài `±2 dB`.

## Decision

`±2 dB` hiện là **unsupported precision**.

## Required fix

Cho tới khi có calibration study:

```text
snr_uncertainty_db = null
```

và dùng wording:

```text
uncalibrated percentile-based SNR proxy / estimate
```

Nếu muốn công bố uncertainty, Anti phải xây calibration corpus và tính error distribution thật.

---

# 4. P0 — Estimator hiện gần với “energy dynamic range proxy” hơn là physical SNR

Implementation:

```text
noise floor = P10 frame dBFS
speech level = P90 frame dBFS
estimated_snr = P90 - P10
```

Điều này không tự động tương đương signal/noise power ratio.

Clean fixture trả:

```text
estimated_snr_db = 85.92
noise_floor_dbfs = -100
```

Đây chủ yếu phản ánh các frame silence/near-zero trong file, không phải chứng minh clean speech có SNR 85.92 dB.

## Required fix

Một trong hai:

### Option A — đổi tên trung thực

```text
energy_dynamic_range_db
frame_energy_percentile_gap_db
```

và chưa gọi SNR.

### Option B — giữ `estimated_snr_db`

Phải document rõ estimator model + calibration limitation và không gán uncertainty giả.

---

# 5. P0 — Benchmark report claim WER dù WER chưa được đo

`paired_benchmark_report.json` hiện ghi:

```text
asr_status = unmeasured_offline
wer = null
cer = null
```

nhưng `correlation_summary` lại có:

```text
"negligible WER degradation"
"Intelligibility high"
```

Đây là claim vượt evidence.

## Required fix

Khi `WER/CER == null`:

```text
không được sinh bất kỳ kết luận WER nào
```

Summary phải ghi:

```text
ASR effect unmeasured
```

Chỉ viết `WER degradation` sau một empirical ASR run thật.

---

# 6. P0 — Benchmark nói REJECT sẽ short-circuit nhưng benchmark vẫn gọi ASR

Trong `run_paired_controlled_benchmark`:

```text
QA
↓
runner.transcribe(...)
```

được gọi bất kể `qa_rep.quality_status`.

Nhưng summary lại ghi:

```text
short-circuits to prevent wasted provider API budget
```

Benchmark không chứng minh invariant này.

## Required fix

Benchmark pipeline phải dùng cùng gate semantics:

```python
if qa_rep.quality_status == "REJECT":
    ASR_CALLS = 0
else:
    transcribe(...)
```

và log call count.

---

# 7. P0 — Test “zero adapter calls” không kiểm adapter/app thật

Test hiện tại:

```python
adapter_calls = 0
if qa_rep.quality_status != "REJECT":
    adapter_calls += 1
self.assertEqual(adapter_calls, 0)
```

Đây chỉ kiểm chính biến cục bộ do test tự tạo.

Nó **không kiểm**:

- `SEAPHandler.handle_transcribe`;
- `make_groq_request`;
- `GroqAdapter.transcribe`;
- network transport mock;
- adapter call counter thật.

## Required fix

Test phải inject/mock transport rồi assert:

```text
transport.call_count == 0
```

sau request bị QA REJECT.

Nên có test endpoint/handler hoặc tách service function để test deterministic.

---

# 8. P0 — Browser format path chưa có test

Browser MediaRecorder ưu tiên:

```text
webm/opus
webm
ogg/opus
mp4
```

Canonicalization của các format này phụ thuộc `ffmpeg`.

Nhưng test mới chỉ cover WAV.

Search trong tests không có `webm`.

## Risk

Mic path có thể “đã nối” về mặt code nhưng fail runtime nếu:

- ffmpeg không có;
- codec/container không được build support;
- demo runtime khác worker runtime.

## Required fix

Tối thiểu:

- capability probe `ffmpeg`;
- một fixture WebM/Opus;
- một canonicalization test thật;
- ghi rõ unsupported nếu runtime không có decoder.

Không silently claim browser microphone support đầy đủ nếu chưa test.

---

# 9. P0 — Capture metadata đang tự bịa default sample rate/channel count

`demo_app/static/app.js`:

```javascript
sample_rate: trackSettings.sampleRate || 16000,
channel_count: trackSettings.channelCount || 1,
```

Assignment yêu cầu:

> Nếu browser không cung cấp field thì ghi null/unknown, không tự điền.

## Required fix

```javascript
sample_rate: trackSettings.sampleRate ?? null,
channel_count: trackSettings.channelCount ?? null,
```

Đồng thời metadata còn thiếu:

```text
requested_constraints
actual MIME type
```

Actual MIME hiện được tính nhưng không ghi vào `currentCaptureMetadata`.

---

# 10. P0 — Handoff claim “lưu trữ immutable raw bytes” chưa đúng code

`demo_app/app.py` giữ `audio_bytes` trong request và tính SHA-256.

Không thấy implementation persist một immutable evidence copy trong object storage/filesystem/evidence store.

Vì vậy câu:

```text
Lưu trữ immutable raw bytes
```

trong architecture handoff là vượt implementation.

## Required fix

Hoặc:

### A. Implement evidence persistence thật

với source hash/reference.

Hoặc:

### B. Sửa claim thành

```text
Original request bytes are not overwritten during in-request processing;
only canonical derivative is sent to ASR.
```

Không được gọi là “lưu trữ immutable evidence” nếu chưa lưu.

---

# 11. P1 — Timestamp coordinate vẫn đang được suy đoán bằng heuristic cũ

Runner hiện vẫn làm:

```python
if crop_start > 0.0 and cw_start >= crop_start and cw_end <= crop_end + 0.05:
    treat as UTTERANCE_GLOBAL
else:
    treat as CROP_LOCAL
```

Đây chính là ambiguity assignment yêu cầu bỏ.

Việc thêm:

```text
TimestampCoordinate.CROP_LOCAL
TimestampCoordinate.UTTERANCE_GLOBAL
```

không đủ nếu source coordinate vẫn bị đoán bằng numeric range.

## Required fix

Coordinate system phải đi cùng provider response/adapter contract.

Ví dụ:

```python
ParsedASRWords(
    words=...,
    coordinate=TimestampCoordinate.CROP_LOCAL
)
```

Runner chỉ convert theo metadata explicit.

Không infer coordinate từ timestamp value.

---

# 12. P1 — Invalid timestamp đang bị clamp thay vì reject/degrade

`convert_timestamp_coordinate`:

```python
max(0.0, timestamp_sec - crop_offset_sec)
```

Test còn explicitly kỳ vọng negative case thành `0.0`.

Assignment yêu cầu malformed/out-of-bounds:

```text
DEGRADED / NEEDS_REVIEW
```

Clamping làm mất bằng chứng provider timestamp sai.

## Required fix

Malformed coordinate phải raise/return structured validation failure.

Không sửa dữ liệu provider lặng lẽ.

---

# 13. P1 — `ASRSegmentEvidence` thiếu validation

`ASRSegmentEvidence` chưa có `__post_init__` tương đương `CVDWordSpan`.

Hiện có thể chấp nhận:

```text
NaN
Inf
negative start
end < start
no_speech_prob > 1
negative probability
```

`parse_segments_from_groq` cũng chỉ cast float.

## Required fix

Validate:

```text
start/end finite
start >= 0
end >= start
no_speech_prob in [0,1]
compression_ratio finite/non-negative
avg_logprob finite
temperature finite
```

Malformed response phải fail/degrade có cấu trúc.

---

# 14. P1 — Challenger consistency guard quá yếu

Hiện logic chỉ reject khi token sets **hoàn toàn không giao nhau**.

Ví dụ:

```text
text  = "mine house"
words = "my house"
```

có intersection `"house"` nên guard pass, dù disputed target khác nhau.

## Required fix

Consistency phải target-aware.

Ít nhất kiểm:

```text
normalized challenger target candidate
```

có tương thích giữa text và word alignment tại target span hay không.

---

# 15. P1 — Risk-ranked Top-K challenger chưa implement

Assignment yêu cầu không chọn 3 span đầu tiên theo thứ tự.

Runner vẫn:

```python
for i, span in enumerate(detected_spans):
    if i >= max_challengers:
        ...
```

`detected_spans` được sort theo:

```text
token_index, start_sec
```

Không có risk score/ranking.

Search `risk` trong `src/seap/voice` không có implementation.

## Required fix

Tạo deterministic priority/risk ranking có explanation.

Không cần ML.

Ví dụ feature:

```text
segment anomaly severity
low confidence
glossary/domain importance
QA risk
protected class
```

Sau đó Top-K.

---

# 16. P1 — QA metrics mandatory tests chưa đủ

Assignment yêu cầu cover:

- local clipping burst;
- global clipping;
- DC offset;
- stereo;
- sample rates;
- near silence;
- corrupt/truncated;
- controlled SNR cases;
- browser format representation.

Hiện không thấy test `dc_offset`.

Không thấy test `max_local_clipping_ratio`.

Browser MIME không được test.

## Required fix

Bổ sung regression cụ thể, không chỉ kiểm field tồn tại.

---

# 17. P1 — S01 vs S05 wording vẫn còn confound

README vẫn ghi S05:

```text
Đo WER/CER khi có tạp âm so với Mẫu S01 đối chứng
```

Nhưng S01 và S05 đọc nội dung khác nhau.

Đây không phải paired comparison hợp lệ để quy causal delta cho noise.

## Required fix

Giữ S01/S05 như scenario demo nếu muốn, nhưng ghi rõ:

```text
không dùng S01-vs-S05 để ước lượng causal WER delta của noise
```

Noise effect phải lấy paired controlled corpus.

---

# 18. P1 — Demo live path vẫn bypass GroqAdapter authorization/budget contract

`demo_app/app.py` gọi trực tiếp:

```python
make_groq_request(...)
```

thay vì boundary có live authorization/budget semantics trong `GroqAdapter`.

Assignment yêu cầu không làm yếu:

```text
consent
budget
live authorization
```

## Required fix

Không nhất thiết phải rewrite demo sang production architecture ngay, nhưng phải:

- dùng cùng authorization boundary;
- hoặc explicitly disable live demo path cho tới khi authorization object hợp lệ;
- không chỉ dựa vào API key prefix.

---

# 19. P1 — CVDRunner chưa canonicalize input

`CVDRunner.process()` vẫn chạy:

```python
analyze_audio_file(cvd_input.audio_path)
```

trực tiếp.

Audio QA hiện chỉ nhận canonical 16-bit PCM WAV.

Do đó CVD library path và demo ingest path vẫn là hai pipeline chưa thống nhất.

## Required fix

Chọn boundary rõ:

### Option A

Caller contract bắt buộc cung cấp canonical WAV và typed provenance.

### Option B

Runner tự canonicalize trước QA.

Không để API path support WebM còn library path ngầm yêu cầu WAV mà contract không nói rõ.

---

# 20. Test execution evidence chưa được reviewer xác minh

Handoff claim:

```text
176/176 tests PASS
```

Nhưng Codex workspace harness hiện trả:

```text
No execution records yet for this workspace.
```

`execution_summary` cũng rỗng.

Điều này không chứng minh test fail, nhưng có nghĩa:

> Reviewer chưa có independent execution evidence cho claim 176/176.

## Required fix

Run 02 phải có execution record mà reviewer connector đọc được, hoặc evidence artifact chứa:

```text
command
environment
exit code
stdout
timestamp
```

và tốt nhất harness execution status.

---

# 21. SHA-256 table — chưa thể cryptographically verify bằng reviewer connector hiện tại

Handoff có SHA-256 chi tiết.

Tuy nhiên connector reviewer hiện cung cấp text read/search/git metadata, không cung cấp raw-byte hashing action.

Vì vậy trạng thái của bảng hash là:

```text
PRESENT
NOT INDEPENDENTLY VERIFIED BY ASTRA TOOLING
```

Không được hiểu là hash sai; chỉ là reviewer chưa có primitive đủ để xác minh byte-for-byte.

Run tiếp theo nên kèm hash verification output trong execution artifact.

---

# 22. Scientific claim corrections bắt buộc

Run 02 không được dùng các câu sau nếu chưa có evidence:

```text
Gate chính xác
SNR uncertainty ±2 dB
negligible WER degradation
intelligibility high
prevents hallucinations
fully remediated
nghiệm thu hoàn tất
```

Thay bằng wording measurable:

```text
observed
unmeasured
estimated
uncalibrated
matched expected policy
mismatched expected policy
```

---

# 23. Required Anti Run 02 order

## Phase A — Scientific integrity P0

1. Sửa strict gate comparison.
2. Xóa `±2 dB` unsupported uncertainty.
3. Xóa WER claims khi WER null.
4. Benchmark REJECT phải zero ASR calls.
5. Sửa handoff/report generation để không tự đánh dấu “accurate”.

## Phase B — Real pipeline P0

6. Test WebM/Opus canonicalization.
7. Fix capture metadata null semantics.
8. Ghi requested constraints + actual MIME.
9. Test adapter/transport call count thật.

## Phase C — Contract P1

10. Bỏ timestamp heuristic.
11. Explicit coordinate metadata.
12. Reject malformed timestamps, không clamp.
13. Validate `ASRSegmentEvidence`.
14. Target-aware challenger consistency.
15. Risk-ranked Top-K.

## Phase D — QA validation P1

16. DC offset regression.
17. Local clipping regression.
18. Controlled noise estimator calibration/proxy semantics.
19. Sửa S01/S05 methodology wording.

## Phase E — Evidence

20. Chạy full test suite qua harness.
21. Xuất execution evidence.
22. Tạo Run 02 hash manifest.
23. Không sửa historical Run 01 artifact; tạo artifact mới.

---

# 24. Acceptance gate for Run 02

Astra chỉ xem xét APPROVE khi tối thiểu:

- [ ] benchmark không còn self-forgiving accuracy logic;
- [ ] không còn fabricated `±2 dB`;
- [ ] không có WER claim khi WER unmeasured;
- [ ] REJECT path được chứng minh 0 transport calls bằng mock/integration;
- [ ] WebM mic format được test hoặc support claim bị hạ đúng mức;
- [ ] browser unknown settings = null;
- [ ] timestamp coordinate explicit, không infer bằng numeric value;
- [ ] malformed timestamp fail closed;
- [ ] ASR segment validation tồn tại;
- [ ] Top-K không còn first-come-first-served;
- [ ] required QA regressions có test;
- [ ] test execution evidence reviewer đọc được;
- [ ] handoff không claim vượt evidence.

---

# 25. Review result

```text
RUN 01 STATUS: REQUEST CHANGES

Architecture progress:      PARTIAL PASS
Real ingest QA gate:        PARTIAL PASS
Canonicalization:           PARTIAL PASS
Scientific integrity:       FAIL
Benchmark validity:         FAIL
Timestamp contract:         FAIL
Provider hardening:         PARTIAL PASS
Test evidence:              NOT VERIFIED
P1 risk ranking:            NOT IMPLEMENTED
Overall acceptance:         NOT APPROVED
```

Anti phải tạo Run 02 mới. Không chỉnh sửa Run 01 để xoá dấu vết review/history.

---

**Reviewer:** Astra  
**Decision:** REQUEST CHANGES  
**Next artifact expected:** `docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN02_20260916.md`
