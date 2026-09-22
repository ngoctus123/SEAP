# Anti Handoff — Audio 3 Entry Gate Remediation (R2 Fixes & Strict Provenance)

- **Mã tài liệu:** `ANTI_SEAP_AUDIO3_ENTRY_GATE_REMEDIATION_20260922.md`
- **Ngày thực hiện:** 22/09/2026
- **Người thực hiện:** Anti (Implementation Engineer / Task Executor)
- **Thẩm định viên:** Astra (Lead Auditor / Reviewer)
- **Workspace:** `G:\NCKH_SEAP`
- **Branch:** `master`
- **Baseline HEAD:** `68ce601`
- **Ending HEAD:** `afd76a3`
- **Trạng thái:** **READY FOR ASTRA REVIEW**
- **Audio 3 Gate Status:** **NO-GO** (Bảo lưu nghiêm ngặt trạng thái NO-GO; không sử dụng Audio 3 để chạy hay debug).

---

## 1. Tóm tắt Mục tiêu & Phạm vi Thực thi

Thực hiện toàn bộ các chỉ thị từ văn bản blocker của Astra (`G:\SEAP-review\ASTRA_SEAP_AUDIO3_GATE_SYNC_BLOCKER_20260922.md`) và kết quả thẩm định vòng R2 (`docs/handoffs/ASTRA_SEAP_AUDIT_REMEDIATION_BATCH01_R2_REVIEW_20260922.md`):

1. **Khắc phục dứt điểm hồi quy R2-F01 (Playback Trust Boundary):**
   - Sửa phương thức `serve_file` trong `demo_app/app.py` để tham số hóa `allowed_root` (mặc định vẫn là `STATIC_ROOT`).
   - Cập nhật route phục vụ audio kiểm chứng `handle_verify00_serve_audio` trong `demo_app/app.py`: kiểm tra containment của `case_dir` bên trong `_verify_store.root_dir`, khử nguy cơ path traversal trong `case_id`/`phase`, và truyền `allowed_root=store_root` vào `serve_file`.
2. **Siết chặt nguồn gốc dữ liệu âm thanh (Strict Provenance Hardening):**
   - Cập nhật `src/seap/pronunciation/service.py`: bổ sung `_get_trusted_store_dirs()` và `is_store_path_trusted()` để khóa cứng `resolve_store_ref` trong các thư mục tin cậy (`fixtures`, `evidence_store`, `evidence_base_dir`, `data/`, `tests/evidence`).
   - Ngăn chặn triệt để việc khai báo audio store ref trỏ tới các tệp tin tùy ý ngoài hệ thống (arbitrary filesystem paths) hoặc directory traversal (`store://../../`).
   - Siết chặt xác thực mã băm và tệp trên đĩa cho cả nhánh có đối tượng `CanonicalizationProvenance` (Case A) và nhánh tham số rời (Case B).
3. **Bổ sung bài kiểm thử hồi quy chuyên biệt:**
   - Cập nhật `tests/unit/test_audit_batch01_remediation.py`: thêm 6 bài kiểm thử mới cho R2-F01 và Strict Provenance.
   - Xác minh toàn bộ 28/28 bài test UI trong `tests/unit/test_audio_verify00_ui.py` đã vượt qua 100%.

---

## 2. Danh sách Tệp tin Thay đổi (Changed Files)

| STT | Tệp tin | Thay đổi chính |
| :--- | :--- | :--- |
| 1 | [`demo_app/app.py`](file:///G:/NCKH_SEAP/demo_app/app.py) | Tham số hóa `allowed_root` trong `serve_file`; bảo vệ và cấp quyền root `_verify_store.root_dir` cho `handle_verify00_serve_audio`. |
| 2 | [`src/seap/pronunciation/service.py`](file:///G:/NCKH_SEAP/src/seap/pronunciation/service.py) | Thêm `_get_trusted_store_dirs`, `is_store_path_trusted`; siết chặt `resolve_store_ref` và kiểm tra đĩa cho Case B. |
| 3 | [`tests/unit/test_audit_batch01_remediation.py`](file:///G:/NCKH_SEAP/tests/unit/test_audit_batch01_remediation.py) | Bổ sung 6 unit tests kiểm tra trust boundary audio playback, traversal rejection, và strict store ref rejection. |
| 4 | [`AGENTS.md`](file:///G:/NCKH_SEAP/AGENTS.md) | Cập nhật con trỏ phục hồi ngữ cảnh trỏ tới tài liệu bàn giao remediation này. |
| 5 | [`docs/handoffs/ANTI_SEAP_AUDIO3_ENTRY_GATE_REMEDIATION_20260922.md`](file:///G:/NCKH_SEAP/docs/handoffs/ANTI_SEAP_AUDIO3_ENTRY_GATE_REMEDIATION_20260922.md) | Tài liệu bàn giao chính thức cho Astra. |

---

## 3. Lệnh Kiểm thử & Kết quả Thực thi (Commands, Pass/Fail/Skip)

Môi trường thực thi: `.venv_isolated_py311` (Python 3.11.15 x64 trên Windows).

### Lệnh 1: Quét kiểm thử hồi quy giao diện âm thanh UI Verify00
```powershell
.\.venv_isolated_py311\Scripts\python.exe -m unittest tests/unit/test_audio_verify00_ui.py
```
- **Kết quả:** `Ran 28 tests in 10.682s`
- **Trạng thái:** **OK** (28 passed, 0 failed, 0 error, 0 skipped)
- **Tỷ lệ:** **100% PASS**

### Lệnh 2: Quét kiểm thử bộ unit test Remediation & Provenance
```powershell
.\.venv_isolated_py311\Scripts\python.exe -m unittest tests/unit/test_audit_batch01_remediation.py
```
- **Kết quả:** `Ran 18 tests in 0.282s`
- **Trạng thái:** **OK** (18 passed, 0 failed, 0 error, 0 skipped)
- **Tỷ lệ:** **100% PASS** (12 bài cũ + 6 bài mới bổ sung)

---

## 4. Chi tiết Xác minh Luồng Phát Âm thanh (Playback Verification)

### 4.1. Nguyên nhân gốc rễ (Root Cause) của R2-F01
Tại commit `cd1b5a00bc6b189ef43317227899d56122f8643d`, bản vá F01 đã thêm đoạn mã sau vào hàm dùng chung `serve_file`:
```python
common = os.path.commonpath([STATIC_ROOT, real_path])
if common != STATIC_ROOT:
    self.send_error(404, "File not found")
    return
```
Do hàm `serve_file` được dùng chung cho cả route static và route phát âm thanh kiểm định `handle_verify00_serve_audio` (vốn lưu tệp âm thanh trong `_verify_store.root_dir` nằm ngoài `STATIC_ROOT`), mọi yêu cầu phát lại âm thanh hợp lệ đều bị chặn với lỗi HTTP 404.

### 4.2. Giải pháp kỹ thuật đã áp dụng
1. **Tham số hóa `allowed_root` với fallback an toàn:**
   ```python
   def serve_file(self, path, content_type, allowed_root=None):
       real_path = os.path.realpath(path)
       if not os.path.isfile(real_path):
           self.send_error(404, "File not found")
           return
       effective_root = os.path.realpath(allowed_root or STATIC_ROOT)
       try:
           common = os.path.commonpath([effective_root, real_path])
           if common != effective_root:
               self.send_error(404, "File not found")
               return
       except Exception:
           self.send_error(404, "File not found")
           return
       ...
   ```
2. **Phân định ranh giới tin cậy tại `handle_verify00_serve_audio`:**
   - Chuẩn hóa và làm sạch `case_id` và `phase` bằng `os.path.basename`. Nếu có ký tự lạ hoặc đường dẫn trượt (`..`, `/`, `\`), từ chối ngay với HTTP 404.
   - Xác thực `commonpath([store_root, real_case_dir]) == store_root` để đảm bảo ca kiểm định bắt buộc nằm trong thư mục gốc của kho lưu trữ verify.
   - Gọi `self.serve_file(str(audio_path), "audio/wav", allowed_root=store_root)`.

### 4.3. Bằng chứng kiểm thử
- `test_03_run_phase_simulated_before_and_after`: `GET /api/verify00/cases/CASE-UI-001/phases/BEFORE/audio` trả về HTTP 200, Content-Type `audio/wav`, dung lượng byte > 0.
- `test_11_non_wav_source_canonical_playback_truthful`: `GET .../phases/before-r5/audio` trả về HTTP 200, Content-Type `audio/wav`.
- `test_20_webm_opus_production_orchestration_provenance_and_serving`: `GET .../phases/BEFORE-R8/audio` trả về HTTP 200, Content-Type `audio/wav`.
- `test_r2_f01_serve_file_allows_verify_store_root`: Unit test độc lập xác minh `serve_file` phục vụ thành công dữ liệu âm thanh khi truyền `allowed_root`.
- `test_r2_f01_serve_file_rejects_file_outside_allowed_root`: Unit test độc lập xác minh tệp nằm ngoài `allowed_root` bị từ chối 100% với HTTP 404.
- `test_r2_f01_verify00_serve_audio_rejects_traversal_identifiers`: Unit test độc lập xác minh các yêu cầu trượt thư mục trong `case_id` hoặc `phase` đều trả về HTTP 404.

---

## 5. Chi tiết Xác minh Tính Nghiêm ngặt Nguồn gốc (Provenance Verification)

### 5.1. Khóa cứng Namespace của Audio Store References
Trong `src/seap/pronunciation/service.py`:
- Thêm cơ chế kiểm tra `is_store_path_trusted(path)` với danh sách các thư mục gốc được ủy quyền (`self._get_trusted_store_dirs()`):
  - `self.evidence_base_dir`
  - `self.evidence_base_dir / "fixtures"`
  - `self.evidence_store_dir`
  - `self.repo_root / "demo_app" / "static" / "fixtures"`
  - `self.repo_root / "demo_app" / "evidence_store"`
  - `self.repo_root / "tests" / "evidence"`
  - `self.repo_root / "data"`
- Trong `resolve_store_ref(ref)`:
  - Khi `ref` là đường dẫn tuyệt đối: bắt buộc phải thuộc một trong các namespace tin cậy trên; nếu nằm ngoài, hàm lập tức trả về `None`.
  - Khi `ref` dạng `fixture://` hoặc `store://`: sau khi ghép đường dẫn, tiến hành `resolve()` và kiểm tra `is_store_path_trusted()`. Nếu có hành vi trượt thư mục (`store://../../`), trả về `None`.
  - Khi `ref` là đường dẫn tương đối: chỉ chấp nhận nếu tệp tồn tại và nằm trong namespace tin cậy.

### 5.2. Xác thực Đĩa cho Nhánh Tham số Rời (Case B)
Trong `PronunciationService.analyze()`:
- Bổ sung xác thực tệp trên đĩa cho `source_audio_store_ref` và `canonical_audio_store_ref` khi không dùng tiền tố bộ nhớ ảo `memory://`.
- Kiểm tra tính tồn tại và hợp lệ trong namespace tin cậy (nếu không đạt, ném `InvalidProvenanceError` mã `SOURCE_REF_NOT_FOUND` hoặc `CANONICAL_REF_NOT_FOUND`).
- Kiểm tra mã băm SHA-256 thực tế của các byte trên đĩa so với mã băm đã khai báo (nếu lệch, ném `SOURCE_STORE_HASH_MISMATCH` hoặc `CANONICAL_STORE_HASH_MISMATCH`).

### 5.3. Bằng chứng kiểm thử
- `test_strict_provenance_store_ref_outside_trusted_namespaces_rejected`: PASS.
- `test_strict_provenance_analyze_rejects_untrusted_source_store_ref`: PASS.
- `test_strict_provenance_analyze_rejects_disk_hash_mismatch`: PASS.

---

## 6. Trạng thái và Cam kết về Audio 3

- **Trạng thái:** **READY FOR ASTRA REVIEW**
- **Cam kết Audio 3:** Audio 3 duy trì trạng thái **NO-GO**. Không có bài kiểm thử hay đoạn mã nào sử dụng Audio 3 để chạy thử nghiệm trước khi Astra chính thức thẩm định và phê duyệt trên workspace `G:\NCKH_SEAP`.
