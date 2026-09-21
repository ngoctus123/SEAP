# BÁO CÁO BÀN GIAO KỸ THUẬT: SEAP-STUDENT-UI-V1
## Giao diện Học viên Tối giản: Thu âm + Phát lại + Đối sánh Bản nhận dạng nguyên bản & Bản hiệu đính đề xuất

- **Dự án:** SEAP (Speech Evidence Assessment Platform)
- **Người bàn giao (Assignee):** Anti
- **Người thẩm định / Reviewer:** Astra
- **Human Lead:** Lê Ngọc Tú
- **Thời điểm hoàn thành:** 2026-09-21
- **Cổng nghiệm thu:** SEAP-STUDENT-UI-V1
- **Trạng thái:** HOÀN THÀNH - SẴN SÀNG THẨM ĐỊNH (READY FOR AUDIT)

---

## 1. Thông tin Phiên bản Git (Git Version Tracking)

- **Baseline HEAD do Astra thẩm định:** `master @ 3f5c3a74d2b1b1e32175f8dee3d2f64294bbf60f`
- **Mã nguồn được kiểm thử (Tested Code HEAD):** `master @ a96c083816b4d89a8290f2e1f26ed5c2a065156b`
- **Trạng thái working tree tại Tested HEAD:** `CLEAN` (`dirty=False`, 0 uncommitted changes)
- **Nhánh thực thi:** `master`

---

## 2. Danh mục Tệp thay đổi & Tạo mới (Changed & New Files)

| STT | Tệp tin | Trạng thái | Mô tả chức năng |
|:---|:---|:---|:---|
| 1 | `src/seap/voice/student_corrector.py` | Tạo mới | Bộ máy trích xuất ứng viên hiệu đính bảo toàn giọng nói (`StudentCorrector`), hỗ trợ phát hiện lặp từ/ngập ngừng (`REPETITION`), biến thể phát âm (`PRONUNCIATION_CANDIDATE`), từ vựng/ASR nghi vấn (`LEXICAL`/`UNCERTAIN`), và tổng hợp bản hiệu đính. |
| 2 | `demo_app/app.py` | Chỉnh sửa | Bổ sung định tuyến `GET /student` & `/student.html`, định tuyến API `POST /api/student/analyze`, tích hợp `StudentCorrector` và chuẩn hóa phản hồi theo hợp đồng dữ liệu Mục 12. |
| 3 | `demo_app/static/student.html` | Tạo mới | Cấu trúc giao diện học viên tinh giản với đúng 3 khu vực chức năng trực quan (Khu vực 1: Thu âm, Khu vực 2: Nghe lại & Phân tích, Khu vực 3: Kết quả đối sánh). |
| 4 | `demo_app/static/student.css` | Tạo mới | Phong cách Light Modern Tech (Slate / Indigo / Rose / Amber), độ tương phản $\ge 7:1$, hỗ trợ responsive stacking trên màn hình hẹp (< 768px). |
| 5 | `demo_app/static/student.js` | Tạo mới | Bộ điều khiển giao diện: quản lý MediaRecorder, ngăn chặn gửi đúp (double-submit), đồng bộ highlight giữa 2 cột, tua âm thanh native khi click highlight có timestamp, hiển thị toast không bịa mốc thời gian khi thiếu timing. |
| 6 | `demo_app/static/index.html` | Chỉnh sửa | Bổ sung nút chuyển nhanh `[ 🎓 Chế độ Học viên ]` trên header giúp điều hướng liền mạch giữa 2 chế độ. |
| 7 | `tests/unit/test_student_ui.py` | Tạo mới | Bộ kiểm thử đơn vị & tích hợp 13 kịch bản, xác thực toàn bộ yêu cầu Mục 18 của bản giao nhiệm vụ. |
| 8 | `tools/capture_student_ui_screenshots.py` | Tạo mới | Kịch bản tự động hóa chụp 6 ảnh chụp màn hình độ phân giải cao thông qua Headless Chrome. |
| 9 | `tools/record_student_ui_v1_evidence.py` | Tạo mới | Kịch bản chạy toàn diện 5 bộ kiểm thử, tự động trích xuất số liệu và sinh biên bản thực thi JSON/TXT. |
| 10 | `tests/evidence/student_ui_v1/` | Tạo mới | Thư mục chứa 6 ảnh chụp màn hình bằng chứng nghiệm thu giao diện. |

---

## 3. Tuyến đường & Kiến trúc Giao diện Học viên (Student Route & Architecture)

- **Tuyến đường (URL Routing):**
  - Giao diện Học viên: `http://127.0.0.1:8000/student` hoặc `http://127.0.0.1:8000/student.html`
  - Giao diện Nghiên cứu VERIFY00: giữ nguyên tại `http://127.0.0.1:8000/` (`index.html`)
  - Hai giao diện được kết nối trực tiếp qua nút chuyển đổi góc trên bên phải header: `[ 🎓 Chế độ Học viên ]` $\leftrightarrow$ `[ 🔬 Bảng Nghiên cứu ]`.
- **Triết lý 3 khu vực chức năng (3 Functional Areas):**
  1. **Khu vực 1 — Thu âm (`areaRecord`):**
     - Nút hành động đơn nhất: `[ 🎙 Bắt đầu thu âm ]` $\rightarrow$ `[ ■ Dừng thu ]`.
     - Chỉ báo trực quan: Đèn xung đỏ (`status-pulse-dot recording`), bộ đếm thời gian thực `00:18`, thanh sóng âm chuyển động.
     - Hộp lỗi nội dòng (inline error): hiển thị ngay dưới khu vực nếu người dùng từ chối quyền microphone hoặc không có thiết bị thu.
  2. **Khu vực 2 — Nghe lại & Phân tích (`areaListenAnalyze`):**
     - Trình phát âm thanh HTML5 native `<audio controls id="studentAudio">` phát ngay bản vừa thu.
     - Nút CTA chính duy nhất: `[ ⚡ Phân tích bài nói ]`.
     - Nút phụ: `[ 🔄 Thu lại ]` (cho phép hủy bản ghi cũ và thu âm lại từ đầu).
     - Trạng thái chờ: Hiển thị spinner và dòng chữ `Đang phân tích bài nói...`, đồng thời khóa nút Phân tích để chống gửi trùng lặp (double-submit).
  3. **Khu vực 3 — Kết quả Đối sánh (`areaResults`):**
     - Hiển thị đúng 2 cột nội dung song song (trên desktop) hoặc xếp chồng (trên mobile).
     - Bảng chú giải danh mục trực quan: LẶP (Rose), PHÁT ÂM (Amber), ASR? (Sky), CẦN NGHE LẠI (Slate).

---

## 4. Hợp đồng Dữ liệu Bản Nhận dạng & Ứng viên Hiệu đính (Data Contract)

### 4.1. Bản nhận dạng nguyên bản (Raw Transcript)
- Đại diện cho kết quả nhận dạng trực tiếp từ mô hình ASR (Whisper Large-v3-Turbo).
- **Tính bất biến (Immutability):** Chuỗi ký tự thô từ ASR được bảo toàn nguyên vẹn 100%, không bị ghi đè, không bị chỉnh sửa ngữ pháp hay phong cách.
- Hiển thị với tiêu đề chính xác: **`BẢN NHẬN DẠNG NGUYÊN BẢN`** (nhãn: `Nguyên bản ASR`).

### 4.2. Bản hiệu đính đề xuất (Proposed Corrected Transcript)
- Được tổng hợp tách biệt hoàn toàn thông qua `StudentCorrector`.
- Hiển thị với tiêu đề chính xác: **`BẢN HIỆU ĐÍNH ĐỀ XUẤT`** (nhãn: `Chưa kiểm chứng`).
- Tuyệt đối không dùng các từ ngữ "Bản đúng", "Ground Truth", "Bản đã sửa hoàn toàn".
- Toàn bộ ứng viên hiệu đính đều mang trạng thái bắt buộc: `status: "UNVERIFIED"`.

### 4.3. Cấu trúc JSON API chuẩn hóa (`POST /api/student/analyze`)
```json
{
  "success": true,
  "audio": {
    "duration_sec": 15.79
  },
  "raw_transcript": "Kính chào thầy cô và các bạn. Hôm nay em em xin trình bày về bài lói dự án...",
  "corrected_transcript": "Kính chào thầy cô và các bạn. Hôm nay em xin trình bày về bài nói dự án...",
  "corrections": [
    {
      "correction_id": "C001",
      "start_sec": 4.2,
      "end_sec": 4.6,
      "original": "em",
      "suggested": "",
      "category": "REPETITION",
      "status": "UNVERIFIED"
    },
    {
      "correction_id": "C002",
      "start_sec": 6.1,
      "end_sec": 6.8,
      "original": "bài lói",
      "suggested": "bài nói",
      "category": "PRONUNCIATION_CANDIDATE",
      "status": "UNVERIFIED"
    }
  ]
}
```

---

## 5. Hành vi Đánh dấu (Highlight) & Tua Âm thanh (Audio Seeking)

- **Liên kết Highlight hai chiều:**
  - Từng từ/cụm từ thay đổi ở cả hai cột chia sẻ chung `correction_id` (ví dụ: `C001`, `C002`).
  - Khi học viên hover hoặc click vào một từ ở bất kỳ cột nào, cả hai vị trí tương ứng ở cột bên cạnh đều đồng thời sáng lên (`active` outline).
  - Đối với từ lặp (REPETITION): từ bị lặp vẫn hiển thị đầy đủ trên cột Nguyên bản kèm nhãn `LẶP`, trong khi trên cột Hiệu đính từ dư đã được loại bỏ.
- **Tua âm thanh (Audio Seeking Invariant):**
  - Khi click vào cụm highlight có mốc thời gian hợp lệ (`start_sec > 0`):
    ```javascript
    studentAudio.currentTime = startSec;
    studentAudio.play();
    ```
    Trình phát âm thanh lập tức tua tới đúng vị trí giây tương ứng và phát đoạn nói.
  - Khi cụm highlight không có mốc thời gian hoặc `start_sec == null`:
    Hệ thống hiển thị toast thông báo nhẹ nhàng: `Chưa có mốc thời gian chính xác cho từ này.`
    **Tuyệt đối không tự bịa đặt mốc thời gian giả (zero fabricated timestamps).**

---

## 6. Danh sách Loại trừ Triệt để (Omission Audit)

Theo đúng Mục 9, 10, 11 và 22 của giao nhiệm vụ, Giao diện Học viên V1 đã loại bỏ hoàn toàn các thành phần sau khỏi màn hình:
- [x] Không có form Human Verbatim
- [x] Không có phân loại Reviewer Classification
- [x] Không có radio cards SPEAKER_ERROR / ASR_ERROR
- [x] Không có Reviewer Feedback form
- [x] Không có Rubric chấm điểm
- [x] Không có Điểm số (Score / Score Proposal)
- [x] Không có nút Chấp nhận / Ghi đè điểm (Accept / Override)
- [x] Không có CVD inspector
- [x] Không có Raw JSON inspector
- [x] Không có mã băm SHA-256
- [x] Không có RAG hay Fine-tuning controls
- [x] Không có Khuyến nghị học tập cá nhân hóa / Lộ trình học (khóa scope Mục 10)
- [x] Không có bảng điều khiển nghiên cứu Sections A/B/C/D/E/F/G

---

## 7. Thiết kế Thích ứng Thiết bị Di động (Mobile Responsive Layout)

- **Màn hình lớn ($\ge 768\text{px}$):** Hai cột Bản nhận dạng nguyên bản và Bản hiệu đính đề xuất hiển thị song song cân đối (`grid-template-columns: 1fr 1fr`).
- **Màn hình điện thoại di động ($< 768\text{px}$):** Hai cột tự động chuyển sang bố cục xếp chồng theo chiều dọc (`grid-template-columns: 1fr`):
  - Cột `BẢN NHẬN DẠNG NGUYÊN BẢN` hiển thị trước ở phía trên.
  - Cột `BẢN HIỆU ĐÍNH ĐỀ XUẤT` hiển thị ngay phía dưới.
  - Không xuất hiện thanh cuộn ngang gây khó khăn khi đọc.
  - Các thẻ highlight có kích thước và vùng bấm (touch target) thân thiện với ngón tay ($\ge 44\text{px}$).

---

## 8. Danh mục Ảnh chụp Bằng chứng Nghiệm thu (Screenshots List)

Các ảnh chụp màn hình độ phân giải cao được sinh tự động thông qua Headless Chrome và lưu trữ tại `tests/evidence/student_ui_v1/`, đồng thời phản chiếu tại `G:\SEAP-review\evidence_student_ui_v1\`:

| STT | Tên tệp ảnh | Kích thước | Dung lượng | Nội dung xác thực |
|:---|:---|:---:|:---:|:---|
| 1 | `01_initial_recording_state.png` | 1400x850 | 46.5 KB | Trạng thái ban đầu trước khi thu âm: Khu vực 1 hiển thị nút `[ 🎙 Bắt đầu thu âm ]`, trạng thái `Chưa có bản ghi âm.`, Khu vực 2 & 3 ở trạng thái chờ. |
| 2 | `02_recording_complete_state.png` | 1400x950 | 47.0 KB | Trạng thái đã thu âm xong: Trình phát audio đã nhận file, nút `[ ⚡ Phân tích bài nói ]` và `[ 🔄 Thu lại ]` sẵn sàng. |
| 3 | `03_analysis_loading_state.png` | 1400x950 | 51.5 KB | Trạng thái đang phân tích: Khóa nút Phân tích chống gửi đúp, spinner quay cùng thông điệp `Đang phân tích bài nói...`. |
| 4 | `04_raw_corrected_transcript_results.png` | 1400x1150 | 118.7 KB | Trạng thái kết quả đối sánh: 2 cột Nguyên bản & Hiệu đính song song, các thẻ highlight hiển thị rõ ràng nhãn `LẶP`, `PHÁT ÂM`. |
| 5 | `05_highlight_selected_audio_seek.png` | 1400x1150 | 119.6 KB | Trạng thái click chọn cụm từ hiệu đính `C003` (`nghiên kíu` $\rightarrow$ `nghiên cứu`): Trình phát audio được tua đến mốc `11.4s`, thẻ highlight được viền sáng đồng bộ ở cả 2 cột. |
| 6 | `06_mobile_layout.png` | 412x1050 | 46.6 KB | Bố cục trên thiết bị di động (viewport 412px): Hai cột xếp chồng dọc hoàn hảo, không có thanh cuộn ngang. |

---

## 9. Kết quả Kiểm thử & Biên bản Thực thi (Test Execution Results)

Biên bản thực thi bằng máy đầy đủ được lưu tại:
- `tests/evidence/student_ui_v1_test_execution_record.json`
- `tests/evidence/student_ui_v1_test_execution_record.txt`
- Phản chiếu tại: `G:\SEAP-review\student_ui_v1_test_execution_record.json` và `.txt`

### Bảng tổng hợp các bộ kiểm thử:
| STT | Bộ kiểm thử | Số test | Đạt (Passed) | Bỏ qua (Skipped) | Lỗi (Failed/Error) | Thời gian | Trạng thái |
|:---|:---|:---:|:---:|:---:|:---:|:---:|:---:|
| 1 | **Targeted Student UI** (`test_student_ui.py`) | 13 | 13 | 0 | 0 | 2.32s | **PASS** |
| 2 | **Targeted VERIFY00-UI-C2** (`test_audio_verify00_ui.py`) | 28 | 28 | 0 | 0 | 8.23s | **PASS** |
| 3 | **Targeted VERIFY00 Evidence** (`test_audio_verify00_evidence.py`) | 31 | 31 | 0 | 0 | 4.04s | **PASS** |
| 4 | **CVD Regression** (`test_cvd_*.py`) | 63 | 63 | 0 | 0 | 1.61s | **PASS** |
| 5 | **Full Discovery Suite** (`unittest discover tests`) | 453 | 385 | 68* | 0 | 40.58s | **PASS** |
| **Tổng** | **Toàn bộ hệ thống kiểm thử** | **453** | **385** | **68\*** | **0** | **56.78s** | **TẤT CẢ PASS** |

*\*Ghi chú về 68 test skipped trong Full Discovery:* Toàn bộ là các kiểm thử phụ thuộc môi trường hạ tầng ngoại vi (Database PostgreSQL với pgvector / RabbitMQ broker) chưa được kết nối cục bộ trong phiên thử nghiệm, được gắn cờ `SKIPPED / RUNTIME-BLOCKED` một cách trung thực, không bị báo đỗ giả (zero false pass).

---

## 10. Giới hạn Đã biết (Known Limitations)

1. **Khóa phạm vi khuyến nghị học tập (Recommendation Scope Lock):**
   Theo đúng quy định tại Mục 10, giao diện học viên V1 dừng lại ở việc hiển thị văn bản nhận dạng và gợi ý hiệu đính từ vựng/phát âm/ngập ngừng. Các tính năng tạo bài tập luyện phát âm, phản hồi RAG cá nhân hóa, hoặc giáo viên chấm điểm sẽ thuộc về các cổng chuyên sâu kế tiếp.
2. **Khóa phạm vi Giao diện Giáo viên (Teacher UI Scope Lock):**
   Màn hình học viên hoàn toàn không chứa các thao tác xác nhận (`VERIFIED`), sửa điểm, hoặc override của giáo viên (Mục 11).

---

## 11. Trạng thái Git Cuối cùng (Final Git Status)

- **Tested Code Commit:** `a96c083816b4d89a8290f2e1f26ed5c2a065156b`
- **Documentation & Evidence Commit:** Commit đồng bộ báo cáo bàn giao và biên bản thực thi máy.
- **Working Tree:** `CLEAN`

---

SEAP-STUDENT-UI-V1 is READY FOR ASTRA AUDIT.
