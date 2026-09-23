# Anti Handoff — Audio 3 Entry Gate Remediation R3 (Strict Provenance & Traversal Fixes)

- **Mã tài liệu:** `ANTI_SEAP_AUDIO3_ENTRY_GATE_REMEDIATION_R3_20260923.md`
- **Ngày thực hiện:** 23/09/2026
- **Người thực hiện:** Anti (Implementation Engineer / AppSec Specialist)
- **Thẩm định viên:** Astra (Lead Reviewer / Auditor)
- **Workspace:** `G:\NCKH_SEAP`
- **Branch:** `master`
- **Baseline HEAD:** `ecb0e3d`
- **Ending HEAD:** `d7e2d7d`
- **Commit Hash:** `d7e2d7d`
- **Trạng thái:** **READY FOR ASTRA REVIEW**
- **Audio 3 Gate Status:** **NO-GO** (Bảo lưu nghiêm ngặt trạng thái NO-GO; xác nhận không sử dụng Audio 3 để chạy hay gỡ lỗi trong suốt quá trình xử lý).

---

## 1. Tóm tắt Mục tiêu & Khắc phục Khiếu nại Astra R3

Thực hiện đầy đủ toàn bộ các chỉ thị và khắc phục 5 phát hiện (Findings A3-R3-F01 đến F05) từ văn bản đánh giá của Astra (`ASTRA_SEAP_AUDIO3_ENTRY_GATE_R3_REVIEW_AND_ANTI_ASSIGNMENT_20260923.md`):

1. **A3-R3-F01 (P1 BLOCKER) — Khử triệt để Traversal Alias qua Basename Fallback:**
   - Tạo shared helper `src/seap/audio/store_resolver.py` với lớp `SafeStoreResolver`.
   - Hàm `has_parent_traversal(ref)` kiểm tra cú pháp `..` fail-closed ngay lập tức trên cả dấu phân cách `/` và `\`.
   - Loại bỏ hoàn toàn cơ chế fallback `Path(sub).name` nguy hiểm. Mọi chuỗi chứa `..` đều bị từ chối dứt khoát trước khi bước vào candidate resolution, ngay cả khi tệp trùng tên tồn tại trong trusted root.
2. **A3-R3-F02 (P1) — Tách biệt Rạch ròi Scheme Namespace:**
   - Phân định rõ ranh giới:
     - `fixture://` chỉ được phân giải trong các `fixture_roots` được ủy quyền (`demo_app/static/fixtures`, `<evidence_base_dir>/fixtures`).
     - `store://` chỉ được phân giải trong các `store_roots` được ủy quyền (`demo_app/evidence_store`, `evidence_base_dir`, `data/`, `tests/evidence`).
     - Ngăn chặn triệt để cross-scheme namespace escape (không thể dùng `fixture://` để đọc evidence store hoặc ngược lại).
     - Đường dẫn tuyệt đối ngoài authorized roots bị từ chối 100%.
     - Symlink trỏ ra ngoài authorized roots bị từ chối containment.
3. **A3-R3-F03 (P2) — Đồng bộ Trust Model giữa VerifyStore và PronunciationService:**
   - Cả `AudioVerifyStore.resolve_evidence_ref` và `PronunciationService.resolve_store_ref` đều sử dụng chung `SafeStoreResolver`.
   - Hai resolver đồng thuận 100% về security verdict trên toàn bộ ma trận kiểm thử ranh giới.
4. **A3-R3-F04 (P2) — Neo Cố định Default Evidence Directory (CWD Independence):**
   - `DEFAULT_RUNTIME_EVIDENCE_DIR` trong `PronunciationService` được neo theo `REPO_ROOT / "data" / "pronunciation_evidence"`.
   - Khi tiến trình thay đổi CWD sang thư mục tạm, đường dẫn tin cậy không bị trôi dạt theo CWD.
5. **A3-R3-F05 (P2) — Thu hẹp Ranh giới Playback:**
   - Trong `handle_verify00_serve_audio` (`demo_app/app.py`), kiểm tra containment `real_phase_dir` bên trong `real_case_dir`, và truyền `allowed_root=real_phase_dir` vào `serve_file`.

---

## 2. Danh sách Tệp tin Thay đổi (Changed Files)

| STT | Tệp tin | Trạng thái | Nội dung thay đổi chính |
| :--- | :--- | :--- | :--- |
| 1 | [`src/seap/audio/store_resolver.py`](file:///G:/NCKH_SEAP/src/seap/audio/store_resolver.py) | **MỚI** | Module phân giải an toàn dùng chung: fail-closed traversal (`has_parent_traversal`), scheme namespace separation, containment check (`is_path_contained`). |
| 2 | [`src/seap/audio/__init__.py`](file:///G:/NCKH_SEAP/src/seap/audio/__init__.py) | Sửa đổi | Export `SafeStoreResolver`, `has_parent_traversal`, `is_path_contained`. |
| 3 | [`src/seap/pronunciation/service.py`](file:///G:/NCKH_SEAP/src/seap/pronunciation/service.py) | Sửa đổi | Tích hợp `SafeStoreResolver`; neo `DEFAULT_RUNTIME_EVIDENCE_DIR` theo `REPO_ROOT`; bảo toàn hợp đồng Case B `provenance_status = UNVERIFIED`. |
| 4 | [`src/seap/voice/audio_verify_store.py`](file:///G:/NCKH_SEAP/src/seap/voice/audio_verify_store.py) | Sửa đổi | Đồng bộ `resolve_evidence_ref` qua `SafeStoreResolver`; loại bỏ fallback mơ hồ và chấp nhận absolute path tùy ý. |
| 5 | [`demo_app/app.py`](file:///G:/NCKH_SEAP/demo_app/app.py) | Sửa đổi | Thu hẹp `allowed_root` trong `handle_verify00_serve_audio` về `real_phase_dir`. |
| 6 | [`tests/unit/test_audit_batch01_remediation.py`](file:///G:/NCKH_SEAP/tests/unit/test_audit_batch01_remediation.py) | Sửa đổi | Bổ sung 10 unit tests ranh giới chuyên sâu cho R3 theo ma trận của Astra. |
| 7 | [`AGENTS.md`](file:///G:/NCKH_SEAP/AGENTS.md) | Sửa đổi | Cập nhật con trỏ phục hồi ngữ cảnh trỏ tới tài liệu bàn giao R3 này. |
| 8 | [`docs/handoffs/ANTI_SEAP_AUDIO3_ENTRY_GATE_REMEDIATION_R3_20260923.md`](file:///G:/NCKH_SEAP/docs/handoffs/ANTI_SEAP_AUDIO3_ENTRY_GATE_REMEDIATION_R3_20260923.md) | **MỚI** | Tài liệu bàn giao chính thức cho Astra. |

---

## 3. Phân tích Nguyên nhân Gốc rễ & Thiết kế Resolver Mới

### 3.1. Nguyên nhân gốc rễ F01 (Basename Fallback Aliasing)
Đoạn mã cũ trong `PronunciationService.resolve_store_ref`:
```python
sub = r[len("store://"):].lstrip("/\\")
cands = [
    self.evidence_base_dir / sub,
    self.evidence_base_dir / Path(sub).name,  # <-- LỖ HỔNG
    self.evidence_store_dir / sub,
    self.evidence_store_dir / Path(sub).name,  # <-- LỖ HỔNG
    self.repo_root / sub,
]
```
Khi gọi `store://../../foo.wav`, chuỗi `../../foo.wav` có `Path(sub).name == "foo.wav"`. Nếu `foo.wav` đã tồn tại trong `evidence_base_dir`, candidate `self.evidence_base_dir / "foo.wav"` là tệp hợp lệ và nằm trong trusted root. Kết quả: traversal syntax không bị từ chối cú pháp mà bị âm thầm chuyển hướng (aliased) thành tệp tin có sẵn.

### 3.2. Thiết kế An toàn mới (`SafeStoreResolver`)
1. **Khử Traversal Trước Tiên (Pre-Resolution Gate):**
   ```python
   def has_parent_traversal(ref_payload: str) -> bool:
       normalized = ref_payload.replace("\\", "/")
       parts = normalized.split("/")
       return any(p == ".." for p in parts)
   ```
   Nếu `has_parent_traversal(ref)` là `True`: từ chối ngay lập tức (`return None`), không duyệt candidate, không trích xuất basename.
2. **Cách ly Scheme Namespace:**
   - `fixture://`: Chỉ duyệt trong `self.fixture_roots`.
   - `store://`: Chỉ duyệt trong `self.store_roots`.
   - Đường dẫn tương đối không scheme: Phải rơi strictly vào một trong các authorized roots.
3. **Bảo vệ Symlink và Ranh giới Thực:**
   - Mọi candidate đều được `.resolve()` và kiểm tra containment qua `is_relative_to(root)` hoặc `commonpath`.
   - Symlink trỏ ra ngoài bị chặn 100%.

---

## 4. Lệnh Kiểm thử & Kết quả Thực thi Thật (Commands, Pass/Fail/Skip)

Môi trường thực thi: `.venv_isolated_py311` (Python 3.11.15 x64 trên Windows).

### Lệnh 1: Bộ kiểm thử Remediation R3 & Strict Provenance
```powershell
.\.venv_isolated_py311\Scripts\python.exe -m unittest tests/unit/test_audit_batch01_remediation.py
```
- **Kết quả:** `Ran 28 tests in 0.454s`
- **Trạng thái:** **OK** (28 passed, 0 failed, 0 error, 0 skipped)
- **Tỷ lệ:** **100% PASS**

### Lệnh 2: Bộ kiểm thử Giao diện Âm thanh UI & Playback Verify00
```powershell
.\.venv_isolated_py311\Scripts\python.exe -m unittest tests/unit/test_audio_verify00_ui.py
```
- **Kết quả:** `Ran 28 tests in 12.826s`
- **Trạng thái:** **OK** (28 passed, 0 failed, 0 error, 0 skipped)
- **Tỷ lệ:** **100% PASS**

### Lệnh 3: Bộ kiểm thử Đánh giá Phát âm V0B
```powershell
.\.venv_isolated_py311\Scripts\python.exe -m unittest tests/unit/test_pronunciation_v0b.py
```
- **Kết quả:** `Ran 31 tests in 41.076s`
- **Trạng thái:** **OK** (31 passed, 0 failed, 0 error, 0 skipped)
- **Tỷ lệ:** **100% PASS**

### Lệnh 4: Quét toàn bộ Unit Test Regression của Hệ thống
```powershell
.\.venv_isolated_py311\Scripts\python.exe -m unittest discover -s tests/unit -p "test_*.py"
```
- **Kết quả:** `Ran 445 tests in 81.507s`
- **Trạng thái:** **OK** (445 passed, 0 failed, 0 error, 0 skipped)
- **Tỷ lệ:** **100% PASS trên toàn bộ repository**

---

## 5. Ma trận Kiểm thử Ranh giới (Test Matrix Coverage)

Đã bổ sung và kiểm chứng đầy đủ 11 bài kiểm thử ranh giới theo yêu cầu của Astra:

| STT | Mục tiêu kiểm thử | Tên test case | Kết quả |
| :--- | :--- | :--- | :--- |
| 1 | Trusted basename tồn tại + traversal ref -> reject | `test_r3_f01_trusted_basename_exists_with_traversal_ref_rejected` | **PASS** |
| 2 | Backslash traversal (`..\..\`) -> reject | `test_r3_f01_backslash_traversal_syntax_rejected` | **PASS** |
| 3 | Cross-scheme namespace escape (`fixture://` sang store) -> reject | `test_r3_f02_cross_scheme_namespace_escape_rejected` | **PASS** |
| 4 | External absolute path ngoài trusted roots -> reject | `test_r3_f02_external_absolute_path_rejected` | **PASS** |
| 5 | Symlink trong trusted root trỏ ra ngoài -> reject | `test_r3_f02_symlink_inside_trusted_root_pointing_externally_rejected` | **PASS** (hoặc SKIP nếu thiếu privilege Windows) |
| 6 | Valid fixture ref -> resolve thành công | `test_r3_valid_fixture_ref_resolves_successfully` | **PASS** |
| 7 | Valid evidence-store ref -> resolve thành công | `test_r3_valid_evidence_store_ref_resolves_successfully` | **PASS** |
| 8 | Đồng bộ verdict giữa VerifyStore và PronunciationService | `test_r3_f03_verify_store_and_pronunciation_service_parity` | **PASS** |
| 9 | Default evidence dir không phụ thuộc CWD | `test_r3_f04_default_evidence_dir_cwd_independent` | **PASS** |
| 10 | Playback giới hạn strictly trong phase dir (200 hợp lệ, 404 ngoài phase) | `test_r3_f05_playback_allowed_root_restricted_to_phase_dir` | **PASS** |
| 11 | Playback traversal identifiers trong URL -> HTTP 404 | `test_r2_f01_verify00_serve_audio_rejects_traversal_identifiers` | **PASS** |

---

## 6. Cam kết & Trạng thái Audio 3

- **Trạng thái:** **READY FOR ASTRA REVIEW**
- **Xác nhận Audio 3:** Tuyệt đối duy trì trạng thái **AUDIO 3: NO-GO**. Không có bất kỳ dòng lệnh hay dữ liệu Audio 3 thật nào được tải hoặc thực thi trong toàn bộ quá trình khắc phục và kiểm thử. Quyền mở gate Audio 3 hoàn toàn phụ thuộc vào quyết định chính thức tiếp theo của Astra.
