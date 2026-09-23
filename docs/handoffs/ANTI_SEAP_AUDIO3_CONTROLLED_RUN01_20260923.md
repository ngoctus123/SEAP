# Anti Handoff — Audio 3 Controlled Run 01 (Live Evidence Execution)

- **Mã tài liệu:** `ANTI_SEAP_AUDIO3_CONTROLLED_RUN01_20260923.md`
- **Ngày thực hiện:** 23/09/2026
- **Người thực hiện:** Anti (Implementation Engineer / AppSec Specialist)
- **Thẩm định viên:** Astra (Lead Reviewer / Auditor)
- **Workspace:** `G:\NCKH_SEAP`
- **Branch:** `master`
- **Exact Git HEAD used for the run:** `34a596218eec5b4449cb6ba506e9ce84d1c70ae0` (`34a5962`)
- **Working Tree Status Before Run:** Clean (chỉ có tệp tài liệu không liên quan untracked `docs/SEAP_TOOL_PIPELINE_ARCHITECTURE.docx`)
- **Working Tree Status After Run:** Clean (không có bất kỳ thay đổi nào trên các file mã nguồn tracked)
- **Audio 3 Gate Status:** **CONTROLLED RUN COMPLETED — READY FOR ASTRA REVIEW**
- **Xác nhận Không Sửa Đổi Mã Nguồn:** Anti khẳng định **KHÔNG CÓ BẤT KỲ DÒNG MÃ NGUỒN HOẶC CẤU HÌNH NGHIỆP VỤ NÀO BỊ THAY ĐỔI** để phục vụ hay ép Audio 3 vượt qua kiểm định ("no code was changed to accommodate Audio 3"). Mọi kết quả phản ánh 100% hiện trạng chân thực của hệ thống.

---

## 1. Định danh Mẫu Âm thanh Audio 3 (Audio 3 Identification)

Tuân thủ nghiêm ngặt nguyên tắc bảo vệ quyền riêng tư (không để lộ PII không cần thiết) và bảo toàn tính toàn vẹn chứng cứ:

- **Source File Path:** `G:\SEAP_VOICE\1971020441-PHAN NGOC THUAN 19-01.mp3`
- **Container / Codec:** MP3 (`audio/mpeg`), 44.1 kHz, Stereo, 178 kbps (encoder Lavf59.27.100)
- **Kích thước tệp gốc:** 897,977 bytes
- **Mã băm SHA-256 gốc (Source SHA-256):** `838439e60d202eeafe6e072a0978ff89f66ffab97b7569d2c41f869d7cf5e66f`
- **Immutable Source Store Ref:** `demo_app/evidence_store/838439e60d202eeafe6e072a0978ff89f66ffab97b7569d2c41f869d7cf5e66f.raw`
- **Dedicated Evidence Copy:** [`tests/evidence/audio3_controlled_run01/source_838439e60d202eea.raw`](file:///G:/NCKH_SEAP/tests/evidence/audio3_controlled_run01/source_838439e60d202eea.raw)
- **Giai đoạn 1 (Source Preservation):** **PASS**

---

## 2. Kết quả Chuẩn hóa & Kiểm định Chất lượng (Canonicalization & Audio QA)

Chạy qua module chuẩn hóa `seap.audio.canonicalize.canonicalize_audio` và kiểm định chất lượng `seap.voice.quality.analyze_audio_bytes`:

- **Định dạng chuẩn hóa:** 16,000 Hz, Mono, 16-bit PCM WAV (RIFF/WAVE không nén)
- **Thời lượng chuẩn hóa:** 40.239 giây
- **Mã băm SHA-256 chuẩn hóa (Canonical SHA-256):** `473a6a5d6e43810b8242f4792398a0ef798836c8585f8332c2b6120413ee9555`
- **Immutable Canonical Store Ref:** `demo_app/evidence_store/473a6a5d6e43810b8242f4792398a0ef798836c8585f8332c2b6120413ee9555.raw`
- **Dedicated Canonical WAV:** [`tests/evidence/audio3_controlled_run01/canonical_audio.wav`](file:///G:/NCKH_SEAP/tests/evidence/audio3_controlled_run01/canonical_audio.wav)
- **Canonicalization Run ID:** `CANON-AUDIO3-RUN01-1790129642`
- **Hồ sơ chạy chuẩn hóa (Run Record):** [`demo_app/evidence_store/canonical_runs/CANON-AUDIO3-RUN01-1790129642.json`](file:///G:/NCKH_SEAP/demo_app/evidence_store/canonical_runs/CANON-AUDIO3-RUN01-1790129642.json)
- **Kết quả Audio QA:** **PASS** (Không có lỗi, SNR vượt ngưỡng yêu cầu)
  - Estimated SNR: **31.89 dB** (rất tốt, vượt ngưỡng 12 dB)
  - RMS Level: -30.09 dBFS
  - Peak Ratio: 0.2531
  - Global Clipping Ratio: 0.0000
  - Speech Ratio: 0.688 / Silence Ratio: 0.312
  - Issues: `[]`
- **Báo cáo chi tiết QA:** [`tests/evidence/audio3_controlled_run01/qa_report.json`](file:///G:/NCKH_SEAP/tests/evidence/audio3_controlled_run01/qa_report.json)
- **Giai đoạn 2 (Canonicalization):** **PASS**
- **Giai đoạn 2 (Audio QA):** **PASS**

---

## 3. Kết quả Nhận dạng Tiếng nói Đám mây (Live Cloud ASR via Groq Whisper Large-v3-Turbo)

Tuân thủ đầy đủ cơ chế Fail-Closed:
1. **Explicit Operator Consent:** Cấp phép tường minh (`consent_granted=True`).
2. **Server Policy:** Được kích hoạt (`SEAP_ENABLE_LIVE_ASR=true`).
3. **Authoritative External Budget:** Khởi tạo `tests/evidence/audio3_controlled_run01/provider_budget.json` với `total_calls=1`. Trừ hạn ngạch nguyên tử trước khi gọi API (`reserve_call()` thành công, hạn ngạch còn lại: 0).
4. **Adapter:** `GroqAdapter` gọi tới endpoint cloud với model `openai/whisper-large-v3-turbo`.

### Kết quả ASR:
- **Thời gian phản hồi (Round-Trip Latency):** 3,614 ms
- **Số lần gọi adapter:** 1
- **Ngôn ngữ nhận dạng tự động:** English (`en`)
- **Word Probability Present:** `false` (API turbo của Groq không trả word probabilities ở mức token chi tiết)
- **Số phân đoạn (Segments Count):** 7 segments
- **Văn bản ASR gốc (Raw Transcript):**
  > " Hello everyone, my name is Phan Ho Thuận. I am 80 years old and I come from Vietnam. I am a student and I am studying at school now. At school, I like math and information technology because they are interesting and useful. In my free time, I like listening to music, watching videos and playing sports. This activity has my relax after studying. I am family homeless and I hard working. I am the footer. I want to support my English and learning more new skills. Thank you for listening."
- **Bằng chứng ASR raw:** [`tests/evidence/audio3_controlled_run01/asr_raw_response.json`](file:///G:/NCKH_SEAP/tests/evidence/audio3_controlled_run01/asr_raw_response.json)
- **Giai đoạn 3 (ASR):** **PASS**

---

## 4. Tầng Hiệu đính Sinh viên (Student Correction Layer)

Xử lý qua `StudentCorrector` theo nguyên tắc Speech-Preserving (bảo tồn văn phong nói thực tế, không tự tiện viết lại thành văn luận):

- **Raw Transcript:**
  > " Hello everyone, my name is Phan Ho Thuận. I am 80 years old and I come from Vietnam. I am a student and I am studying at school now. At school, I like math and information technology because they are interesting and useful. In my free time, I like listening to music, watching videos and playing sports. This activity has my relax after studying. I am family homeless and I hard working. I am the footer. I want to support my English and learning more new skills. Thank you for listening."
- **Corrected Transcript:**
  > "Hello everyone, my name is Phan Ho Thuận. I am 80 years old and I come from Vietnam. I am a student and I am studying at school now. At school, I like math and information technology because they are interesting and useful. In my free time, I like listening to music, watching videos and playing sports. This activity has my relax after studying. I am family homeless and I hard working. I am the footer. I want to support my English and learning more new skills. Thank you for listening."
- **Số lượng hiệu đính phát hiện:** 0 (Không kích hoạt từ điển tiếng Việt đối với các từ vựng tiếng Anh, chống suy đoán bừa bãi)
- **Bằng chứng hiệu đính:** [`tests/evidence/audio3_controlled_run01/student_corrections.json`](file:///G:/NCKH_SEAP/tests/evidence/audio3_controlled_run01/student_corrections.json)
- **Giai đoạn 4 (Student Correction):** **PASS**

---

## 5. Kết quả Đánh giá Phát âm & Kiểm định Nguồn gốc (Pronunciation & Provenance)

- **Mô hình âm học:** `facebook/wav2vec2-xlsr-53-espeak-cv-ft` (chạy hoàn toàn trên local CPU, không gửi audio ra ngoài)
- **Thời lượng suy luận:** 2,011 acoustic frames (40.239s audio)
- **Analysis ID:** `PRON-AUDIO3-RUN01-1790129647`
- **Chế độ thực thi:** `READ_ALOUD` (sử dụng transcript làm tham chiếu)
- **Trạng thái Nguồn gốc (Provenance Status):** **VERIFIED**
  - Khẳng định: `SafeStoreResolver` và cơ chế strict provenance xác minh thành công toàn bộ chuỗi băm: source bytes, canonical bytes, store references và canonicalization run record binding đều tồn tại và khớp 100% trên đĩa.
- **Tổng số từ đánh giá:** 91 từ
- **Thống kê âm học:**
  - Aligned words: 30
  - Candidate flags: 16 (tất cả đều giữ nguyên `status = UNVERIFIED`, không tự gắn nhãn lỗi sai)
  - Uncertain words: 61
  - No flag count: 14
- **Quan sát học thuật chân thực (Authentic Scientific Observation):**
  Do bài nói của sinh viên là tiếng Anh ("Hello everyone..."), bộ G2P tiếng Việt (`seap-vi-g2p-v0b`) phân loại chính xác các từ tiếng Anh không thuộc cấu trúc âm tiết tiếng Việt sang `UNSUPPORTED`. Hệ thống thể hiện đúng hành vi fail-closed dự kiến: không bịa đặt âm vị tiếng Việt cho từ tiếng Anh.
- **Bằng chứng phân tích phát âm:** [`tests/evidence/audio3_controlled_run01/pronunciation_analysis.json`](file:///G:/NCKH_SEAP/tests/evidence/audio3_controlled_run01/pronunciation_analysis.json)
- **Giai đoạn 5 (Pronunciation):** **COMPLETED**
- **Trạng thái Provenance:** **VERIFIED**

---

## 6. Xác minh Endpoint Phát lại Âm thanh Thực tế (Playback Truth Check)

Hệ thống khởi tạo Case `CASE-003` và lưu trữ phase run `BEFORE` vào `AudioVerifyStore` ([`tests/evidence/audio_verify00/CASE-003/`](file:///G:/NCKH_SEAP/tests/evidence/audio_verify00/CASE-003/)).

Tiến hành kiểm tra thực tế bằng cách khởi chạy HTTP server nội bộ (`demo_app.app.SEAPHandler`) trên `127.0.0.1:8899` và gửi yêu cầu GET:

- **Playback URL:** `http://127.0.0.1:8899/api/verify00/cases/CASE-003/phases/before/audio`
- **HTTP Status Code:** `200 OK`
- **Content-Type Header:** `audio/wav`
- **Dung lượng phản hồi:** 1,287,718 bytes
- **Mã băm SHA-256 dữ liệu nhận được:** `473a6a5d6e43810b8242f4792398a0ef798836c8585f8332c2b6120413ee9555`
- **Đối chiếu với Canonical SHA-256:** **100% TRÙNG KHỚP TUYỆT ĐỐI (BYTE-FOR-BYTE FIDELITY)**
- **Xác nhận:**
  - Không fallback về fixture (`seap_intro_fixture.wav`).
  - Không bị rò rỉ hay tráo đổi tệp giữa các ca (`CASE-001`, `CASE-SIM-001`).
  - Ranh giới playback bị giới hạn strictly trong phase directory của `CASE-003`.
- **Giai đoạn 6 (Playback):** **PASS**

---

## 7. Bảng Tổng hợp Phân loại Trạng thái Từng Giai đoạn (No Silent Success)

Tuân thủ nguyên tắc không báo cáo thành công chung chung:

| Giai đoạn (Stage) | Phân loại trạng thái | Đánh giá & Ghi chú |
| :--- | :---: | :--- |
| **SOURCE PRESERVATION** | **PASS** | Bảo lưu 897,977 bytes nguyên bản, SHA-256 `838439e6...` trong evidence store |
| **CANONICALIZATION** | **PASS** | Chuyển đổi chuẩn xác sang 16kHz mono 16-bit PCM WAV, SHA-256 `473a6a5d...` |
| **AUDIO QA** | **PASS** | SNR đạt 31.89 dB, RMS -30.09 dBFS, clipping ratio 0.0000, 0 issues |
| **ASR** | **PASS** | Groq Whisper Large-v3-Turbo phản hồi trong 3,614ms với budget hợp lệ |
| **PROVENANCE** | **VERIFIED** | Toàn bộ chuỗi băm và bằng chứng liên kết đạt tiêu chuẩn xác thực cao nhất |
| **PRONUNCIATION** | **COMPLETED** | Chạy thành công qua Wav2Vec2 (2,011 frames); phản ánh trung thực tiếng Anh |
| **PLAYBACK** | **PASS** | Endpoint `/api/verify00/.../audio` trả HTTP 200, đúng MIME và byte-for-byte SHA-256 |

---

## 8. Danh mục Tệp Chứng cứ Độc lập (Evidence Directory Manifest)

Toàn bộ chứng cứ độc lập được lưu trữ bất biến tại [`tests/evidence/audio3_controlled_run01/`](file:///G:/NCKH_SEAP/tests/evidence/audio3_controlled_run01/):

1. [`run_manifest.json`](file:///G:/NCKH_SEAP/tests/evidence/audio3_controlled_run01/run_manifest.json): Bảng kê chi tiết toàn bộ thông số máy móc, môi trường và số liệu đo lường.
2. [`summary.md`](file:///G:/NCKH_SEAP/tests/evidence/audio3_controlled_run01/summary.md): Báo cáo tóm tắt kết quả chạy kiểm định có kiểm soát.
3. [`run.log`](file:///G:/NCKH_SEAP/tests/evidence/audio3_controlled_run01/run.log): Toàn bộ nhật ký console thời gian thực có dấu thời gian UTC.
4. [`qa_report.json`](file:///G:/NCKH_SEAP/tests/evidence/audio3_controlled_run01/qa_report.json): Báo cáo kiểm định chất lượng âm thanh 12 chỉ số.
5. [`asr_raw_response.json`](file:///G:/NCKH_SEAP/tests/evidence/audio3_controlled_run01/asr_raw_response.json): Phản hồi thô từ Groq API (đã khử khóa bí mật).
6. [`student_corrections.json`](file:///G:/NCKH_SEAP/tests/evidence/audio3_controlled_run01/student_corrections.json): Bằng chứng hiệu đính học viên.
7. [`pronunciation_analysis.json`](file:///G:/NCKH_SEAP/tests/evidence/audio3_controlled_run01/pronunciation_analysis.json): Bằng chứng phân tích âm học Wav2Vec2 và G2P.
8. [`provider_budget.json`](file:///G:/NCKH_SEAP/tests/evidence/audio3_controlled_run01/provider_budget.json): Trạng thái hạn ngạch API sau khi trừ cuộc gọi.
9. [`source_838439e60d202eea.raw`](file:///G:/NCKH_SEAP/tests/evidence/audio3_controlled_run01/source_838439e60d202eea.raw): Tệp âm thanh gốc bất biến.
10. [`canonical_audio.wav`](file:///G:/NCKH_SEAP/tests/evidence/audio3_controlled_run01/canonical_audio.wav): Tệp âm thanh chuẩn hóa bất biến.
11. Case verify store: [`tests/evidence/audio_verify00/CASE-003/`](file:///G:/NCKH_SEAP/tests/evidence/audio_verify00/CASE-003/).

---

## 9. Kết luận & Chuyển giao

- Anti đã hoàn thành đợt chạy có kiểm soát **AUDIO 3 CONTROLLED RUN 01** theo đúng chỉ thị và ranh giới nghiêm ngặt của Astra.
- Hệ thống xử lý thành công mẫu âm thanh thật thứ ba từ khâu nạp tệp, lưu trữ bất biến, chuẩn hóa WAV, kiểm định Audio QA, gọi ASR đám mây có ngân sách, hiệu đính học viên, phân tích phát âm Wav2Vec2 cục bộ, cho đến phát lại qua HTTP endpoint.
- Trạng thái: **READY FOR ASTRA REVIEW**. Quyết định nghiệm thu tiếp theo thuộc thẩm quyền độc quyền của Astra.
