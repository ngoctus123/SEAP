# SEAP Audio 3 Controlled Run 01 — Execution Summary

- **Run ID:** `AUDIO3-CONTROLLED-RUN01-1790129679`
- **Execution Date:** 2026-09-23T02:14:39Z
- **Baseline Git HEAD:** `34a596218eec5b4449cb6ba506e9ce84d1c70ae0`
- **Tracked Tree Status:** Clean (zero code modifications during run)
- **Python Version:** 3.11.15 x64 (Windows)
- **Execution Mode:** `CONTROLLED_EVIDENCE_RUN`

---

## 1. Mẫu Âm thanh Audio 3 (Sample Identification)

- **Source File:** `G:\SEAP_VOICE\1971020441-PHAN NGOC THUAN 19-01.mp3`
- **Format:** MP3 (audio/mpeg), 44.1 kHz, Stereo, 178 kbps
- **Byte Size:** 897,977 bytes
- **Source SHA-256:** `838439e60d202eeafe6e072a0978ff89f66ffab97b7569d2c41f869d7cf5e66f`
- **Immutable Source Store Ref:** `demo_app/evidence_store/838439e60d202eeafe6e072a0978ff89f66ffab97b7569d2c41f869d7cf5e66f.raw`

---

## 2. Kết quả Chuẩn hóa & Kiểm định Âm thanh (Canonicalization & Audio QA)

- **Canonical Format:** 16,000 Hz, Mono, 16-bit PCM WAV (RIFF/WAVE uncompressed)
- **Canonical Duration:** 40.239 seconds
- **Canonical SHA-256:** `473a6a5d6e43810b8242f4792398a0ef798836c8585f8332c2b6120413ee9555`
- **Canonical Store Ref:** `demo_app/evidence_store/473a6a5d6e43810b8242f4792398a0ef798836c8585f8332c2b6120413ee9555.raw`
- **Canonicalization Run ID:** `CANON-AUDIO3-RUN01-1790129642`
- **Audio QA Status:** **PASS**
  - Estimated SNR: 31.89 dB
  - RMS Level: -30.09 dBFS
  - Peak Ratio: 0.2531
  - Global Clipping Ratio: 0.0000
  - Speech Ratio: 0.688 / Silence Ratio: 0.312
  - Issues / Warnings: None (0 issues)

---

## 3. Kết quả Nhận dạng Tiếng nói Đám mây (Live Cloud ASR)

- **Provider:** Groq Cloud LPU
- **Model:** `openai/whisper-large-v3-turbo`
- **Consent:** Explicit operator consent granted (`consent_granted=True`)
- **Server Policy:** `SEAP_ENABLE_LIVE_ASR=true`
- **Budget Authorization:** 1 attempt allocated, 1 reserved atomically (`remaining=0` after call)
- **Round-Trip Latency:** 3,614 ms
- **Detected Language:** English
- **Segment Count:** 7 segments
- **Word Probability:** `false` (native Whisper turbo API response does not expose word probability)
- **Raw Transcript:**
  > " Hello everyone, my name is Phan Ho Thuận. I am 80 years old and I come from Vietnam. I am a student and I am studying at school now. At school, I like math and information technology because they are interesting and useful. In my free time, I like listening to music, watching videos and playing sports. This activity has my relax after studying. I am family homeless and I hard working. I am the footer. I want to support my English and learning more new skills. Thank you for listening."

---

## 4. Tầng Hiệu đính Sinh viên (Student Correction Layer)

- **Bộ hiệu đính:** `StudentCorrector` (bảo tồn nguyên vẹn speech-preserving)
- **Raw Transcript:** Lưu trữ nguyên gốc, không sửa đổi
- **Corrected Transcript:** Chuẩn hóa khoảng trắng đầu cuối; không tự ý đoán sửa từ ngữ tiếng Anh ngoài từ điển tiếng Việt
- **Corrections Count:** 0 (không kích hoạt suy diễn sai lệch)

---

## 5. Đánh giá Phát âm & Nguồn gốc Dữ liệu (Pronunciation Analysis & Provenance)

- **Analysis ID:** `PRON-AUDIO3-RUN01-1790129647`
- **Acoustic Model:** `facebook/wav2vec2-xlsr-53-espeak-cv-ft` (chạy trên local CPU)
- **Acoustic Frames:** 2,011 frames (duration 40.239s)
- **G2P & Aligner:** `seap-vi-g2p-v0b` / `seap-align-v0b`
- **Provenance Status:** **VERIFIED** (toàn bộ source hash, canonical hash, store refs và canonicalization run record đều khớp 100% trên đĩa)
- **Words Evaluated:** 91 words
- **Observation:** Do học viên nói tiếng Anh ("Hello everyone..."), mô hình G2P tiếng Việt phân loại các từ tiếng Anh không thuộc âm tiết tiếng Việt sang `status = UNSUPPORTED` theo đúng nguyên tắc fail-closed, không tự bịa đặt phiên âm hay gán lỗi sai ngữ âm giả định.

---

## 6. Xác minh Endpoint Phát lại Âm thanh (Playback Verification)

- **Case ID:** `CASE-003` (Phase: `BEFORE`)
- **Endpoint:** `GET /api/verify00/cases/CASE-003/phases/before/audio`
- **HTTP Status Code:** `200 OK`
- **Content-Type:** `audio/wav`
- **Streamed Bytes:** 1,287,718 bytes
- **Streamed SHA-256:** `473a6a5d6e43810b8242f4792398a0ef798836c8585f8332c2b6120413ee9555`
- **Canonical SHA-256 Match:** **100% BYTE FIDELITY MATCH** (không fallback, không trôi dạt dữ liệu)

---

## 7. Bảng Phân loại Trạng thái Từng Giai đoạn (Stage Breakdown)

```text
SOURCE PRESERVATION: PASS
CANONICALIZATION: PASS
AUDIO QA: PASS
ASR: PASS
PROVENANCE: VERIFIED
PRONUNCIATION: COMPLETED
PLAYBACK: PASS
```
