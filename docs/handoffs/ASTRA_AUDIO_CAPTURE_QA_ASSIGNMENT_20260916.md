# ASTRA LEADER ASSIGNMENT — SEAP AUDIO CAPTURE QA & ASR ERROR REDUCTION

**Project:** NCKH_SEAP — Speech Evidence Assessment Platform (SEAP)  
**Leader / Reviewer:** Astra (ChatGPT)  
**Implementer:** Anti  
**Date:** 2026-09-16  
**Status:** ASSIGNED — CHANGES REQUIRED BEFORE ACCEPTANCE  
**Recommended workspace path:** `docs/handoffs/ASTRA_AUDIO_CAPTURE_QA_ASSIGNMENT_20260916.md`

---

## 0. Mục tiêu của assignment

Anti phải cải thiện pipeline thu và xử lý giọng nói của SEAP để giảm sai số ASR phát sinh từ **chất lượng đầu vào**, nhưng phải làm theo hướng:

1. **Đo được** chất lượng audio trước ASR.
2. **Phân biệt được** audio đạt / cảnh báo / phải thu lại.
3. **Không phá hủy audio gốc** dùng làm evidence.
4. Tạo một **ASR derivative** được chuẩn hóa, có provenance rõ ràng.
5. Nối Audio QA vào **luồng microphone/upload thật**, không chỉ tồn tại như module độc lập.
6. Loại bỏ các giả định sai hoặc chưa được provider contract bảo đảm.
7. Chứng minh cải thiện bằng benchmark **paired / controlled**, không bằng cảm tính.
8. Mọi claim trong README, báo cáo hoặc demo phải tương ứng với implementation và evidence thật.

Assignment này **không phải** yêu cầu Anti thêm càng nhiều AI càng tốt.  
Ưu tiên: **đúng pipeline → đúng measurement → đúng contract → đúng test → sau đó mới tối ưu.**

---

# 1. Hiện trạng mà Anti phải coi là baseline

Leader đã review workspace và xác định các vấn đề chính sau:

### 1.1 Luồng microphone hiện bypass Audio QA

Luồng hiện tại:

```text
Browser MediaRecorder
    ↓
webm / ogg / mp4
    ↓
demo_app/app.py
    ↓
Groq Whisper
```

Trong khi `src/seap/voice/quality.py` và `CVDRunner` đang tồn tại riêng.

**Vấn đề:** audio thu thật có thể đi thẳng tới ASR mà không qua quality gate.

---

### 1.2 `quality.py` hiện là file validator nhiều hơn là speech-quality analyzer

Hiện có:

- duration;
- sample rate;
- channel count;
- peak;
- RMS;
- clipping ratio toàn file;
- near-silence;
- WAV/truncation validation.

Hiện chưa có đầy đủ:

- speech/non-speech segmentation;
- noise floor estimate;
- SNR estimate có phương pháp;
- speech ratio;
- local clipping;
- dropout;
- DC offset;
- quality status PASS/WARN/REJECT.

---

### 1.3 README/testbed có claim SNR nhưng code chưa đo SNR

Không được giữ claim:

> “Audio QA Gate tự động đo SNR”

nếu implementation chưa thực sự có estimator và chưa ghi rõ phương pháp + uncertainty.

---

### 1.4 Clipping hiện được phát hiện nhưng chưa chắc làm audio invalid

`CLIPPING_DETECTED` hiện được append vào `issues`, nhưng logic `is_valid` không coi clipping là fatal.

Anti phải sửa semantics này thành policy có mức độ, không chỉ thêm một `if` tùy tiện.

---

### 1.5 CVD hiện phụ thuộc vào `word.probability`

`groq_adapter.py` đang đọc:

```python
rw.get("probability")
```

Không được giả định provider luôn trả word-level probability nếu provider contract không bảo đảm.

Fixture có field này **không được xem là bằng chứng live provider có field này**.

---

### 1.6 `SEGMENT_ANOMALY` có enum/docstring nhưng chưa đóng implementation

Các tín hiệu segment-level như:

- `avg_logprob`;
- `no_speech_prob`;
- `compression_ratio`;

chưa được tích hợp đúng vào uncertainty/risk flow.

---

### 1.7 Benchmark noisy hiện chưa phải paired experiment

Không được kết luận noise làm tăng WER bao nhiêu nếu clean/noisy đang dùng **hai nội dung khác nhau**.

---

# 2. Kiến trúc mục tiêu bắt buộc

Anti phải hướng implementation tới pipeline sau:

```text
                         ┌───────────────────────┐
                         │ Browser / File Input  │
                         └───────────┬───────────┘
                                     │
                                     ▼
                              ORIGINAL AUDIO
                                     │
                    ┌────────────────┴────────────────┐
                    │                                 │
                    ▼                                 ▼
          Immutable Evidence Copy              Canonical Decoder
                                                    │
                                                    ▼
                                           Canonical PCM Audio
                                           16 kHz / mono target
                                                    │
                                                    ▼
                                             AUDIO QA GATE
                                                    │
                       ┌────────────────────────────┼────────────────────────────┐
                       │                            │                            │
                     PASS                         WARN                         REJECT
                       │                            │                            │
                       │                       repair allowed               RETAKE / STOP
                       │                            │
                       └──────────────┬─────────────┘
                                      ▼
                              ASR DERIVATIVE AUDIO
                                      │
                                      ▼
                            Baseline ASR (Turbo)
                                      │
                                      ▼
                          Uncertainty / Risk Scoring
                                      │
                                      ▼
                           Top-K risky spans only
                                      │
                                      ▼
                         Challenger / Re-decode path
                                      │
                                      ▼
                           Evidence-based decision
                                      │
                                      ▼
                               Final Transcript
```

---

# 3. Nguyên tắc bất biến — Anti KHÔNG được vi phạm

## 3.1 Không overwrite audio gốc

Audio gốc là evidence.

Phải phân biệt tối thiểu:

```text
original_audio
canonical_audio
asr_derivative_audio
```

Nếu preprocessing/denoise/resample tạo file mới, phải giữ quan hệ provenance.

---

## 3.2 Không biến preprocessing thành sửa evidence

Audio đã:

- denoise;
- normalize;
- resample;
- channel mix;
- AGC;
- filtering;

chỉ được dùng như **derivative cho ASR** khi phù hợp.

Không dùng derivative đã biến đổi để giả vờ đây là raw acoustic evidence cho rubric.

---

## 3.3 Không claim metric chưa đo

Không được viết:

- “SNR chính xác”;
- “giảm WER X%”;
- “đảm bảo độ chính xác cao”;
- “noise suppression cải thiện ASR”;

nếu chưa có benchmark và evidence tương ứng.

---

## 3.4 Không sửa test để hợp thức hóa implementation sai

Nếu test cũ trái contract mới:

- ghi rõ test cũ sai giả định gì;
- thay test theo invariant;
- tạo mapping cũ → mới;
- không “độ” fixture để implementation pass.

---

## 3.5 Không hardcode theo đúng một fixture

Cấm các workaround kiểu:

```python
if filename == "S05.wav":
    ...
```

hoặc:

```python
if word == "mine":
    ...
```

hoặc threshold chỉ nhằm làm một test hiện tại pass.

---

## 3.6 Không dùng tên test làm business logic

Implementation phải tổng quát theo dữ liệu và contract.

---

## 3.7 Không làm auto-edit khi evidence thiếu

Nếu thiếu acoustic evidence / timing / provider consistency:

```text
ABSTAIN
NEEDS_REVIEW
DEGRADED
```

Không suy diễn confidence.

---

## 3.8 Không tự tạo synthetic word confidence từ timestamp

Không nội suy probability chỉ vì cần policy hoạt động.

Nếu provider không cung cấp word confidence:

- lưu `None`;
- dùng evidence khác đã định nghĩa;
- hoặc abstain.

---

## 3.9 Không dùng SNR estimate như ground-truth SNR

Nếu không có clean/noise reference riêng, phải gọi:

```text
estimated_snr_db
```

và phải lưu:

```text
snr_method
snr_estimator_revision
snr_confidence / reliability
```

---

## 3.10 Không mở rộng scope vô hạn

Assignment này tập trung:

```text
capture
→ canonicalization
→ quality analysis
→ ASR input
→ uncertainty evidence
→ benchmark
```

Không tự tiện rewrite auth/RBAC/database/deployment nếu không cần cho task.

Không được phá các invariant fail-closed/provenance/shadow hiện có của CVD.

---

# 4. Workstream A — Nối Audio QA vào luồng thật

## A1. Browser capture metadata

Anti phải cải thiện capture layer để ghi nhận ít nhất:

- MIME type thực tế;
- `MediaStreamTrack.getSettings()` nếu browser hỗ trợ;
- requested constraints;
- actual sample rate nếu có;
- channel count nếu có;
- `echoCancellation`;
- `noiseSuppression`;
- `autoGainControl`.

Không được giả định request constraint = actual setting.

### Output

Một object metadata rõ ràng, ví dụ:

```json
{
  "capture_source": "browser_microphone",
  "mime_type": "audio/webm;codecs=opus",
  "requested_constraints": {},
  "actual_settings": {
    "sampleRate": 48000,
    "channelCount": 1,
    "echoCancellation": true,
    "noiseSuppression": true,
    "autoGainControl": true
  }
}
```

Nếu browser không cung cấp field nào thì ghi `null`/unknown, không tự điền.

---

## A2. Backend không được gửi audio thẳng sang ASR

Luồng bắt buộc:

```text
receive
→ validate upload
→ preserve original/hash
→ decode/canonicalize
→ Audio QA
→ policy
→ ASR
```

Nếu QA = REJECT:

```text
NO ASR CALL
```

và trả reason có cấu trúc.

---

# 5. Workstream B — Canonical Audio

## B1. Tạo canonical representation

Mục tiêu ASR derivative:

```text
mono
16 kHz
PCM
```

Không nhất thiết ép browser ghi WAV.

Browser có thể tiếp tục ghi:

- webm/opus;
- ogg/opus;
- mp4;

nhưng backend phải decode deterministically.

---

## B2. Provenance bắt buộc

Lưu hoặc trả metadata tối thiểu:

```text
source_sha256
canonical_sha256
source_format
canonical_format
source_sample_rate
canonical_sample_rate
source_channels
canonical_channels
processor_revision
```

Nếu có repair/enhancement:

```text
processing_steps[]
```

Ví dụ:

```json
{
  "processing_steps": [
    {
      "name": "decode",
      "revision": "1.0"
    },
    {
      "name": "resample",
      "from_hz": 48000,
      "to_hz": 16000
    },
    {
      "name": "downmix",
      "from_channels": 2,
      "to_channels": 1
    }
  ]
}
```

---

# 6. Workstream C — Audio Quality Gate V2

Anti phải refactor `AudioQualityReport`.

## C1. Không chỉ dùng `is_valid`

Phải có status semantic rõ:

```text
PASS
WARN
REJECT
```

Có thể giữ `is_valid` để compatibility, nhưng status mới là source of truth cho policy.

---

## C2. Metrics tối thiểu

Bản V2 phải xem xét triển khai:

```text
duration_sec
sample_rate_hz
channels

peak_dbfs / peak_ratio
rms_dbfs

global_clipping_ratio
max_local_clipping_ratio

speech_ratio
silence_ratio

noise_floor_dbfs
estimated_snr_db
snr_method
snr_estimator_revision

dc_offset

issues[]
quality_status
```

Không bắt buộc nhồi tất cả metric nếu không đủ evidence kỹ thuật, nhưng metric nào chưa implement phải ghi `OPEN`, không được giả lập.

---

## C3. Local clipping

Không chỉ tính:

```python
clipped_samples / total_samples
```

Phải có windowed/local analysis.

Mục tiêu phát hiện:

> một đoạn ngắn bị clipping nặng trong file dài.

Anti phải chọn frame/window có lý do kỹ thuật và ghi vào docs.

Không chọn threshold chỉ để pass fixture.

---

## C4. Near-silence

Phải phân biệt:

```text
whole-file near silence
```

với:

```text
natural pauses
```

Không reject bài chỉ vì có khoảng lặng tự nhiên.

---

## C5. SNR estimate

Nếu implement SNR:

- phải có speech/noise separation strategy;
- phải ghi công thức/method;
- phải ghi estimator revision;
- không gọi là exact SNR;
- unit test phải có controlled synthetic waveform.

Ví dụ controlled benchmark:

```text
clean speech-like signal
+
known noise amplitude
```

để kiểm tra estimator có xu hướng hợp lý.

Không cần chứng minh absolute acoustic-lab accuracy ở prototype, nhưng phải honest.

---

# 7. Workstream D — QA Policy

Anti phải tách:

```text
measurement
```

khỏi:

```text
decision policy
```

Không chôn policy rải rác trong analyzer.

Ví dụ:

```python
metrics = analyze_audio(...)
status = evaluate_audio_quality(metrics, policy)
```

Policy phải version được:

```text
audio_quality_policy_revision
```

---

## D1. PASS

Audio đủ điều kiện đưa vào ASR bình thường.

---

## D2. WARN

Có rủi ro nhưng vẫn có thể ASR.

WARN phải giữ reason.

Ví dụ:

```text
moderate noise
low speech level
limited local clipping
```

Threshold cụ thể phải được benchmark/calibrate.

---

## D3. REJECT

Ví dụ class lỗi:

- corrupt;
- unsupported/un-decodable;
- truncated;
- near-total silence;
- severe clipping;
- audio quá ngắn;
- audio quá dài nếu pipeline không support;
- speech signal không đủ usable.

Khi REJECT:

```text
adapter_calls == 0
```

phải có test chứng minh.

---

# 8. Workstream E — Capture-time Quality Feedback

Nếu triển khai trong scope hiện tại, ưu tiên lightweight meter.

UI có thể báo:

```text
Mic signal: OK / Too low / Too high
Clipping: No / Detected
Noise: Low / Moderate / High
```

Không cần gọi cloud để đo.

Nếu không đủ thời gian để làm realtime analyzer chính xác, Anti được phép:

- chỉ làm preview-level signal meter;
- ghi đây là UX aid;
- không dùng nó làm research metric.

Không được fake precision.

---

# 9. Workstream F — CVD Evidence Contract

## F1. Không phụ thuộc undocumented `word.probability`

Anti phải audit live provider response contract.

Nếu live response không bảo đảm word probability:

```text
confidence = None
```

và policy phải xử lý đúng.

Fixture không được thêm probability rồi tuyên bố live path được validate.

---

## F2. Segment-level risk

Nếu provider có:

```text
avg_logprob
no_speech_prob
compression_ratio
```

Anti phải thiết kế typed representation rõ.

Không đọc bằng `.get()` rải rác khắp runner.

Nên có adapter-normalized contract, ví dụ:

```python
ASRSegmentEvidence(...)
```

---

## F3. `SEGMENT_ANOMALY`

Nếu giữ enum `SEGMENT_ANOMALY`, phải:

- implement;
- test;
- hoặc đánh dấu explicitly open/not-supported.

Không để docstring nói feature tồn tại khi implementation không có.

---

# 10. Workstream G — Challenger Strategy

## G1. Baseline và challenger phải tách role

Mục tiêu đề xuất:

```text
Baseline:
Whisper Large-v3-Turbo

Challenger:
higher-accuracy configuration/model where justified
```

Không được đổi model production chỉ vì “leader nói Large-v3 tốt hơn”.

Anti phải implement config-driven model selection và benchmark.

---

## G2. Không chọn challenger spans chỉ theo thứ tự xuất hiện

Hiện `MAX_CHALLENGER_CALLS = 3`.

Anti phải thiết kế risk ranking trước khi lấy Top-K.

Risk có thể dựa trên evidence hợp lệ:

```text
segment anomaly
domain glossary importance
QA risk
ASR disagreement
timing reliability
```

Không dùng magic score không giải thích được.

---

## G3. Budget vẫn phải fail closed

Không được vì challenger mới mà phá session budget / consent / live authorization.

---

# 11. Workstream H — Timestamp Contract

Cấm heuristic đoán timestamp là crop-local hay utterance-global chỉ dựa vào numeric range.

Phải có coordinate system explicit:

```text
CROP_LOCAL
UTTERANCE_GLOBAL
```

Adapter/source nào trả hệ tọa độ nào phải được contract hóa.

Test bắt buộc:

- crop bắt đầu tại 0;
- crop bắt đầu > 0;
- word timestamp nhỏ hơn crop_start;
- word timestamp numerically trông giống global nhưng thực ra local;
- out-of-bounds;
- negative;
- NaN/Inf;
- end < start.

Mọi malformed case:

```text
DEGRADED / NEEDS_REVIEW
```

không auto-edit.

---

# 12. Workstream I — Challenger Text/Words Consistency

Anti phải kiểm tra consistency giữa:

```text
challenger.text
challenger.words[]
```

Không được tin `words` nếu `text` contradictory mà không có policy.

Thiết kế:

```text
normalize(text)
normalize(join(words))
```

và định nghĩa mức mismatch được phép.

Nếu mismatch đáng kể:

```text
DEGRADED
KEEP_BASELINE / NEEDS_REVIEW
```

---

# 13. Workstream J — Benchmark bắt buộc

Đây là phần quyết định Anti có được nghiệm thu hay không.

## J1. Không dùng S01 vs S05 khác transcript để claim noise delta

Phải tạo paired corpus.

Ví dụ:

```text
U01_clean.wav
U01_noise_fan_20db.wav
U01_noise_fan_10db.wav
U01_noise_fan_05db.wav
```

Tất cả dùng cùng source speech / cùng transcript.

---

## J2. Controlled noise matrix

Tối thiểu nên chuẩn bị framework để chạy:

```text
clean
fan
classroom
keyboard / typing
conversation / babble
```

Không bắt buộc tất cả ngay Run đầu, nhưng framework phải hỗ trợ.

---

## J3. Metrics

Ít nhất:

```text
WER
CER
Audio QA status
estimated SNR
clipping metrics
latency
ASR call count
```

Nếu so preprocessing:

```text
baseline WER
processed WER
delta WER
```

Nếu so CVD:

```text
baseline transcript
resolved transcript
baseline WER
resolved WER
```

---

## J4. Không tính metric trên mock

Invariant hiện tại phải giữ:

```text
simulation/mock != empirical evidence
```

Không được đưa mock vào bảng kết quả nghiên cứu thật.

---

# 14. Test bắt buộc

Anti phải thêm hoặc cập nhật test theo nhóm.

## 14.1 Audio QA

- valid clean mono WAV;
- stereo input;
- different sample rates;
- near silence;
- full silence;
- local clipping short burst;
- global clipping;
- corrupt;
- truncated;
- too short;
- too long;
- DC offset;
- synthetic known-noise cases nếu SNR implemented.

---

## 14.2 Pipeline gate

Assert:

```text
REJECT → 0 ASR calls
PASS → baseline ASR allowed
WARN → behavior đúng policy
```

---

## 14.3 Format path

Phải test ít nhất representation tương ứng với browser MIME được support trong runtime.

Nếu CI/runtime không có decoder dependency:

- fail rõ;
- hoặc fixture strategy rõ;
- không silently skip và tuyên bố support.

---

## 14.4 Provider contract

Test:

```text
words without probability
segments with avg_logprob
malformed probability
null text
missing words
segment-only response
```

---

## 14.5 CVD fail-closed

Thiếu confidence/evidence:

```text
NO AUTO REPLACEMENT
```

---

## 14.6 Timestamp

Test coordinate-system cases như mục 11.

---

# 15. Những việc Anti KHÔNG được làm

## 15.1 Không “fix” bằng cách tăng/giảm threshold tùy ý

Mọi threshold phải có:

- tên constant/config;
- đơn vị;
- reason;
- test;
- calibration note.

---

## 15.2 Không normalize audio gốc tại chỗ

Cấm:

```text
open source.wav
overwrite source.wav
```

---

## 15.3 Không xóa noise để làm đẹp demo rồi gọi đó là evidence gốc

---

## 15.4 Không fake SNR

Không lấy:

```text
RMS → đổi tên thành SNR
```

Không được.

---

## 15.5 Không dùng RMS như proxy duy nhất cho speech quality

Noise lớn cũng có RMS lớn.

---

## 15.6 Không nội suy timestamps giả

Không chia đều segment duration cho số từ.

---

## 15.7 Không sinh fake confidence

---

## 15.8 Không tính benchmark trên fixture transcript giả

---

## 15.9 Không dùng external cloud call trong unit tests

Unit tests phải deterministic/offline.

---

## 15.10 Không commit secret / API key / raw sensitive audio

---

## 15.11 Không sửa historical review artifacts

Các file review cũ là evidence lịch sử.

Tạo Run/Handoff mới.

---

## 15.12 Không tuyên bố "fully fixed" khi còn OPEN

Phải có traceability:

```text
IMPLEMENTED
TESTED
OPEN
BLOCKED
UNAVAILABLE
```

cho từng requirement.

---

# 16. File/module structure gợi ý

Anti được quyền điều chỉnh, nhưng nên giữ separation of concerns.

Ví dụ:

```text
src/seap/audio/
    decode.py
    canonicalize.py
    metrics.py
    quality_policy.py
    contracts.py

src/seap/voice/
    groq_adapter.py
    uncertainty.py
    runner.py
    policy.py
```

Hoặc giữ trong `voice/` nếu chưa muốn refactor package.

Điều quan trọng:

```text
decode != metrics != policy != ASR adapter
```

---

# 17. Compatibility

Anti phải kiểm tra ảnh hưởng tới:

- existing CVD unit tests;
- offline replay;
- demo_app upload;
- browser mic;
- audio_testbed;
- CLI nếu dùng chung runner;
- shadow mode;
- asset hash;
- tenant/provenance guard;
- budget semantics.

Không được sửa Audio QA nhưng làm các guard này yếu đi.

---

# 18. Definition of Done — P0

P0 chỉ được leader xem xét nghiệm thu khi có đủ:

- [ ] Mic/upload path thật đi qua canonicalization + Audio QA.
- [ ] REJECT audio không gọi ASR.
- [ ] Original audio không bị overwrite.
- [ ] Canonical/derivative có hash + processing metadata.
- [ ] Clipping policy không còn chỉ là issue text vô tác dụng.
- [ ] README không claim SNR nếu chưa implement.
- [ ] Nếu SNR implemented: method/revision/test tồn tại.
- [ ] Live path không phụ thuộc bắt buộc vào synthetic `word.probability`.
- [ ] Missing confidence không auto-edit.
- [ ] Unit tests mới cover failure cases.
- [ ] Existing relevant tests không regression không giải thích.
- [ ] Handoff có test evidence và hashes.
- [ ] Không có cloud call trong unit test.

---

# 19. Definition of Done — P1

- [ ] Segment evidence contract typed.
- [ ] `SEGMENT_ANOMALY` implement hoặc explicitly disabled.
- [ ] Risk ranking trước Top-K challenger.
- [ ] Timestamp coordinate explicit.
- [ ] Challenger text/words consistency validation.
- [ ] Capture metadata ghi actual browser settings khi available.
- [ ] Paired benchmark runner tồn tại.
- [ ] Có ít nhất một controlled clean/noisy experiment thật hoặc synthetic có ground truth rõ.

---

# 20. Acceptance metrics

Leader không yêu cầu Anti đạt một con số WER tùy ý ngay từ đầu.

Leader yêu cầu Anti chứng minh:

### Correctness

```text
QA decision đúng theo policy
provenance đúng
fail-closed đúng
```

### Measurement integrity

```text
metric có nghĩa
đơn vị đúng
claim đúng với evidence
```

### Error-reduction evidence

Nếu preprocessing/CVD cải thiện:

```text
WER_after < WER_before
```

phải được đo trên paired data.

Nếu không cải thiện:

```text
report NO IMPROVEMENT
```

Không được giấu.

---

# 21. Handoff Anti phải nộp

Tạo file mới dạng:

```text
docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN01_20260916.md
```

Trong đó bắt buộc có:

## 21.1 Summary

Đã làm gì.

## 21.2 Changed files

Liệt kê từng file + lý do.

## 21.3 Requirements traceability

Bảng:

| ID | Requirement | Status | Code | Test | Evidence |
|---|---|---|---|---|---|

## 21.4 Architecture before/after

Không cần hình đẹp; Mermaid/text diagram đủ.

## 21.5 Test commands

Ghi command thật.

## 21.6 Test results

Không ghi “all pass” nếu không có counts.

Ví dụ:

```text
34 passed
0 failed
2 skipped
```

và giải thích skip.

## 21.7 Benchmark

Nếu có empirical run:

- input;
- ground truth;
- engine;
- model;
- preprocessing revision;
- WER/CER;
- QA metrics;
- latency.

## 21.8 Known limitations

Bắt buộc.

## 21.9 OPEN items

Bắt buộc.

## 21.10 SHA-256 manifest

Cho implementation/test/evidence quan trọng của run.

---

# 22. Cách Anti nên chia Run 01

Không làm tất cả cùng lúc.

### Phase 1 — Pipeline correctness

```text
capture/upload
→ preserve original
→ canonicalize
→ QA
→ reject/pass
→ ASR
```

### Phase 2 — QA metrics

```text
clipping
silence/speech
noise/SNR estimate
```

### Phase 3 — Provider/CVD evidence

```text
word confidence contract
segment evidence
timestamp contract
```

### Phase 4 — Benchmark

```text
paired clean/noisy
before/after
```

Nếu Phase 1 chưa đúng thì không nhảy thẳng Phase 4 để làm biểu đồ.

---

# 23. Quy tắc báo cáo với Leader

Anti phải báo trạng thái theo format:

```text
IMPLEMENTED:
- ...

TESTED:
- ...

OPEN:
- ...

BLOCKED:
- ...

RISKS:
- ...
```

Không dùng các cụm:

```text
fully fixed
production ready
100% accurate
all issues resolved
```

trừ khi evidence thực sự đủ.

---

# 24. Leader review criteria

Astra sẽ review theo thứ tự:

```text
1. Architecture
2. Data provenance
3. Audio measurement validity
4. Fail-closed behavior
5. Provider contract correctness
6. Tests
7. Benchmark methodology
8. Claimed improvement
9. Maintainability
10. Scope discipline
```

Test pass không đồng nghĩa auto-approve.

Một implementation có thể:

```text
100% tests PASS
```

nhưng vẫn bị REQUEST CHANGES nếu test chứng minh sai requirement.

---

# 25. Quyết định thiết kế cần nhớ

SEAP không phải app transcription thuần túy.

SEAP sử dụng audio để tạo **evidence đánh giá thuyết trình**.

Vì vậy phải luôn tách:

```text
AUDIO FOR EVIDENCE
```

và:

```text
AUDIO OPTIMIZED FOR ASR
```

Nếu một preprocessing step làm ASR tốt hơn nhưng phá đặc trưng cần cho rubric, chỉ được áp dụng trên derivative, không áp dụng lên evidence source.

Đây là invariant cấp kiến trúc.

---

# 26. Assignment priority

## P0 — làm trước

1. Nối Audio QA vào real mic/upload path.
2. Canonicalize audio có provenance.
3. PASS/WARN/REJECT policy.
4. Fix clipping semantics.
5. Không claim SNR giả.
6. Bỏ dependency bắt buộc vào word probability.
7. Fail-closed tests.

## P1 — sau P0

8. Segment anomaly evidence.
9. Timestamp coordinate contract.
10. Risk-ranked challenger.
11. Challenger consistency checks.
12. Paired benchmark.

## P2 — sau khi measurement ổn

13. Denoise/enhancement experiment.
14. Real-time UX meter nâng cao.
15. Model routing optimization.
16. Calibration trên corpus nhiều speaker/device/noise.

---

# 27. Final instruction to Anti

**Không tối ưu thứ chưa đo được.  
Không sửa transcript bằng evidence không tồn tại.  
Không sửa audio gốc để làm đẹp kết quả.  
Không đổi định nghĩa metric để làm benchmark đẹp hơn.  
Không viết claim vượt quá implementation.**

Mục tiêu của Run này không phải tạo một demo “trông thông minh”.

Mục tiêu là tạo một pipeline mà khi hội đồng hỏi:

> “Vì sao em nói công cụ này giúp giảm sai số khi thu giọng?”

SEAP có thể trả lời bằng:

```text
audio gốc
→ measurement
→ policy
→ transformation có provenance
→ ASR before
→ ASR after
→ WER/CER paired benchmark
→ audit trail
```

và mỗi bước đều kiểm chứng được.

---

**Leader status:** ASSIGNED  
**Implementation owner:** Anti  
**Review owner:** Astra  
**Acceptance:** Evidence-based only
