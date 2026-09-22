# Astra review — SEAP Audit Remediation Batch 01 (F01–F08)

Date: 2026-09-22  
Reviewer: Astra (Reviewer / Lead Auditor)  
Author / Implementer: Anti  
Reviewed Target: `docs/handoffs/ANTI_SEAP_AUDIT_REMEDIATION_BATCH01_20260922.md`  
Reviewed HEAD Baseline: `fe30433d4a27c88e1dca529c1a8e6e01614471e2`  
Working Tree Diff: 7 tracked files modified (+331, -102), 2 new files (`tests/unit/test_audit_batch01_remediation.py`, `docs/handoffs/ANTI_SEAP_AUDIT_REMEDIATION_BATCH01_20260922.md`).  

Verdict: **ACCEPT BATCH 01 REMEDIATION.**  
All eight findings (**F01–F08**) identified in `ASTRA_PROJECT_AUDIT_20260921.md` have been conclusively resolved, independently tested, and verified against repo code, probe outputs, and on-disk artifacts.

---

## 1. Kết quả Kiểm định Độc lập Từng Finding

### F01 — P1: Static Route Path Traversal (ĐÃ ĐÓNG)
- **Mã nguồn:** [`demo_app/app.py:568–585, 1288–1310`](file:///G:/NCKH_SEAP/demo_app/app.py).
- **Cơ chế sửa đổi:** `STATIC_ROOT` được resolve bằng `os.path.realpath`. Cả `do_GET` và `serve_file` đều kiểm tra containment nghiêm ngặt bằng `os.path.commonpath([STATIC_ROOT, target_path]) == STATIC_ROOT`, đồng thời bóc tách leading slashes và giải mã URL `%2e%2e`.
- **Bằng chứng độc lập:** Rerun script `tmp/astra_audit_20260921.py`: probe gửi trực tiếp `/static/../../README.md` nhận status `[[404, "Not Found"]]`, `readme_match = false`, buffer `wfile` hoàn toàn rỗng. Bộ unit test `test_f01_*` (3 tests) bao quát cả URL encoding và directory traversal đều PASS.

### F02 — P1: Append-Only Evidence Collision Overwrite (ĐÃ ĐÓNG)
- **Mã nguồn:** [`src/seap/pronunciation/service.py:534–570`](file:///G:/NCKH_SEAP/src/seap/pronunciation/service.py).
- **Cơ chế sửa đổi:** `_persist_evidence` loại bỏ hoàn toàn pattern kiểm tra `exists()` rồi mở `"w"`. Chuyển sang tạo file độc quyền nguyên tử (`open(..., "xb")`), bắt `FileExistsError` để sinh revision có chuỗi thứ tự `_rev_{now_ts}_{seq}.json`.
- **Bằng chứng độc lập:** Probe reviewer lưu 3 lần liên tiếp với cùng một analysis ID và mock datetime cố định (`timestamp = 1234567890`): sinh đủ 3 file riêng biệt trên đĩa (`pronunciation_analysis.json`, `..._rev_1234567890.json`, `..._rev_1234567890_2.json`), `same_revision_path = false`, nội dung file thứ hai giữ nguyên `{"revision": 2}`.

### F03 — P1: Identity Provenance Run Record Validation & Namespace Isolation (ĐÃ ĐÓNG)
- **Mã nguồn:** [`src/seap/pronunciation/service.py:123–165, 300–390`](file:///G:/NCKH_SEAP/src/seap/pronunciation/service.py).
- **Cơ chế sửa đổi:** 
  1. Thắt chặt schema bắt buộc: run record phải là JSON object khác rỗng, bắt buộc có các trường băm nguồn, băm canonical, cờ chuyển đổi `conversion_applied` và store references.
  2. Bản ghi rỗng `{}` lập tức bị từ chối với `InvalidProvenanceError(code="RUN_RECORD_BINDING_MISMATCH")`.
  3. `resolve_run_record` giới hạn tra cứu nghiêm ngặt trong danh sách `trusted_dirs` (thư mục evidence dự án), từ chối mọi đường dẫn tuyệt đối tùy ý bên ngoài.
- **Bằng chứng độc lập:** Probe reviewer nạp `empty.json` (`{}`) nhận `provenance_status = "REJECTED"`, bắt đúng `InvalidProvenanceError`. Unit tests `test_f03_*` (3 tests) xác nhận bản ghi rỗng bị từ chối, đường dẫn ngoài thư mục bị từ chối, và bản ghi hợp lệ trong trusted store được nâng lên `VERIFIED`.

### F04 — P2: StudentCorrector Raw Transcript Contract & Reduplication (ĐÃ ĐÓNG)
- **Mã nguồn:** [`src/seap/voice/student_corrector.py:112–195, 278–282, 338–365`](file:///G:/NCKH_SEAP/src/seap/voice/student_corrector.py).
- **Cơ chế sửa đổi:**
  1. Loại bỏ việc `strip()` trên chuỗi trả về; `raw_transcript` được trả về nguyên vẹn 100% bao gồm cả khoảng trắng và ký tự ngắt dòng.
  2. Bổ sung từ điển từ láy tiếng Việt `VIETNAMESE_REDUPLICATIONS` (như "vui vui", "nho nhỏ", "ngày ngày", "người người"...), không gắn nhãn nói lắp sai lệch cho đặc trưng ngôn ngữ tự nhiên.
  3. Cơ chế tổng hợp `_synthesize_corrected` bóc tách dấu câu độc lập, đảm bảo khi xóa lặp từ thực sự ("thầy thầy.") thì dấu câu được bảo lưu chính xác ("thầy.") và đồng nhất giữa candidate với văn bản đã sửa.
- **Bằng chứng độc lập:** Probe reviewer với `"Em thấy vui vui."` trả về `candidates: []`, `raw: "Em thấy vui vui."`, `corrected: "Em thấy vui vui."`. Probe `"  Xin chào.  "` giữ nguyên chính xác khoảng trắng ngoài ở `raw`. Unit tests `test_f04_*` (3 tests) đều PASS.

### F05 — P1 Evidence: Handoff vs Artifact Reconciliation (ĐÃ ĐÓNG)
- **Tài liệu:** `docs/handoffs/ANTI_SEAP_AUDIT_REMEDIATION_BATCH01_20260922.md` Mục 4.
- **Đối chiếu:** Reviewer đã kiểm tra trực tiếp các artifact JSON trên đĩa tại `tests/evidence/pronunciation_v0b/RUN-003B/`:
  - `environment.json`: Host Windows 10 Build 19045, Python 3.11.15.
  - `pronunciation_v0b_test_execution_record.json`: Tổng thời gian 7 suites = 440.9844s, discovery stderr = 175.637s.
  - `performance_benchmark.json`: Model inference = 10.5102s, pipeline = 10.5562s, RTF = **0.6685**.
- **Kết luận:** Bảng đối chiếu của Anti đã giải trình trung thực nguyên nhân sai lệch (sao chép nhầm từ bản nháp đo trước khi tối ưu wheel CPU trên máy build 26100). Số liệu bảo vệ chính thức được chuẩn hóa theo đúng artifact trên đĩa: RTF **0.6685**, pipeline **10.56s**, 437 pass / 68 skip.

### F06 — Giới hạn Khoa học & Trung thực Học thuật (ĐÃ ĐÓNG)
- **Tài liệu:** [`README.md`](file:///G:/NCKH_SEAP/README.md) Mục 2 ("Scientific Integrity & Research Boundaries").
- **Ghi nhận:** Hệ thống đã tuyên bố minh bạch:
  1. Ngưỡng `-0.75` là `UNCALIBRATED_RESEARCH_THRESHOLD`, chưa đo kiểm trên corpus có nhãn chuyên gia.
  2. Thanh điệu đang ở trạng thái `PRESERVED_NOT_SCORED`.
  3. Chế độ `FREE_SPEECH` áp dụng chính sách dè dặt (tất cả đánh giá từ là `UNCERTAIN`).
  4. Khẳng định rõ ràng: pass unit tests và forced-alignment coverage không đồng nghĩa với độ chính xác sư phạm/chẩn đoán đã được kiểm chứng.

### F07 — P2: Capability Matrix & Phân định Kiến trúc Triển khai (ĐÃ ĐÓNG)
- **Tài liệu & Mã nguồn:** [`README.md`](file:///G:/NCKH_SEAP/README.md) Mục 1; [`deploy/Dockerfile.api`](file:///G:/NCKH_SEAP/deploy/Dockerfile.api); [`deploy/Dockerfile.worker`](file:///G:/NCKH_SEAP/deploy/Dockerfile.worker).
- **Ghi nhận:** Bảng Capability Matrix đã phân định rạch ròi 4 cấp độ:
  - **Designed:** Pure domain state machines (G1.1–G1.3).
  - **Target Architecture (Future Compose):** Celery + RabbitMQ + FastAPI adapter (`seap.adapters.*`, Docker Compose profile `app`).
  - **Verified Linux Scope:** PostgreSQL + RabbitMQ baseline (G1.4 approved native Linux scope).
  - **Working Local Runtime:** `demo_app/app.py` chạy trên ThreadingHTTPServer loopback (`127.0.0.1:8000`) và filesystem evidence store.
  - Hướng dẫn Quickstart local demo rõ ràng, không gây hiểu lầm hệ thống phân tán đã hoàn thiện.

### F08 — P2: HTTP Ingress Bounds & Resource Protection (ĐÃ ĐÓNG)
- **Mã nguồn:** [`demo_app/app.py:682–735, 805–820, 990–1005, 1060–1080`](file:///G:/NCKH_SEAP/demo_app/app.py).
- **Cơ chế sửa đổi:** Xây dựng `_get_safe_content_length` và `_read_body_bounded`. Kiểm tra header `Content-Length`: từ chối giá trị âm hoặc không phải số (400 Bad Request); từ chối payload vượt trần (413 Payload Too Large) với giới hạn cứng 10MB cho JSON và 30MB cho Audio/Multipart.
- **Bằng chứng độc lập:** Unit tests `test_f08_*` xác nhận chặn đứng các payload độc hại hoặc quá khổ trước khi phân bổ buffer bộ nhớ, triệt tiêu rủi ro cạn kiệt tài nguyên (OOM/DoS).

---

## 2. Kết quả Rerun Kiểm thử Độc lập của Reviewer

Các lệnh kiểm thử độc lập được chạy lại trên môi trường Python 3.11 cô lập (`G:\NCKH_SEAP\.venv_isolated_py311\Scripts\python.exe` với `HF_HUB_OFFLINE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONIOENCODING=utf-8`):

1. **Reviewer Probe (`tmp/astra_audit_20260921.py`):**
   ```text
   {"probe": "static_traversal_readme_only", "status": [[404, "Not Found"]], "readme_match": false}
   {"probe": "student_text", "input": "Em thấy vui vui.", "raw": "Em thấy vui vui.", "corrected": "Em thấy vui vui.", "candidates": []}
   {"probe": "student_text", "input": "  Xin chào.  ", "raw": "  Xin chào.  ", "corrected": "Xin chào.", "candidates": []}
   {"probe": "student_text", "input": "Em  xin\nchào", "raw": "Em  xin\nchào", "corrected": "Em xin chào", "candidates": []}
   {"probe": "append_only_collision", "same_revision_path": false, "second_file_now": {"revision": 2}, "file_count": 3}
   {"probe": "empty_identity_run_record", "provenance_status": "REJECTED", "error_type": "InvalidProvenanceError"}
   ```
   **Exit: 0 (Đạt 100% yêu cầu).**

2. **Bộ Test Chuyên biệt Batch 01 (`tests/unit/test_audit_batch01_remediation.py`):**
   - **12/12 PASS** in 0.187s.

3. **Bộ Hồi quy Student UI (`tests/unit/test_student_ui.py`):**
   - **16/16 PASS** in 88.83s.

4. **Bộ Hồi quy Pronunciation V0B (`tests/unit/test_pronunciation_v0b.py`):**
   - **31/31 PASS** in 21.05s.

---

## 3. Quyết định & Ranh giới Nhiệm vụ Kế tiếp (Next Assignment)

1. **Quyết định:**
   - **CHẤP THUẬN (ACCEPT) BATCH 01 REMEDIATION.**
   - Toàn bộ 8 findings F01–F08 từ phiên kiểm định ngày 21/09/2026 chính thức được đóng.
2. **Ranh giới:**
   - Quyết định này chỉ nghiệm thu các bản vá lỗi và sự trung thực dữ liệu cho nguyên mẫu hiện tại (Local Prototype).
   - Quyết định này **không** mở cổng G1.5, **không** công nhận hệ thống phân tán E2E hoàn chỉnh, và **không** chứng nhận độ chính xác sư phạm/chẩn đoán phát âm tiếng Việt.
3. **Nhiệm vụ bàn giao cho Anti:**
   - Tiến hành stage và commit các file đã sửa đổi thành một commit rõ ràng với thông điệp:  
     `fix(audit): resolve findings F01-F08 batch 01 remediation (security, append-only, provenance, corrector, honesty)`
   - Cập nhật điểm tiếp tục ngữ cảnh mới nhất trong `AGENTS.md` và memory checkpoint.
   - Sẵn sàng chuyển sang kế hoạch chuẩn bị bảo vệ đề tài / tài liệu báo cáo khoa học với số liệu đã được chuẩn hóa.
