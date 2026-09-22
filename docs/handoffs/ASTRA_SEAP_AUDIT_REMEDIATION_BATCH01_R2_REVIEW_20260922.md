# Astra Review — SEAP Audit Remediation Batch 01 (R2 Review)

- **Mã tài liệu:** `ASTRA_SEAP_AUDIT_REMEDIATION_BATCH01_R2_REVIEW_20260922.md`
- **Ngày lập:** 2026-09-22
- **Thẩm định viên:** Astra (Lead Auditor / Reviewer — Phối hợp `agency-code-reviewer` + `agency-reality-checker`)
- **Đơn vị thực hiện:** Anti (Implementer)
- **Đối tượng thẩm định:** Đợt quét kiểm thử mở rộng toàn diện (Full Regression Sweep) sau commit khắc phục Batch 01 (`cd1b5a00bc6b189ef43317227899d56122f8643d`).
- **Quyết định thẩm định (Verdict):**  
  ```text
  REQUEST CHANGES
  R2 NOT ACCEPTED — REGRESSION DETECTED (R2-F01)
  ```

---

## 1. Tóm tắt Quyết định & Bối cảnh Thẩm định Vòng R2

Tại vòng thẩm định R1 (`ASTRA_SEAP_AUDIT_REMEDIATION_BATCH01_R1_REVIEW_20260922.md`), thẩm định viên đã ghi nhận các bản vá đơn lẻ và bài kiểm thử chuyên biệt (`tests/unit/test_audit_batch01_remediation.py`) đạt 12/12 PASS.

Tuy nhiên, theo đúng nguyên tắc vận hành của `agency-reality-checker` ("Stops fantasy approvals, evidence-based certification — Default to NEEDS WORK, requires overwhelming proof for production readiness"), tại vòng R2 thẩm định viên đã kích hoạt toàn bộ các suite kiểm thử liên thành phần (cross-suite regression test) để kiểm tra xem việc sửa đổi có gây ra tác dụng phụ ngoài ý muốn (side effects / regressions) hay không.

**Kết quả phát hiện hồi quy nghiêm trọng (P1 Regression):**  
Bản vá lỗi F01 (Static Path Traversal) đã sửa đổi phương thức dùng chung `serve_file` trong `demo_app/app.py:1346` bằng cách ép buộc mọi tệp tin phải nằm dưới `STATIC_ROOT`. Tác dụng phụ này đã **chặn đứng endpoint phát lại âm thanh `/api/verify00/cases/<case_id>/phases/<phase>/audio`** vốn lưu trữ tệp ghi âm ngoài thư mục static (trong `verify_store`), dẫn đến **5 bài kiểm thử tích hợp UI bị đánh trượt (HTTP 404 File not found)** trong `tests/unit/test_audio_verify00_ui.py`.

---

## 2. Chi tiết Finding Hồi quy R2 (Regression Finding)

### R2-F01 — P1 Blocker: `serve_file` chặn nhầm luồng phát audio `/api/verify00/.../audio`

- **Tệp nguồn:** [`demo_app/app.py:1005–1016, 1346–1358`](file:///G:/NCKH_SEAP/demo_app/app.py).
- **Cơ chế gây lỗi (Root Cause Analysis):**
  1. Tại F01, Anti đã thêm đoạn mã kiểm tra containment vào hàm trợ giúp `serve_file`:
     ```python
     def serve_file(self, path, content_type):
         real_path = os.path.realpath(path)
         ...
         try:
             common = os.path.commonpath([STATIC_ROOT, real_path])
             if common != STATIC_ROOT:
                 self.send_error(404, "File not found")
                 return
     ```
  2. Tuy nhiên, `serve_file` là một phương thức dùng chung cho cả máy chủ, không chỉ riêng route `/static/`.
  3. Tại route phục vụ audio kiểm định `handle_verify00_serve_audio` (dòng 1005–1016):
     ```python
     def handle_verify00_serve_audio(self, case_id: str, phase: str):
         ...
         audio_path = canon_audio_path if canon_audio_path.exists() else (phase_dir / "audio.wav")
         ...
         self.serve_file(str(audio_path), "audio/wav")
     ```
  4. Vì `audio_path` là tệp âm thanh nằm trong thư mục lưu trữ ca kiểm định (ví dụ `data/verify00/cases/...` hoặc thư mục tạm của test runner), `os.path.commonpath([STATIC_ROOT, real_path])` trả về thư mục gốc của repository (`G:\NCKH_SEAP`), hoàn toàn khác với `STATIC_ROOT` (`G:\NCKH_SEAP\demo_app\static`).
  5. Hậu quả: Mọi request hợp lệ đến `/api/verify00/cases/<case_id>/phases/<phase>/audio` đều bị `serve_file` từ chối với mã lỗi `404 File not found`.

- **Bằng chứng độc lập (Reproduction Evidence):**
  Thẩm định viên chạy suite `tests/unit/test_audio_verify00_ui.py`:
  ```text
  =========================== short test summary info ===========================
  FAILED tests/unit/test_audio_verify00_ui.py::TestAudioVerify00UI::test_03_run_phase_simulated_before_and_after
  FAILED tests/unit/test_audio_verify00_ui.py::TestAudioVerify00UI::test_06_generate_paired_comparison_and_completed_status
  FAILED tests/unit/test_audio_verify00_ui.py::TestAudioVerify00UI::test_08_phase_retake_immutability
  FAILED tests/unit/test_audio_verify00_ui.py::TestAudioVerify00UI::test_11_non_wav_source_canonical_playback_truthful
  FAILED tests/unit/test_audio_verify00_ui.py::TestAudioVerify00UI::test_20_webm_opus_production_orchestration_provenance_and_serving
  =================== 5 failed, 23 passed in 75.70s (0:01:15) ===================
  ```
  Nhật ký máy chủ ghi nhận:
  ```text
  127.0.0.1 - - [22/Sep/2026 10:31:44] code 404, message File not found
  127.0.0.1 - - [22/Sep/2026 10:31:44] "GET /api/verify00/cases/CASE-UI-001/phases/before-r5/audio HTTP/1.1" 404 -
  ```
  Tất cả 5 bài test đều sập tại lệnh:
  `with urllib.request.urlopen(audio_url, timeout=5) as a_res:`
  với ngoại lệ:
  `urllib.error.HTTPError: HTTP Error 404: File not found`

---

## 3. Các Quan sát Bổ sung tại Vòng R2 (Secondary Observations)

### R2-F02 — P2 Reliability: Giới hạn đọc đồng bộ trong `_read_body_bounded`
- Hàm `_read_body_bounded` sử dụng `self.rfile.read(content_length)` để đọc toàn bộ payload một lần.
- Mặc dù `content_length` đã bị giới hạn ở 10MB/30MB (chống OOM), việc gọi `read()` đồng bộ trên luồng xử lý không có timeout cấp socket giữa các chunk có thể làm treo luồng phục vụ nếu client gửi dữ liệu dạng Slowloris (truyền từng byte chậm).
- *Đánh giá:* Chấp nhận được trong phạm vi local loopback prototype, nhưng cần ghi nhận như một hạn chế kiến trúc.

### R2-F03 — P2 Linguistic Scope: Độ bao phủ của từ điển từ láy
- `VIETNAMESE_REDUPLICATIONS` trong `src/seap/voice/student_corrector.py` hiện tại mới chứa danh sách cố định ~20 cặp từ láy thường gặp ("vui vui", "nho nhỏ", "ngày ngày"...).
- Trong ngữ pháp tiếng Việt thực tế, hệ thống từ láy toàn bộ và từ láy giảm thanh rất phong phú ("xa xa", "trăng trắng", "đo đỏ", "nhè nhẹ"...).
- *Đánh giá:* Anti cần ghi rõ trong docstring/README rằng đây là bộ lọc heuristic nguyên mẫu (prototype heuristic list), chưa phải là bộ phân tích hình thái học tiếng Việt hoàn chỉnh, tránh gây hiểu lầm cho hội đồng khoa học.

---

## 4. Yêu cầu Khắc phục Giao cho Anti (Assignment for Run 02 Remediation)

Để đạt được nghiệm thu chính thức ở vòng R2, Anti bắt buộc phải xử lý dứt điểm phát hiện hồi quy **R2-F01**:

1. **Khắc phục kiến trúc phục vụ tệp trong `demo_app/app.py`:**
   - Tách biệt hoặc tham số hóa phạm vi kiểm tra `allowed_roots` trong hàm phục vụ tệp.
   - Hoặc: Đặt việc kiểm tra `STATIC_ROOT` độc quyền tại nhánh route `/static/` (vốn đã có kiểm tra `commonpath([STATIC_ROOT, target_path]) == STATIC_ROOT` tại dòng 576), và cho phép `handle_verify00_serve_audio` kiểm tra containment trong thư mục lưu trữ ca kiểm định (`_verify_store.base_dir`).
   - Đảm bảo `/static/` vẫn chặn đứng 100% path traversal, đồng thời `/api/verify00/.../audio` phát lại âm thanh chính xác.
2. **Xác minh kiểm thử hồi quy:**
   - Chạy lại suite `pytest tests/unit/test_audio_verify00_ui.py` và đạt **28/28 PASS**.
   - Chạy lại suite `pytest tests/unit/test_audit_batch01_remediation.py` và duy trì **12/12 PASS**.
3. **Bàn giao kết quả:**
   - Nộp tài liệu bàn giao `ANTI_SEAP_AUDIT_REMEDIATION_BATCH01_R2_20260922.md` để Astra thẩm định lại.
