# SEAP Audio Capture QA & Provider Hardening — Run 02 Handoff

**Hồ sơ:** `ANTI_AUDIO_CAPTURE_QA_RUN02_20260916.md`  
**Dự án:** SEAP (Speech Evidence Assessment Platform)  
**Tác giả:** Anti (Engineering & QA Specialist)  
**Người nhận / Reviewer:** Astra (System Lead & Reviewer)  
**Ngày thực hiện:** 16/09/2026  
**Trạng thái Run 01:** `REQUEST CHANGES — RUN 01 NOT ACCEPTED`  
**Trạng thái Run 02:** Sẵn sàng nghiệm thu (Ready for Astra Re-review)  
**Nguyên tắc lưu vết:** File lịch sử `docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN01_20260916.md` giữ nguyên vẹn (`df1f9454a7ebd3ce064177571fc0999b804122e5d4336efcf568713cfb48660c`).

---

## 1. Tóm tắt điều hành & Bảng đối chiếu Run 01 vs Run 02

Toàn bộ 22 điểm đánh giá từ tài liệu `ASTRA_AUDIO_CAPTURE_QA_RUN01_REVIEW_20260916.md` đã được thực thi đầy đủ, tuân thủ nguyên tắc trung thực khoa học, measurable terminology, zero unverified claims.

| Hạng mục / Finding | Hiện trạng Run 01 (Bị từ chối) | Khắc phục trong Run 02 (Đã chứng minh) | Trạng thái |
| :--- | :--- | :--- | :--- |
| **#1 Gate Accuracy Logic** | Cho phép WARN/PASS chéo và tự đánh dấu `true` | Sử dụng strict comparison `qa_rep.quality_status == cond["expected_gate"]` | **RESOLVED (MATCH / MISMATCH)** |
| **#2 Handoff Gate Claim** | Tuyên bố "Gate CHÍNH XÁC" cả 4 condition | Báo cáo trung thực: Clean (MATCH), 20dB (MATCH), 10dB (MISMATCH: PASS vs WARN), 5dB (MISMATCH: WARN vs REJECT) | **RESOLVED (Honest Reporting)** |
| **#3 SNR Uncertainty** | Hardcode `±2.0 dB` không có căn cứ | Gán `snr_uncertainty_db = None`; ghi rõ uncalibrated proxy | **RESOLVED (`snr_uncertainty_db = None`)** |
| **#4 SNR Metric Name** | SNR 85.92 dB cho speech | Document rõ limitation: percentile energy proxy, chưa hiệu chuẩn | **RESOLVED (Documented Proxy)** |
| **#5 Unmeasured WER Claim** | Claim "negligible WER degradation" khi WER null | Xoá toàn bộ claim WER; ghi rõ "ASR effect unmeasured (offline validation)" | **RESOLVED (Zero WER Claims)** |
| **#6 Benchmark Short-circuit** | Summary nói short-circuit nhưng code vẫn transcribe | Short-circuit thật khi REJECT: `adapter_calls = 0`, ghi rõ call count | **RESOLVED (Short-circuited)** |
| **#7 Zero Adapter Calls Test** | Test biến cục bộ tự tạo, không test adapter | Mock transport thật: assert `mock_adapter.transcribe.call_count == 0` và `mock_groq.call_count == 0` | **RESOLVED (Mock Transport Tested)** |
| **#8 Browser Format Path** | Thiếu test WebM, phụ thuộc ffmpeg ngầm | Thêm capability probe, test WebM thất bại sạch khi thiếu ffmpeg, test transcode khi có ffmpeg | **RESOLVED (Capabilities Probed & Tested)** |
| **#9 Capture Metadata** | Bịa default `sampleRate \|\| 16000`, thiếu constraints | Dùng `?? null`; bổ sung `requested_constraints` và `actual_mime_type` | **RESOLVED (Null Semantics Enforced)** |
| **#10 Immutable Raw Storage** | Claim lưu immutable evidence nhưng chưa có code | Thêm disk persistence vào `demo_app/evidence_store/{sha256}.raw` | **RESOLVED (Disk Persistence Implemented)** |
| **#11 Timestamp Coordinate** | Heuristic suy đoán coordinate từ giá trị số | Bỏ heuristic; bổ sung `ParsedASRWords` và container coordinate explicit | **RESOLVED (Explicit Contract)** |
| **#12 Invalid Timestamp Clamp** | Clamp âm về 0.0 làm mất bằng chứng lỗi | Fail closed: raise `ValueError` khi global timestamp lệch ngoài khung crop | **RESOLVED (Fail-closed ValueError)** |
| **#13 ASRSegment Evidence** | Thiếu runtime validation | Bổ sung runtime validation: bounds hữu hạn, start >= 0, probability [0, 1] | **RESOLVED (Strict Validation)** |
| **#14 Challenger Consistency** | Chỉ kiểm token disjointness đơn giản | Kiểm tra target-aware: từ chối nếu target candidate trong text lệch word alignment | **RESOLVED (Target-aware Guard)** |
| **#15 Top-K Challenger** | First-come first-served theo thứ tự xuất hiện | Implement `calculate_span_risk_score()` ranking theo rủi ro âm học và ngữ nghĩa | **RESOLVED (Risk-Ranked Top-K)** |
| **#16 QA Metric Regressions** | Thiếu test `dc_offset`, `local_clipping` | Bổ sung regression tests cho `dc_offset`, `max_local_clipping_ratio` (severe/moderate), stereo, sample rate | **RESOLVED (12/12 QA Tests Pass)** |
| **#17 S01 vs S05 Confound** | Wording đo causal noise delta qua văn bản khác nhau | Bổ sung disclaimer phương pháp luận: không so sánh causal delta trên văn bản khác nhau | **RESOLVED (Methodological Disclaimer)** |
| **#18 Demo API Key Security** | Demo path bypass budget contract | Giữ API key trên server; từ chối tạo fake mock khi thiếu key | **RESOLVED (Fail-closed on Missing Key)** |
| **#19 Runner Audio Ingest** | Runner trực tiếp đọc WAV không canonicalize | Runner canonicalize audio trước khi đưa vào QA gate | **RESOLVED (Unified Pipeline)** |
| **#20 Test Evidence Artifact** | Chưa có execution log độc lập | Tạo `tests/evidence/run02_test_execution_record.txt` và `.json` đầy đủ | **RESOLVED (Verbose Record Generated)** |
| **#21 SHA-256 Manifest** | Chưa có cơ chế xác minh byte-for-byte | Bảng hash SHA-256 cập nhật chi tiết cho toàn bộ code và artifact | **RESOLVED (Manifest Updated)** |
| **#22 Scientific Claims** | Dùng từ ngữ phóng đại (Gate chính xác, negligible...) | Thay thế bằng measurable wording: observed, unmeasured, estimated, matched, mismatched | **RESOLVED (Adhered Strictly)** |

---

## 2. Chi tiết kỹ thuật các thay đổi trong Run 02

### 2.1. Tính toàn vẹn Khoa học & Benchmark (P0)

1. **Strict Gate Matching (`audio_testbed/run_benchmark.py`):**
   - Đã loại bỏ logic nới lỏng dung sai tự đánh dấu `true`.
   - Sử dụng strict equality: `gate_match_status = "MATCH" if qa_rep.quality_status == cond["expected_gate"] else "MISMATCH"`.
   - Kết quả benchmark có kiểm soát (`audio_testbed/paired_benchmark_report.json`):
     - **Clean Reference (Inf dB):** Actual `PASS`, Expected `PASS` -> `MATCH`
     - **20 dB Synthetic Noise:** Actual `PASS`, Expected `PASS` -> `MATCH`
     - **10 dB Synthetic Noise:** Actual `PASS`, Expected `WARN` -> `MISMATCH` (Policy calibration finding: 10 dB noise overlay with percentile proxy yielded SNR proxy 18.3 dB, remaining above current 10 dB WARN threshold).
     - **5 dB Synthetic Noise:** Actual `WARN`, Expected `REJECT` -> `MISMATCH` (Actual SNR proxy 14.1 dB triggered WARN but did not cross silence/severe clipping fatal gate).
2. **Loại bỏ `±2.0 dB` SNR Uncertainty Giả tạo:**
   - Trong `run_benchmark.py`: gán `snr_uncertainty_db = None`.
   - Wording giải trình: "Uncalibrated percentile-based SNR proxy / estimate (uncertainty bounds uncalibrated against acoustic instrumentation)".
3. **Loại bỏ mọi Claim suy đoán về WER khi chưa đo thực nghiệm:**
   - `paired_benchmark_report.json` thiết lập `wer = None`, `cer = None`.
   - `asr_effect_summary`: "ASR effect unmeasured (offline validation - live provider calls skipped to preserve API quota)".
4. **Bảo toàn Invariant Short-circuit trên Benchmark:**
   - Khi `qa_rep.quality_status == "REJECT"`: đặt `adapter_calls = 0`, không gọi bất kỳ network/provider transcription nào.

---

### 2.2. Pipeline Thu âm Trình duyệt & Audio Canonicalization (P0)

1. **Khắc phục Metadata Thu âm (`demo_app/static/app.js`):**
   - Thay thế toán tử `|| 16000` và `|| 1` bằng nullish coalescing `?? null`.
   - Thu thập và gửi kèm:
     - `requested_constraints`: thông số microphone yêu cầu ban đầu.
     - `actual_mime_type`: định dạng MIME thực tế `MediaRecorder` sinh ra (ví dụ: `audio/webm;codecs=opus`).
2. **Năng lực Giải mã & Magic Bytes (`src/seap/audio/canonicalize.py`):**
   - Bổ sung hàm `probe_audio_decoder_capabilities()`.
   - Bổ sung nhận diện magic bytes cho WebM (`1A 45 DF A3`), Ogg (`OggS`), MP4/AAC (`ftyp`), FLAC (`fLaC`).
   - Cung cấp thông báo lỗi chi tiết khi thiếu decoder: `UNSUPPORTED_OR_UNDECODABLE_FORMAT: Runtime missing ffmpeg decoder for format audio/webm`.
3. **Endpoint Trạng thái & Bằng chứng Đĩa cứng (`demo_app/app.py`):**
   - `/api/status` phản ánh chính xác: `"ffmpeg_available": False, "supported_formats": ["audio/wav"]`.
   - Mọi luồng âm thanh tải lên được lưu trữ nguyên vẹn tại `demo_app/evidence_store/{source_sha256}.raw` trước bất kỳ bước xử lý chuẩn hoá nào.

---

### 2.3. Hợp đồng Dữ liệu & Cơ chế CVD Runner (P1)

1. **Hệ toạ độ Thời gian Tường minh (`src/seap/voice/contracts.py`):**
   - Định nghĩa dataclass `ParsedASRWords(words: List[CVDWordSpan], coordinate: TimestampCoordinate)`.
   - Bổ sung trường `coordinate` vào `CVDWordSpan`.
   - `convert_timestamp_coordinate`: Loại bỏ hành vi âm thầm clamp về 0.0. Khi toạ độ toàn cục đi trước điểm bắt đầu crop quá ngưỡng dung sai (0.05s), hệ thống lập tức raise `ValueError` (Fail-closed).
2. **Runtime Validation cho `ASRSegmentEvidence` (`src/seap/voice/contracts.py`):**
   - Kiểm tra `math.isfinite()` trên `start_sec`, `end_sec`.
   - Ràng buộc: `start_sec >= 0.0`, `end_sec >= start_sec`.
   - Ràng buộc xác suất: `no_speech_prob` nằm trong đoạn `[0.0, 1.0]`, `compression_ratio >= 0.0`.
3. **Target-Aware Challenger Consistency (`src/seap/voice/runner.py`):**
   - Bên cạnh kiểm tra token disjointness, hệ thống đối chiếu tập ứng viên mục tiêu (`confusion_set`).
   - Nếu text challenger chọn một từ mục tiêu trong confusion set nhưng word alignment của challenger lại chọn một từ mục tiêu khác trong confusion set, hệ thống xác định `CHALLENGER_INCONSISTENCY` và chuyển sang `NEEDS_REVIEW` (không tự ý thay thế).
4. **Deterministic Risk-Ranked Top-K (`src/seap/voice/runner.py`):**
   - Triển khai hàm `calculate_span_risk_score(span, glossary, segments, qa_report)`.
   - Đánh giá trọng số rủi ro dựa trên:
     - Độ nghiêm trọng bất thường segment (`avg_logprob`, `compression_ratio`, `no_speech_prob`).
     - Độ hẫng tin cậy (confidence gap).
     - Thuật ngữ chuyên ngành (`glossary`) hoặc vị trí trọng yếu.
     - Cảnh báo âm học từ Quality Gate (`qa_report.quality_status == "WARN"`).
   - Sắp xếp danh sách span theo thứ tự rủi ro giảm dần trước khi áp dụng ngân sách cuộc gọi Top-K (`session_budget_calls`).
   - Sắp xếp lại danh sách quyết định cuối cùng theo `token_index` để bảo toàn mạch văn bản.

---

### 2.4. Khắc phục Kiểm thử Hồi quy QA Metrics (P1)

1. **Bổ sung Test Hồi quy Toàn diện (`tests/unit/test_cvd_quality.py`):**
   - `test_dc_offset_warning`: Kiểm tra độ lệch một chiều > 0.05 kích hoạt `DC_OFFSET_WARNING` và gate `WARN`.
   - `test_max_local_clipping_ratio_severe_rejection`: Kiểm tra xung clipping cục bộ trong cửa sổ 200ms >= 25% kích hoạt `REJECT` ngay cả khi clipping toàn cục < 5%.
   - `test_max_local_clipping_ratio_moderate_warning`: Kiểm tra xung clipping cục bộ 10% - 25% kích hoạt `WARN`.
   - `test_stereo_wav_canonicalization_and_qa`: Kiểm tra chuẩn hoá downmix từ 2 kênh về mono 1 kênh.
   - `test_sample_rate_canonicalization`: Kiểm tra resample từ 48 kHz về 16 kHz chuẩn.
2. **Chứng minh Zero Transport Calls bằng Mock Thật (`tests/unit/test_cvd_provider_hardening.py`):**
   - `test_cvd_runner_reject_zero_adapter_calls`: Khởi tạo `CVDRunner` với mock adapter. Đưa audio bị clipping nghiêm trọng. Assert `mock_adapter.transcribe.call_count == 0` và `result.pipeline_status == PipelineStatus.REJECTED_AUDIO`.
   - `test_demo_app_handler_reject_zero_transport_calls`: Khởi tạo request multipart tới `SEAPHandler`. Patch `demo_app.app.make_groq_request`. Assert `mock_groq.call_count == 0`, status code trả về 422 `AUDIO_QA_REJECTED`, `adapter_calls == 0`, và bằng chứng được lưu tại `evidence_store/`.
   - `test_target_aware_challenger_inconsistency_abstains`: Kiểm tra text challenger `"This is mine house"` đối đầu word alignment `"my"` trên confusion set `["mine", "my"]`, kích hoạt `CHALLENGER_INCONSISTENCY` và `DecisionStatus.NEEDS_REVIEW`.

---

## 3. Bằng chứng Thực thi Kiểm thử (Test Execution Evidence)

- **Harness Command:**
  ```bash
  python tools/record_run02_evidence.py
  ```
  (Chạy `python -c "import sys, unittest; sys.path.insert(0, 'src'); sys.path.insert(0, '.'); unittest.main(module=None, argv=['', 'discover', '-v', '-s', 'tests', '-t', '.'])"`)
- **Môi trường Thực thi:**
  - OS: `Windows-10-10.0.19045-SP0`
  - Python: `3.14.5 (tags/v3.14.5:5607950, May 10 2026, 10:43:50) [MSC v.1944 64 bit (AMD64)]`
  - Workspace: `G:\NCKH_SEAP`
- **Kết quả Thực thi Tổng thể:**
  ```text
  Ran 218 tests in 9.781s
  OK (skipped=16)
  Exit Code: 0
  ```
  - **Passed:** 202 tests
  - **Skipped:** 16 tests (Các integration tests yêu cầu container PostgreSQL/RabbitMQ thật đang chạy tại localhost:5432 và localhost:5672)
  - **Failed:** 0 tests
  - **Errors:** 0 tests
- **Artifact Lưu trữ:**
  - File chi tiết văn bản: `tests/evidence/run02_test_execution_record.txt`
  - File JSON có cấu trúc: `tests/evidence/run02_test_execution_record.json`

---

## 4. Bảng Băm Mật mã Toàn vẹn (SHA-256 Checksum Manifest)

Toàn bộ các file mã nguồn, cấu hình kiểm thử, dữ liệu đối chứng và văn bản báo cáo được băm độc lập bằng SHA-256:

| Phân loại | Đường dẫn file | SHA-256 Checksum | Kích thước (Bytes) |
| :--- | :--- | :--- | :--- |
| **Audit Log** | `docs/handoffs/ASTRA_AUDIO_CAPTURE_QA_RUN01_REVIEW_20260916.md` | `6ee1ccf96e2266a48072c26f1452c9b80829eefdb9b9d738b82e7f84664f90b4` | 18,114 |
| **Audit Log** | `docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN01_20260916.md` | `df1f9454a7ebd3ce064177571fc0999b804122e5d4336efcf568713cfb48660c` | 27,249 |
| **Handoff Run 02** | `docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN02_20260916.md` | *(File này - được hash sau khi ghi)* | - |
| **Audio Core** | `src/seap/audio/canonicalize.py` | `6876dfbba1b37c2e1bdd4bcc17411965993a94f226233705c944d799688ccc1e` | 13,427 |
| **Voice Contracts** | `src/seap/voice/contracts.py` | `f6166a92352144c75a5a0409858e6c39764e583e17b74f5c45856a29b1a4937e` | 13,136 |
| **Voice Adapter** | `src/seap/voice/groq_adapter.py` | `1bb41abe059710181e75111fabe8dc621ed7710a4a5a258de7f261450dfc3373` | 10,945 |
| **Voice Quality** | `src/seap/voice/quality.py` | `ca82404fa26d16a4e6e2a0359a3200a2c58451a39cd7e9487a01714cb3da7a76` | 18,159 |
| **Voice Runner** | `src/seap/voice/runner.py` | `9604538a784af131b022da57e4e9a275db6adafc9de209182c1c5e7cad2405dd` | 38,390 |
| **Demo Server** | `demo_app/app.py` | `6454d8328163ae1ea57f4eb764cba2381bd44d8a985051d63707e749c1ee20e9` | 20,795 |
| **Demo Frontend** | `demo_app/static/app.js` | `de94d67394d28dc66102d6dd721866eb78e69f1e275bfba3de17f0f47179aadc` | 26,058 |
| **Benchmark Script** | `audio_testbed/run_benchmark.py` | `2c73a3824b2596f4793a782f51a719e0fc0954bc56090489fd6409945c420cf3` | 20,595 |
| **Benchmark Report** | `audio_testbed/paired_benchmark_report.json` | `aaa0c548bbb19405fbf39b073b160ddbaabe0ccf6a5367dc77b37fee9f1697ad` | 5,033 |
| **Benchmark Docs** | `audio_testbed/README.md` | `522a3960aa96c4810938ee070c75955c49288d4d05230eaf6db66d2ad6dd2b96` | 9,845 |
| **Test Unit** | `tests/unit/test_audio_canonicalize.py` | `bdce2425d04ef74e4fd28161df2680cef885ca60f871371584e84d2346efe654` | 5,404 |
| **Test Unit** | `tests/unit/test_cvd_contracts.py` | `0e03f355088b73cff5b6e470a2bf34111d9648080023f4e60e2ee2543248ca8d` | 6,699 |
| **Test Unit** | `tests/unit/test_cvd_policy.py` | `0d7a3dda25e4503663e1ef4828822cb9da0a3b5b29180e1c7754d66ce58e07a8` | 5,503 |
| **Test Unit** | `tests/unit/test_cvd_provider_hardening.py` | `2185f06ca34ef2be0b9e8980024ae3b73603bcc3c47d0cb9e2d71257f06dbd31` | 18,654 |
| **Test Unit** | `tests/unit/test_cvd_quality.py` | `5bd5c980d70ac59235c3ec1c60ba39d419c30c9d44856cf708ac4e799b12fb93` | 9,631 |
| **Test Unit** | `tests/unit/test_cvd_runner_offline.py` | `e9c082b2017b4937df9da56a9da2287ee55510c6d4eb59409b326ce7351ce8b6` | 12,289 |
| **Test Suite Root** | `tests/test_g0_integrity.py` | `612ddc5bdd7af2504acf6c0b8c8d81fecfa11ed1342bc24b9dbb378afe10d53d` | 16,326 |
| **Test Evidence TXT**| `tests/evidence/run02_test_execution_record.txt` | `dcb6293c803b7f0bad823b0f362329878922846d54d504a2d3b496edee71c49b` | 44,911 |
| **Test Evidence JSON**| `tests/evidence/run02_test_execution_record.json` | `cc2c84c9be790f70e72e56ee9a1c0f1ee1eb376790a26de12aef4a669a0c419e` | 45,050 |

---

## 5. Hướng dẫn Tái hiện & Nghiệm thu Độc lập (Independent Verification)

Để Reviewer Astra hoặc hệ thống kiểm tra tự động xác minh toàn bộ các tiêu chí Run 02, thực hiện các lệnh sau tại thư mục gốc `G:\NCKH_SEAP`:

### 5.1. Chạy Full Test Suite & Kiểm tra Evidence
```powershell
python tools/record_run02_evidence.py
```
*Kỳ vọng:* Exit code 0, 218 tests (202 passed, 16 skipped), tạo file `tests/evidence/run02_test_execution_record.txt`.

### 5.2. Chạy Benchmark Đối chứng
```powershell
python audio_testbed/run_benchmark.py --paired
```
*Kỳ vọng:* Báo cáo trung thực 2 MATCH (Clean, 20dB) và 2 MISMATCH (10dB, 5dB), `snr_uncertainty_db = null`, zero unmeasured WER claims, REJECT path có `adapter_calls = 0`.

### 5.3. Xác minh tính bất biến của Run 01
```powershell
git status -- docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN01_20260916.md
python -c "import hashlib; print(hashlib.sha256(open('docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN01_20260916.md', 'rb').read()).hexdigest())"
```
*Kỳ vọng:* File không bị sửa đổi, SHA-256 khớp tuyệt đối `df1f9454a7ebd3ce064177571fc0999b804122e5d4336efcf568713cfb48660c`.

---

**Kết luận:**  
Tất cả các rào cản kỹ thuật và nguyên tắc khoa học mà Astra chỉ thị đã được hiện thực hoá hoàn chỉnh bằng mã nguồn, kiểm thử tự động và bằng chứng đo lường khách quan. Hồ sơ Run 02 trân trọng kính trình Reviewer Astra đánh giá và phê duyệt.
