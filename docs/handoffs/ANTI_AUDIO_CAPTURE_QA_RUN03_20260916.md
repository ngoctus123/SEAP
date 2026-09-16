# BÁO CÁO BÀN GIAO KỸ THUẬT RUN 03 — SEAP AUDIO CAPTURE & QA HARNESS

**Dự án:** Speech Evidence Assessment Platform (NCKH_SEAP)  
**Người thực hiện:** Anti (Vai trò: `agency-test-automation-engineer` + `agency-reality-checker`)  
**Người nhận xét duyệt:** Astra  
**Ngày thực hiện:** 16/09/2026  
**Văn bản tiền nhiệm:** `ANTI_AUDIO_CAPTURE_QA_RUN02_20260916.md`  
**Căn cứ đánh giá:** `ASTRA_AUDIO_CAPTURE_QA_RUN02_REVIEW_20260916.md`  
**Trạng thái đề xuất:** Bàn giao Run 03 — Sẵn sàng cho Astra kiểm định độc lập  

---

## 1. Tóm tắt giải quyết toàn bộ 8 phát hiện từ Astra Run 02 Review

| Mã phát hiện | Phân loại | Tóm tắt yêu cầu từ Astra | Trạng thái thực thi Run 03 |
|---|---|---|---|
| **P0-01** | BLOCKER | Cần binary fixture WebM/Opus thực + FFmpeg capability probe thực + decode test thật | **RESOLVED** — Fixture `tests/fixtures/sample_webm_opus.webm` (10,048 bytes), phát hiện FFmpeg 7.1 qua `imageio_ffmpeg`, probe active qua `ffmpeg -decoders` & `-demuxers`, test giải mã thật đạt 16kHz mono PCM16. |
| **P0-02** | BLOCKER | `actual_mime_type = null` gây lỗi JS runtime `.includes()` trên browser | **RESOLVED** — Tách helper `resolveRecordingExtension(actualMime)` trong `demo_app/static/app.js`, fallback an toàn về `'bin'` khi null/undefined. Bổ sung test Node.js tự động trong `tests/test_g0_integrity.py`. |
| **P0-03** | BLOCKER | Mâu thuẫn kích thước file Run 01 (manifest Run 02 ghi 27,249 bytes vs raw disk 17,214 bytes) | **RESOLVED** — Đối soát byte-by-byte trên đĩa: file `ANTI_AUDIO_CAPTURE_QA_RUN01_20260916.md` nguyên vẹn 17,214 bytes, SHA-256 `df1f9454...`. Xác định con số 27,249 trong bảng Run 02 là lỗi typographic; giữ nguyên tính bất biến lịch sử của cả Run 01 và Run 02. |
| **P1-01** | BLOCKER | Demo live path gọi trực tiếp `make_groq_request()` bypass authorization boundary | **RESOLVED** — Định tuyến toàn bộ live transcription qua `GroqAdapter`, kiểm soát phân tầng: `Audio QA -> LiveASRAuthorization -> GroqAdapter -> transport`. Trả 403 `LIVE_ASR_UNAUTHORIZED` khi chưa có consent. |
| **P1-02** | BLOCKER | Malformed timestamp có nguy cơ bị `continue` im lặng và dung sai 50ms | **RESOLVED** — Bỏ dung sai 50ms trong `convert_timestamp_coordinate()` (fail-closed khi diff < 0.0). Khi gặp `ValueError`, `CVDRunner` chuyển `pipeline_status = DEGRADED`, quyết định gán `NEEDS_REVIEW` với rationale `MALFORMED_CHALLENGER_TIMESTAMP`. |
| **P1-03** | FINDING | Thuật toán Risk-Ranked Top-K chưa có regression test chứng minh thứ tự ưu tiên | **RESOLVED** — Bổ sung `test_risk_ranked_top_k_challenger_selection` trong `test_cvd_runner_offline.py` với 4 token (độ rủi ro khác nhau), budget $K=2$; xác nhận challenger chỉ gọi cho 2 span có rủi ro cao nhất (Token 3 và Token 1). |
| **P1-04** | FINDING | `AudioProvenance.source_format` dùng phần mở rộng file thay vì magic bytes | **RESOLVED** — `source_format` ghi nhận theo định dạng magic bytes thực tế (`audio/webm`, `audio/ogg`, etc.). Bổ sung test kháng spoofing phần mở rộng file trong `test_audio_canonicalize.py`. |
| **P1-05** | FINDING | Downsampling WAV mô tả "band-limited" nhưng thực tế là linear interpolation | **RESOLVED** — Loại bỏ thuật ngữ "band-limited", ghi nhận trung thực hạn chế aliasing của linear interpolation fallback trong docstring và mã nguồn. |

---

## 2. Chi tiết thực thi kỹ thuật từng hạng mục

### 2.1. P0-01: Kiểm thử giải mã WebM/Opus thực tế trên FFmpeg
- **Phát hiện môi trường:** Tìm thấy binary FFmpeg 7.1 đầy đủ (hỗ trợ libopus và matroska/webm demuxer) tại:  
  `C:\Users\WINDOWS\AppData\Local\Python\pythoncore-3.14-64\Lib\site-packages\imageio_ffmpeg\binaries\ffmpeg-win-x86_64-v7.1.exe`.
- **Nâng cấp `src/seap/audio/canonicalize.py`:**
  - Bổ sung hàm `get_ffmpeg_executable()` tìm kiếm theo thứ tự: biến môi trường `FFMPEG_PATH`, thư viện `imageio_ffmpeg.get_ffmpeg_exe()`, và `shutil.which("ffmpeg")`.
  - Hàm `probe_audio_decoder_capabilities()` thực hiện probe chủ động bằng cách thực thi `[ffmpeg, "-decoders"]` và `[ffmpeg, "-demuxers"]`, xác thực sự hiện diện của `opus` decoder và `matroska`/`webm` demuxer trước khi thêm `audio/webm` vào danh sách hỗ trợ.
- **Fixture thực tế:** Tạo binary fixture `tests/fixtures/sample_webm_opus.webm` (10,048 bytes, magic header `1a 45 df a3`).
- **Kiểm thử tự động:** Viết `test_canonicalize_real_webm_opus_fixture_end_to_end()` trong `tests/unit/test_audio_canonicalize.py`, nạp trực tiếp binary fixture, chạy qua tiến trình FFmpeg thật và kiểm chứng đầu ra:
  - Tỷ lệ lấy mẫu: chính xác 16,000 Hz.
  - Số kênh: mono (1 channel).
  - Định dạng: 16-bit PCM WAV (sampwidth = 2).
  - Thời lượng âm thanh: xấp xỉ 1.0 giây (sane duration, non-empty frames > 8,000).

### 2.2. P0-02: Khắc phục lỗi dừng đột ngột (crash) khi `actual_mime_type = null`
- **File sửa đổi:** `demo_app/static/app.js`.
- **Triển khai:**
  - Tách logic phân giải phần mở rộng file thành hàm helper độc lập `resolveRecordingExtension(actualMime)`.
  - Khi `actualMime` là `null`, `undefined` hoặc chuỗi rỗng, hàm trả về phần mở rộng mặc định `'bin'` mà không gọi hàm `.includes()` trên giá trị null.
  - Xuất helper ra `module.exports` để phục vụ tự động hóa kiểm thử.
- **Kiểm thử hồi quy:** Bổ sung `test_g04_frontend_null_mime_safety` trong `tests/test_g0_integrity.py` thực thi qua môi trường Node.js headless, kiểm thử an toàn các trường hợp: `null`, `undefined`, `""`, `audio/webm;codecs=opus`, `audio/ogg`, `audio/mp4`.

### 2.3. P0-03: Báo cáo giải trình sai lệch kích thước file Run 01 & Cam kết bất biến
- **Kiểm tra trạng thái đĩa thực tế:**
  - Đường dẫn: `docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN01_20260916.md`.
  - Dung lượng chính xác: `17,214` bytes.
  - Số dòng: `172` dòng.
  - Mã băm SHA-256: `df1f9454a7ebd3ce064177571fc0999b804122e5d4336efcf568713cfb48660c`.
  - Thời gian sửa đổi cuối cùng (Last Modified): `16/09/2026 11:27:11 AM`.
- **Nguyên nhân sai lệch:** Số liệu `27,249 bytes` trong bảng Manifest của văn bản Run 02 là do lỗi nhập liệu ký tự số trong quá trình soạn thảo tài liệu (typographical error), hoàn toàn không có hành vi chỉnh sửa nội dung file sau thời điểm Run 01.
- **Biện pháp xử lý:** Tuân thủ quy định bảo toàn lịch sử kiểm toán: Không can thiệp sửa đổi các file `ANTI_AUDIO_CAPTURE_QA_RUN01_20260916.md` và `ANTI_AUDIO_CAPTURE_QA_RUN02_20260916.md`. Bảng đối soát trong văn bản Run 03 phản ánh chính xác 100% dung lượng và mã băm thực tế từ đĩa.

### 2.4. P1-01: Thiết lập ranh giới phân quyền & ngân sách cho luồng Live Demo
- **File sửa đổi:** `demo_app/app.py`.
- **Kiến trúc luồng xử lý phân tầng:**
  ```text
  HTTP POST /api/transcribe
         │
         ▼
  1. Chuẩn hoá âm thanh (Canonicalization)
         │
         ▼
  2. Audio QA Gatekeeper (CLIPPING / SNR / DC Offset) ──[Trạng thái REJECT]──► HTTP 422 AUDIO_QA_REJECTED (adapter_calls = 0)
         │
         ▼ [Âm thanh hợp lệ / Warning]
  3. Phân nhánh xử lý:
     ├─ Mẫu Đối Chứng (Fixture SHA-256 verified) ──► Phục vụ dữ liệu giả lập có kiểm chứng (is_simulation = true)
     └─ Âm thanh trực tiếp (Live audio):
           │
           ├─ Kiểm tra khóa API ──[Thiếu API Key]──► HTTP 422 LIVE_ASR_KEY_MISSING (adapter_calls = 0)
           │
           ├─ Kiểm tra ủy quyền ──[Chưa đồng thuận]──► HTTP 403 LIVE_ASR_UNAUTHORIZED (adapter_calls = 0)
           │
           └─ Khởi tạo GroqAdapter(api_key, live_authorized=True) ──► Gọi mạng Groq Whisper Large-v3-Turbo
  ```
- **Kiểm thử tự động:**
  - Bổ sung `test_groq_adapter_unauthorized_zero_transport_calls` trong `tests/unit/test_cvd_provider_hardening.py`: Khẳng định `GroqAdapter` kích hoạt ngoại lệ 403 khi `live_authorized=False` mà không sinh ra bất kỳ lệnh gọi HTTP nào (`mock_transport.call_count == 0`).
  - Bổ sung `test_demo_app_handler_live_unauthorized_returns_403_and_zero_transport_calls` trong `tests/unit/test_cvd_provider_hardening.py`: Khẳng định handler từ chối yêu cầu thiếu ủy quyền với HTTP 403 `LIVE_ASR_UNAUTHORIZED` và 0 cuộc gọi mạng.

### 2.5. P1-02: Khắc phục bỏ qua timestamp lỗi & Xử lý suy thoái có cấu trúc
- **File sửa đổi:** `src/seap/voice/contracts.py` và `src/seap/voice/runner.py`.
- **Triển khai:**
  - Trong `convert_timestamp_coordinate`: Loại bỏ ngưỡng dung sai 50ms; bất kỳ chênh lệch âm nào (`diff < 0.0`) đều lập tức phát sinh `ValueError`.
  - Trong `CVDRunner.process`: Khi xảy ra `ValueError` trong quá trình quy đổi tọa độ mốc thời gian:
    - Chuyển `pipeline_status = PipelineStatus.DEGRADED`.
    - Ghi nhận `degradation_reason = f"MALFORMED_CHALLENGER_TIMESTAMP: {err}"`.
    - Thiết lập quyết định cho span: `status = DecisionStatus.NEEDS_REVIEW`, `rationale = MALFORMED_CHALLENGER_TIMESTAMP`, `selected_text = baseline_text`, giữ nguyên bản ghi thô và tuyệt đối không thực hiện thay thế từ tự động vào transcript.
- **Kiểm thử hồi quy:** Bổ sung `test_malformed_challenger_timestamp_degrades_pipeline_and_sets_needs_review` trong `tests/unit/test_cvd_runner_offline.py`.

### 2.6. P1-03: Kiểm chứng hồi quy thuật toán Risk-Ranked Top-K
- **File sửa đổi:** `tests/unit/test_cvd_runner_offline.py`.
- **Mô hình kịch bản kiểm thử:**
  - Thiết lập baseline gồm 4 token với các mức rủi ro phân hóa:
    - Token 0 (`"the"`): Rủi ro thấp (low confidence nhẹ = 0.74, không glossary, không dị thường).
    - Token 1 (`"protocol"`): Rủi ro cao (nằm trong danh mục thuật ngữ chuyên ngành `glossary=["protocol"]`).
    - Token 2 (`"weather"`): Rủi ro trung bình (từ đồng âm homophone `"weather"` / `"whether"`).
    - Token 3 (`"data"`): Rủi ro rất cao (nằm trong đoạn âm thanh dị thường: `avg_logprob = -1.5`, `no_speech_prob = 0.7`, `compression_ratio = 2.5`).
  - Cấu hình ngân sách: `session_budget_calls = 3` (tương đương 1 baseline + ngân sách tối đa $K=2$ challenger).
  - Kết quả kiểm chứng:
    - Challenger được gọi chính xác cho 2 span có rủi ro cao nhất (Token 3 và Token 1).
    - Token 0 và Token 2 xuất hiện trước theo thời gian nhưng có điểm rủi ro thấp hơn nên bị chặn lại theo chính sách trần ngân sách (`BUDGET_CAP_REACHED`), chuyển sang `NEEDS_REVIEW`.

### 2.7. P1-04: Xác thực nguồn gốc (Provenance) theo định dạng bytes quan sát được
- **File sửa đổi:** `src/seap/audio/canonicalize.py`.
- **Triển khai:**
  - `AudioProvenance.source_format` được gán trực tiếp từ định dạng container phát hiện qua magic bytes (`"audio/webm"`, `"audio/ogg"`, v.v.), loại bỏ sự phụ thuộc vào đuôi mở rộng file (`ext.lstrip(".")`).
  - Ghi nhận phần mở rộng file do client khai báo dưới dạng trường dữ liệu ngữ cảnh `declared_filename` và `declared_extension` trong các bước xử lý `processing_steps`.
- **Kiểm thử tự động:** Bổ sung `test_canonicalize_source_format_truth_ignores_spoofed_filename_extension` trong `tests/unit/test_audio_canonicalize.py`, kiểm thử tệp WebM được cố ý đổi tên thành `spoofed_as_wav.wav`, kết quả provenance xác nhận chính xác `source_format = "audio/webm"`.

### 2.8. P1-05: Đính chính hạn chế bộ lọc chống chồng phổ (Anti-Aliasing)
- **File sửa đổi:** `src/seap/audio/canonicalize.py`.
- **Chi tiết kỹ thuật:**
  - Loại bỏ hoàn toàn cụm từ "band-limited" khỏi docstring của hàm `resample_pcm_16bit`.
  - Bổ sung chú thích minh bạch: Hàm Python fallback sử dụng phép nội suy tuyến tính (linear interpolation), không tích hợp bộ lọc thông thấp (low-pass filter) nên có nguy cơ xuất hiện hiện tượng chồng phổ (aliasing) khi hạ tỷ lệ lấy mẫu từ tần số cao (ví dụ: 48 kHz xuống 16 kHz).
  - Đối với các môi trường có sẵn FFmpeg, quy trình canonicalize ưu tiên điều phối qua bộ xử lý `swresample`/`soxr` để đảm bảo chất lượng chuyển đổi tỷ lệ mẫu đạt chuẩn đa pha (polyphase sinc filtering).

---

## 3. Bằng chứng thực thi kiểm thử (Test Execution Evidence)

Dữ liệu thực thi được lưu vết tự động tại:
- `tests/evidence/run03_test_execution_record.txt`
- `tests/evidence/run03_test_execution_record.json`

### Tóm tắt kết quả chạy kiểm thử toàn bộ Workspace
- **Lệnh thực thi:** `python tools/record_run03_evidence.py`
- **Môi trường:** Python 3.14.5, Windows 10 (10.0.19045)
- **Tổng số ca kiểm thử:** **225 tests**
- **Kết quả:** **209 Passed, 16 Skipped, 0 Failed, 0 Errored**
- **Thời gian thực thi:** 15.439 giây
- **Chi tiết 16 ca Skipped:** Toàn bộ 16 ca kiểm thử tích hợp (integration tests) thuộc module `test_g1_auth_rls_integration.py` và `test_g1_pg_broker_integration.py` được đánh dấu skip có điều kiện rõ ràng do môi trường máy trạm độc lập hiện tại chưa khởi động dịch vụ cơ sở dữ liệu PostgreSQL và hàng đợi RabbitMQ ngoài. Toàn bộ các kiểm thử đơn vị nội tại (unit tests) và kiểm thử toàn vẹn (integrity tests) đều đạt trạng thái PASSED.

---

## 4. Bảng đối soát mã băm và kích thước tệp (SHA-256 Manifest)

Bảng kê khai toàn vẹn dữ liệu được trích xuất trực tiếp từ hệ thống tập tin đĩa tại thời điểm hoàn tất Run 03:

| Tệp tin | Kích thước (Bytes) | Số dòng | Mã băm SHA-256 | Trạng thái bảo toàn |
|---|---|---|---|---|
| `docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN01_20260916.md` | 17,214 | 172 | `df1f9454a7ebd3ce064177571fc0999b804122e5d4336efcf568713cfb48660c` | Bất biến (Không chỉnh sửa) |
| `docs/handoffs/ANTI_AUDIO_CAPTURE_QA_RUN02_20260916.md` | 18,597 | 210 | `9bc6d6a5ca30e40b30b2759a2e0c95daf4fb885f5fe5a0c41d02ffc03eaec6f8` | Bất biến (Không chỉnh sửa) |
| `docs/handoffs/ASTRA_AUDIO_CAPTURE_QA_RUN01_REVIEW_20260916.md` | 18,114 | 881 | `6ee1ccf96e2266a48072c26f1452c9b80829eefdb9b9d738b82e7f84664f90b4` | Bất biến (Đồng bộ từ reviewer) |
| `docs/handoffs/ASTRA_AUDIO_CAPTURE_QA_RUN02_REVIEW_20260916.md` | 14,829 | 712 | `89851871a48f197a44834fa8ab01f57971a716b0cea8ca00ebcb94073d85315b` | Bất biến (Đồng bộ từ reviewer) |
| `tests/fixtures/sample_webm_opus.webm` | 10,048 | N/A | `cb1d448cbea5c3d87745a16fcc1e523221ecfd9e1dc00b71ef8ed8046750f210` | Tạo mới (Fixture nhị phân thực tế) |
| `tests/evidence/run02_test_execution_record.txt` | 44,911 | 347 | `dcb6293c803b7f0bad823b0f362329878922846d54d504a2d3b496edee71c49b` | Bất biến (Bằng chứng Run 02) |
| `tests/evidence/run03_test_execution_record.txt` | 46,930 | 362 | `73e522cc3df90f7dd1b140ef3c35a2333b79ebd0b54dfaa8b0feb0b0e8879eaa` | Tạo mới (Bằng chứng Run 03) |
| `tests/evidence/run03_test_execution_record.json` | 47,101 | 16 | `a13e269075977b3377cc63b1b876f50e86fc58614693a2163feeffd8cfd08d57` | Tạo mới (Bằng chứng JSON Run 03) |
| `src/seap/audio/canonicalize.py` | 17,019 | 442 | `6d70f6596870423b7661f1bd006cbc94e825a34e1661316e244515fcc6bf408e` | Cập nhật theo P0-01, P1-04, P1-05 |
| `src/seap/voice/contracts.py` | 13,124 | 357 | `b790997942c28f50f392ddb23631215c0aeb0b65b1f32c8cb4b0c5b4003534e9` | Cập nhật theo P1-02 |
| `src/seap/voice/runner.py` | 39,458 | 864 | `70b5e647bd7079b8ec838f40fe3fa20974c190be7ff7a7a5fda4e11668011545` | Cập nhật theo P1-02 |
| `src/seap/voice/groq_adapter.py` | 11,464 | 295 | `f0d7a0614019ad371d0b4f57f61e68656af0994816211032e7d99b5abeb13c20` | Cập nhật theo P1-02 |
| `demo_app/app.py` | 21,762 | 422 | `23a3efc490d00cc0fcdbb362aafa08c39f5c3aa98ff27998fff86437e41b3ae0` | Cập nhật theo P1-01 |
| `demo_app/static/app.js` | 26,445 | 616 | `593ac126bf4e29baa9d3b30b24107a9cbf4f4725a3c6eae25dae8ad252836f1a` | Cập nhật theo P0-02 |

---

## 5. Kết luận & Đề xuất nghiệm thu

1. Toàn bộ 8 hạng mục tồn đọng từ đợt đánh giá Run 02 đã được xử lý tận gốc bằng mã nguồn thực tế và kiểm chứng bằng các ca kiểm thử hồi quy nghiêm ngặt.
2. Không còn bất kỳ tuyên bố khoa học nào vượt quá phạm vi bằng chứng thực nghiệm: các chỉ số chưa đo đạc (WER, CER, độ bất định SNR) tiếp tục được giữ nguyên trạng thái `null` hoặc ghi chú rõ ràng là giá trị ước lượng chưa hiệu chuẩn (uncalibrated proxy).
3. Đề nghị reviewer Astra tiến hành quy trình rà soát độc lập cho **Run 03**.
