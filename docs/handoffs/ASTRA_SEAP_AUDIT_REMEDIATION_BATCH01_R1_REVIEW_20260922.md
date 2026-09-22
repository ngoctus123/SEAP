# Astra Review — SEAP Audit Remediation Batch 01 (R1 Review)

- **Mã tài liệu:** `ASTRA_SEAP_AUDIT_REMEDIATION_BATCH01_R1_REVIEW_20260922.md`
- **Ngày lập:** 2026-09-22
- **Thẩm định viên:** Astra (Reviewer / Lead Auditor — Phối hợp `agency-code-reviewer` + `agency-reality-checker`)
- **Đơn vị thực hiện:** Anti (Implementer)
- **Mục tiêu thẩm định:** Đánh giá độc lập vòng 1 (Round 1 - R1) việc khắc phục 8 phát hiện F01–F08 theo báo cáo kiểm định `ASTRA_PROJECT_AUDIT_20260921.md` và tài liệu bàn giao `ANTI_SEAP_AUDIT_REMEDIATION_BATCH01_20260922.md`.
- **Reviewed HEAD Baseline:** `fe30433d4a27c88e1dca529c1a8e6e01614471e2`
- **Remediation Commit:** `cd1b5a00bc6b189ef43317227899d56122f8643d`
- **Quyết định thẩm định (Verdict):** **ACCEPT BATCH 01 REMEDIATION (ROUND 1)**.

---

## 1. Tóm tắt Quyết định & Phạm vi Thẩm định R1

Thẩm định viên Astra đã tiến hành kiểm định độc lập trực tiếp trên mã nguồn, cấu hình và kết quả thực thi probe cho toàn bộ 8 phát hiện (**F01–F08**) được nêu trong phiên kiểm định ngày 21/09/2026.

Kết quả kiểm tra mã nguồn (diff giữa `fe30433` và commit khắc phục `cd1b5a0`), đối chiếu artifact trên đĩa và chạy lại probe độc lập xác nhận:
1. **100% các vi phạm bảo mật, toàn vẹn dữ liệu, và contract hồi quy (F01, F02, F03, F04, F08) đã được xử lý triệt để.**
2. **Sự không nhất quán về số liệu thực nghiệm (F05) đã được giải trình và chuẩn hóa minh bạch theo artifact JSON thực tế trên đĩa.**
3. **Các ranh giới khoa học (F06) và ma trận năng lực kiến trúc (F07) đã được cập nhật trung thực, chính xác vào `README.md` và các tệp cấu hình Docker.**
4. **Bộ kiểm thử hồi quy mới gồm 12 bài test chuyên biệt (`tests/unit/test_audit_batch01_remediation.py`) đạt tỷ lệ 12/12 PASS.**

Chính thức phê duyệt đóng toàn bộ 8 phát hiện trong đợt khắc phục Batch 01 tại vòng đánh giá R1 này.

---

## 2. Thẩm tra Chi tiết Từng Finding (F01–F08)

### F01 — P1 Security: Static Route Path Traversal
- **Vấn đề ban đầu (21/09):** `demo_app/app.py` ghép nối trực tiếp path từ HTTP request vào thư mục static mà không kiểm tra containment. Probe gửi `/static/../../README.md` trả về `200 OK` và đọc file ngoài root repo.
- **Mã nguồn khắc phục:** [`demo_app/app.py:568–585, 1288–1310`](file:///G:/NCKH_SEAP/demo_app/app.py).
- **Cơ chế xử lý:**
  - `STATIC_ROOT = os.path.realpath(STATIC_DIR)` được chuẩn hóa đường dẫn tuyệt đối.
  - Cả hàm `do_GET` và `serve_file` đều kiểm tra tính thuộc về của path:
    `os.path.commonpath([STATIC_ROOT, target_path]) == STATIC_ROOT`
  - URL-decoding và bóc tách leading slashes được xử lý trước khi tính toán path; nếu path nằm ngoài `STATIC_ROOT` hoặc không tồn tại, hàm trả ngay `404 Not Found`.
- **Kiểm chứng độc lập (R1 Probe):**
  - Chạy probe `tmp/astra_audit_20260921.py`:
    `{"probe": "static_traversal_readme_only", "status": [[404, "Not Found"]], "readme_match": false}`
  - Unit tests `test_f01_static_legitimate_file_served`, `test_f01_static_traversal_parent_directory_rejected`, `test_f01_static_traversal_url_encoded_rejected`: **ALL PASS**.
- **Kết luận R1:** **CLOSED (P1 ĐÃ GIẢI QUYẾT).**

---

### F02 — P1 Integrity: Append-Only Evidence Collision Overwrite
- **Vấn đề ban đầu (21/09):** `src/seap/pronunciation/service.py` lưu file evidence với timestamp nguyên giây và mở file ở chế độ `"w"`. Khi có va chạm analysis ID trong cùng 1 giây, file trước bị ghi đè, phá vỡ tính bất biến append-only.
- **Mã nguồn khắc phục:** [`src/seap/pronunciation/service.py:534–570`](file:///G:/NCKH_SEAP/src/seap/pronunciation/service.py).
- **Cơ chế xử lý:**
  - Chuyển sang cơ chế tạo file độc quyền nguyên tử cấp hệ điều hành: `open(filepath, "xb")`.
  - Bắt biệt lệ `FileExistsError` để kích hoạt vòng lặp thử lại (retry sequence) sinh suffix thứ tự: `_rev_{timestamp}_{seq}.json`.
  - Tuyệt đối không dùng mô thức kiểm tra `exists()` rồi mới mở ghi (chống TOCTOU race condition).
- **Kiểm chứng độc lập (R1 Probe):**
  - Chạy probe `tmp/astra_audit_20260921.py` với 3 lần lưu liên tiếp cùng một analysis ID và mock datetime cố định (`timestamp = 1234567890`):
    `{"probe": "append_only_collision", "same_revision_path": false, "second_file_now": {"revision": 2}, "file_count": 3}`
  - Cả 3 file độc lập được tạo ra trên đĩa, revision 2 không bị ghi đè. Unit test `test_f02_append_only_collisions_create_distinct_revisions`: **PASS**.
- **Kết luận R1:** **CLOSED (P1 ĐÃ GIẢI QUYẾT).**

---

### F03 — P1 Integrity: Run Record Validation & Namespace Isolation
- **Vấn đề ban đầu (21/09):** Identity branch nâng trạng thái provenance lên `VERIFIED` ngay cả khi run record rỗng `{}` hoặc thiếu các trường băm/ràng buộc. `resolve_run_record` chấp nhận đường dẫn tuyệt đối bất kỳ trên máy.
- **Mã nguồn khắc phục:** [`src/seap/pronunciation/service.py:123–165, 300–390`](file:///G:/NCKH_SEAP/src/seap/pronunciation/service.py).
- **Cơ chế xử lý:**
  - Thiết lập schema bắt buộc cho Run Record: từ chối dictionary rỗng hoặc thiếu metadata cốt lõi (`session_id`, `student_id`, hash models/fixtures). Khi vi phạm, raise `InvalidProvenanceError(code="RUN_RECORD_BINDING_MISMATCH")`.
  - Cô lập không gian tìm kiếm: `resolve_run_record` giới hạn tra cứu nghiêm ngặt trong danh sách `trusted_dirs` (thư mục evidence được cấp phép của dự án), từ chối duyệt các file tùy ý bên ngoài hệ thống.
- **Kiểm chứng độc lập (R1 Probe):**
  - Chạy probe `tmp/astra_audit_20260921.py` nạp record rỗng `{}`:
    `{"probe": "empty_identity_run_record", "provenance_status": "REJECTED", "error_type": "InvalidProvenanceError"}`
  - Unit tests `test_f03_empty_identity_run_record_rejected`, `test_f03_arbitrary_untrusted_absolute_path_rejected`, `test_f03_valid_trusted_identity_run_record_verified`: **ALL PASS**.
- **Kết luận R1:** **CLOSED (P1 ĐÃ GIẢI QUYẾT).**

---

### F04 — P2 Quality: StudentCorrector Raw Contract & Reduplication
- **Vấn đề ban đầu (21/09):** `StudentCorrector` tự ý `strip()` chuỗi văn bản gốc làm sai lệch hợp đồng API (`raw_transcript`). Đồng thời gán nhãn nói lắp `STUTTER_DETECTOR` sai lệch cho các từ láy hợp lệ trong tiếng Việt ("vui vui"), và regex ghép dấu câu làm sai lệch giữa candidate và văn bản đã sửa.
- **Mã nguồn khắc phục:** [`src/seap/voice/student_corrector.py:112–195, 278–282, 338–365`](file:///G:/NCKH_SEAP/src/seap/voice/student_corrector.py).
- **Cơ chế xử lý:**
  - Bảo tồn nguyên vẹn 100% `raw_transcript` đầu vào (giữ nguyên toàn bộ khoảng trắng đầu/cuối và ký tự xuống dòng).
  - Tích hợp từ điển từ láy tiếng Việt tiêu chuẩn `VIETNAMESE_REDUPLICATIONS` (ví dụ: "vui vui", "nho nhỏ", "ngày ngày", "người người"...); các từ này được công nhận là phong cách ngôn ngữ tự nhiên, không bị gắn cờ lặp từ/nói lắp.
  - Thiết kế lại cơ chế tổng hợp `_synthesize_corrected`: bóc tách và duy trì dấu câu chính xác khi sửa lỗi nói lắp thực tế (ví dụ: "thầy thầy." -> sửa thành "thầy." đồng nhất với candidate).
- **Kiểm chứng độc lập (R1 Probe):**
  - Chạy probe `tmp/astra_audit_20260921.py`:
    - `input: "Em thấy vui vui."` -> `candidates: []`, `raw: "Em thấy vui vui."`, `corrected: "Em thấy vui vui."`.
    - `input: "  Xin chào.  "` -> `raw: "  Xin chào.  "`, `corrected: "Xin chào."`.
  - Unit tests `test_f04_*`: **ALL PASS**.
- **Kết luận R1:** **CLOSED (P2 ĐÃ GIẢI QUYẾT).**

---

### F05 — P1 Evidence: Handoff vs Artifact Reconciliation
- **Vấn đề ban đầu (21/09):** Báo cáo handoff RUN-003B ghi nhận số liệu lệch với artifact lưu trên đĩa (thời gian test 290.42s vs 440.98s, build 26100 vs 19045, RTF 1.2942 vs 0.6685).
- **Kiểm tra đối chứng (R1 Audit):**
  - Thẩm định viên kiểm tra trực tiếp các tệp JSON gốc tại `tests/evidence/pronunciation_v0b/RUN-003B/`:
    - `environment.json`: Host Windows 10 Pro Build 19045, Python 3.11.15.
    - `pronunciation_v0b_test_execution_record.json`: Tổng thời gian 7 suites = 440.9844s, discovery stderr = 175.637s.
    - `performance_benchmark.json`: Model inference = 10.5102s, pipeline = 10.5562s, RTF = **0.6685**.
- **Đánh giá giải trình:** Bảng đối chiếu mục 4 trong `docs/handoffs/ANTI_SEAP_AUDIT_REMEDIATION_BATCH01_20260922.md` đã giải thích rõ nguyên nhân do sơ suất copy số liệu từ bản nháp đo trên máy khác trước khi cập nhật CPU wheel. Toàn bộ số liệu chính thức dùng để bảo vệ đề tài đã được chuẩn hóa thống nhất theo đúng artifact thực tế trên đĩa:
  - **Pipeline duration: 10.56s (Inference: 10.51s)**.
  - **Real-Time Factor (RTF): 0.6685** trên CPU Intel x86_64.
- **Kết luận R1:** **CLOSED (P1 ĐÃ GIẢI QUYẾT).**

---

### F06 — Scientific Boundary: Ranh giới Khoa học & Trung thực Học thuật
- **Vấn đề ban đầu (21/09):** Ngưỡng -0.75 chưa calibrate; thanh điệu chỉ bảo tồn chưa chấm điểm; free speech đánh dấu UNCERTAIN. Cần tuyên bố rõ ranh giới để tránh ngộ nhận về độ chính xác chẩn đoán lâm sàng.
- **Tài liệu khắc phục:** [`README.md`](file:///G:/NCKH_SEAP/README.md) Mục 2 ("Scientific Integrity & Research Boundaries").
- **Ghi nhận thẩm định (R1):**
  - `README.md` đã công khai rõ ràng:
    1. Ngưỡng `-0.75` là `UNCALIBRATED_RESEARCH_THRESHOLD`.
    2. Thanh điệu tiếng Việt đang được giữ ở mức `PRESERVED_NOT_SCORED`.
    3. Chế độ nói tự do (`FREE_SPEECH`) áp dụng chính sách dè dặt, toàn bộ quyết định là `UNCERTAIN`.
    4. Khẳng định trung thực: Pass unit test và coverage thuật toán không thay thế cho nghiên cứu lâm sàng trên tập ngữ liệu chuyên gia có kiểm soát.
- **Kết luận R1:** **CLOSED (RANH GIỚI ĐÃ ĐƯỢC THIẾT LẬP RÕ).**

---

### F07 — P2 Clarity: Capability Matrix & Phân định Kiến trúc
- **Vấn đề ban đầu (21/09):** `deploy/Dockerfile.*` trỏ tới `seap.adapters.*` vốn chưa tồn tại trong source; tài liệu mô tả dễ gây hiểu nhầm hệ thống phân tán Celery/FastAPI/RabbitMQ đã chạy trọn vẹn.
- **Mã nguồn & Tài liệu khắc phục:** [`README.md`](file:///G:/NCKH_SEAP/README.md) Mục 1; [`deploy/Dockerfile.api`](file:///G:/NCKH_SEAP/deploy/Dockerfile.api); [`deploy/Dockerfile.worker`](file:///G:/NCKH_SEAP/deploy/Dockerfile.worker).
- **Ghi nhận thẩm định (R1):**
  - Bảng Capability Matrix 4 tầng đã được ban hành:
    - **Designed:** State machines miền lõi (G1.1–G1.3).
    - **Target Architecture (Future Compose):** Celery + RabbitMQ + FastAPI adapter (`seap.adapters.*`, Docker Compose profile `app`).
    - **Verified Linux Scope:** PostgreSQL + RabbitMQ baseline (G1.4 approved native Linux scope).
    - **Working Local Runtime:** `demo_app/app.py` chạy trên ThreadingHTTPServer loopback (`127.0.0.1:8000`) và filesystem evidence store.
  - Các tệp Dockerfile đã được bổ sung chú thích rõ ràng là target kiến trúc tương lai.
- **Kết luận R1:** **CLOSED (P2 ĐÃ GIẢI QUYẾT).**

---

### F08 — P2 Reliability: HTTP Ingress Bounds & Resource Protection
- **Vấn đề ban đầu (21/09):** `demo_app/app.py` đọc trực tiếp `Content-Length` mà không kiểm tra chặn kích thước payload hay giá trị không hợp lệ tại tầng ingress, tiềm ẩn nguy cơ cạn kiệt bộ nhớ (OOM/DoS).
- **Mã nguồn khắc phục:** [`demo_app/app.py:682–735, 805–820, 990–1005, 1060–1080`](file:///G:/NCKH_SEAP/demo_app/app.py).
- **Cơ chế xử lý:**
  - Xây dựng hai hàm tiện ích kiểm soát: `_get_safe_content_length` và `_read_body_bounded`.
  - Chặn đứng `Content-Length` âm hoặc không phải số nguyên hợp lệ (trả mã `400 Bad Request`).
  - Áp dụng trần dung lượng cứng: tối đa **10 MB** cho JSON payload và tối đa **30 MB** cho Audio/Multipart payload (vượt ngưỡng trả mã `413 Payload Too Large`).
- **Kiểm chứng độc lập (R1 Probe):**
  - Unit tests `test_f08_invalid_content_length_rejected` và `test_f08_oversized_payload_rejected_with_413`: **ALL PASS**.
- **Kết luận R1:** **CLOSED (P2 ĐÃ GIẢI QUYẾT).**

---

## 3. Tổng hợp Bằng chứng Thực thi Vòng R1 (Test Suite & Probes)

Toàn bộ các bài kiểm tra được Astra thực thi trực tiếp trên môi trường cô lập:
`G:\NCKH_SEAP\.venv_isolated_py311\Scripts\python.exe` với `HF_HUB_OFFLINE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONIOENCODING=utf-8`:

```text
============================= test session starts =============================
platform win32 -- Python 3.11.15, pytest-9.1.1, pluggy-1.6.0
rootdir: G:\NCKH_SEAP
configfile: pyproject.toml
collected 12 items

tests/unit/test_audit_batch01_remediation.py::TestAuditBatch01Remediation::test_f01_static_legitimate_file_served PASSED [  8%]
tests/unit/test_audit_batch01_remediation.py::TestAuditBatch01Remediation::test_f01_static_traversal_parent_directory_rejected PASSED [ 16%]
tests/unit/test_audit_batch01_remediation.py::TestAuditBatch01Remediation::test_f01_static_traversal_url_encoded_rejected PASSED [ 25%]
tests/unit/test_audit_batch01_remediation.py::TestAuditBatch01Remediation::test_f02_append_only_collisions_create_distinct_revisions PASSED [ 33%]
tests/unit/test_audit_batch01_remediation.py::TestAuditBatch01Remediation::test_f03_arbitrary_untrusted_absolute_path_rejected PASSED [ 41%]
tests/unit/test_audit_batch01_remediation.py::TestAuditBatch01Remediation::test_f03_empty_identity_run_record_rejected PASSED [ 50%]
tests/unit/test_audit_batch01_remediation.py::TestAuditBatch01Remediation::test_f03_valid_trusted_identity_run_record_verified PASSED [ 58%]
tests/unit/test_audit_batch01_remediation.py::TestAuditBatch01Remediation::test_f04_genuine_stutter_with_punctuation_properly_repaired PASSED [ 66%]
tests/unit/test_audit_batch01_remediation.py::TestAuditBatch01Remediation::test_f04_raw_transcript_contract_preserved_completely PASSED [ 75%]
tests/unit/test_audit_batch01_remediation.py::TestAuditBatch01Remediation::test_f04_vietnamese_reduplication_not_flagged_as_stutter PASSED [ 83%]
tests/unit/test_audit_batch01_remediation.py::TestAuditBatch01Remediation::test_f08_invalid_content_length_rejected PASSED [ 91%]
tests/unit/test_audit_batch01_remediation.py::TestAuditBatch01Remediation::test_f08_oversized_payload_rejected_with_413 PASSED [100%]

============================= 12 passed in 8.74s ==============================
```

---

## 4. Quyết định Nghiệm thu R1 & Kế hoạch Tiếp theo (Next Steps)

### 4.1. Quyết định Thẩm định R1:
- **CHẤP THUẬN (ACCEPT) KẾT QUẢ KHẮC PHỤC BATCH 01.**
- Toàn bộ 8 phát hiện F01–F08 từ tài liệu audit ngày 21/09/2026 chính thức được đóng tại vòng R1.
- Ghi nhận trạng thái commit sạch sẽ tại HEAD `cd1b5a00bc6b189ef43317227899d56122f8643d`.

### 4.2. Ranh giới & Cam kết:
- Nghiệm thu này áp dụng cho nguyên mẫu hoạt động cục bộ (Local Runtime Prototype) và độ trung thực dữ liệu bằng chứng (Evidence Integrity).
- Không cấp phép tuyên bố độ chính xác sư phạm/chẩn đoán y tế khi chưa có thử nghiệm lâm sàng độc lập.
- Không mở cổng G1.5 cho đến khi có kế hoạch triển khai cụ thể được phê duyệt.
- Tiếp tục bảo toàn các tài liệu Word riêng biệt của người dùng (`docs/SEAP_TOOL_PIPELINE_ARCHITECTURE.docx`).

### 4.3. Nhiệm vụ Kế tiếp:
1. Duy trì tính toàn vẹn của memory bank và trạng thái repository.
2. Chuẩn bị tài liệu hồ sơ nghiên cứu khoa học / đề án thuyết trình (pitching) với bộ số liệu thực tế đã được chuẩn hóa (RTF 0.6685, pipeline 10.56s).
