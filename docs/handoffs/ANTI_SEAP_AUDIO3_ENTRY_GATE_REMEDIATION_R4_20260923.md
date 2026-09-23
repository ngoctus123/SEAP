# Anti Handoff — Audio 3 Entry Gate Remediation R4 (Nested Root Namespace Isolation & Dependency Injection Parity)

- **Mã tài liệu:** `ANTI_SEAP_AUDIO3_ENTRY_GATE_REMEDIATION_R4_20260923.md`
- **Ngày thực hiện:** 23/09/2026
- **Người thực hiện:** Anti (Implementation Engineer / AppSec Specialist)
- **Thẩm định viên:** Astra (Lead Reviewer / Auditor)
- **Workspace:** `G:\NCKH_SEAP`
- **Branch:** `master`
- **Baseline HEAD:** `8f6f06d`
- **Remediation & Evidence Commit:** `0e8171b`
- **Ending HEAD:** `0e8171b` (Mã commit của toàn bộ mã nguồn remediation R4 và bằng chứng kiểm thử)
- **Trạng thái:** **READY FOR ASTRA REVIEW**
- **Audio 3 Gate Status:** **NO-GO** (Bảo lưu nghiêm ngặt trạng thái NO-GO; xác nhận tuyệt đối không sử dụng Audio 3 thật để chạy hay gỡ lỗi trong suốt quá trình xử lý).

---

## 1. Tóm tắt Khắc phục Findings Astra R4

Thực hiện đầy đủ toàn bộ các chỉ thị từ văn bản rà soát của Astra (`ASTRA_SEAP_AUDIO3_ENTRY_GATE_R3_REVIEW_AND_ANTI_R4_ASSIGNMENT_20260923.md`), giải quyết dứt điểm 3 findings:

### 1.1. A3-R4-F01 (P1) — Khắc phục Nested-Root Namespace Leak trong `SafeStoreResolver`
- **Nguyên nhân gốc rễ:**
  Trong kiến trúc runtime thực tế, `evidence_base_dir/fixtures/` nằm lồng bên trong `evidence_base_dir`. Vì `evidence_base_dir` là một phần tử của `store_roots`, cơ chế kiểm tra containment cũ của `SafeStoreResolver` chỉ xác định xem candidate path có nằm trong `store_roots` hay không. Do đó, request `store://fixtures/cross_scheme.wav` giải quyết thành một tệp nằm dưới `evidence_base_dir`, lọt qua containment check và được chấp nhận, phá vỡ nguyên tắc cách ly scheme namespace khi các root lồng nhau.
- **Biện pháp xử lý fail-closed:**
  Trong `SafeStoreResolver.resolve` (`src/seap/audio/store_resolver.py`), đối với scheme `store://`, bổ sung bước kiểm tra loại trừ namespace (namespace exclusion) bắt buộc:
  ```python
  if any(is_path_contained(cand, f_root) for f_root in self.fixture_roots):
      continue
  ```
  Nếu real path của candidate thuộc bất kỳ `fixture_root` nào (kể cả khi fixture root nằm lồng bên trong store root), candidate đó bị loại trừ ngay lập tức khỏi namespace `store://`.
- **Phạm vi bảo vệ:**
  Cả hai consumer `PronunciationService` và `AudioVerifyStore` đều dùng chung `SafeStoreResolver`, do đó giải pháp này có hiệu lực đồng bộ và nhất quán 100%.

### 1.2. A3-R4-F02 (P2) — Neo Default Evidence Root theo Injected `repo_root`
- **Nguyên nhân gốc rễ:**
  Trong `PronunciationService.__init__()`, khi caller inject `repo_root=temp_repo` mà không truyền `evidence_base_dir`, tham số này fallback về module-level constant `DEFAULT_RUNTIME_EVIDENCE_DIR` (vốn được bind tĩnh với global `REPO_ROOT` của module). Dẫn đến tình trạng evidence directory vẫn trỏ về repo thật thay vì `temp_repo / "data" / "pronunciation_evidence"`.
- **Biện pháp xử lý:**
  Tại `src/seap/pronunciation/service.py`, sửa fallback của `self.evidence_base_dir` để luôn dẫn xuất động từ `self.repo_root`:
  ```python
  self.evidence_base_dir = (
      Path(evidence_base_dir)
      if evidence_base_dir
      else self.repo_root / "data" / "pronunciation_evidence"
  )
  ```
  Đảm bảo tính độc lập hoàn toàn của trust boundary khi sử dụng Dependency Injection trong kiểm thử và môi trường biệt lập.

### 1.3. A3-R4-F03 (P2) — Giải trình Minh bạch Commit Lineage `d7e2d7d` -> `8f6f06d`
- **Bối cảnh:** Handoff R3 ghi Ending HEAD là `d7e2d7d`, tuy nhiên workspace thực tế của Astra quan sát là `8f6f06d`.
- **Giải trình truy xuất nguồn gốc (Traceability Explanation):**
  - Commit `8f6f06d` được tạo qua lệnh `git commit --amend` từ commit `d7e2d7d`.
  - Mục đích duy nhất của amend là cập nhật chính xác dòng văn bản ghi mã commit hash trong file tài liệu handoff R3 (`docs/handoffs/ANTI_SEAP_AUDIO3_ENTRY_GATE_REMEDIATION_R3_20260923.md`, dòng 10-11).
  - Kết quả kiểm chứng qua `git diff d7e2d7d 8f6f06d`:
    ```diff
    diff --git a/docs/handoffs/ANTI_SEAP_AUDIO3_ENTRY_GATE_REMEDIATION_R3_20260923.md b/docs/handoffs/ANTI_SEAP_AUDIO3_ENTRY_GATE_REMEDIATION_R3_20260923.md
    @@ -10,2 +10,2 @@
    -- **Ending HEAD:** `b6acafd`
    -- **Commit Hash:** `b6acafd` (hoặc amend hash tương ứng)
    +- **Ending HEAD:** `d7e2d7d`
    +- **Commit Hash:** `d7e2d7d`
    ```
  - **Khẳng định bảo mật:** Tuyệt đối **KHÔNG CÓ BẤT KỲ DÒNG MÃ NGUỒN NGHIỆP VỤ, MÃ BẢO MẬT HAY TEST CODE NÀO BỊ THAY ĐỔI** giữa `d7e2d7d` và `8f6f06d`.
  - Workspace code sạch, chỉ có file tài liệu word không liên quan `docs/SEAP_TOOL_PIPELINE_ARCHITECTURE.docx` ở trạng thái untracked.

---

## 2. Danh sách Tệp tin Thay đổi (Changed Files)

| STT | Tệp tin | Trạng thái | Nội dung thay đổi chính |
| :--- | :--- | :--- | :--- |
| 1 | [`src/seap/audio/store_resolver.py`](file:///G:/NCKH_SEAP/src/seap/audio/store_resolver.py) | Sửa đổi | Bổ sung namespace exclusion: loại trừ candidate khỏi `store://` nếu real path nằm trong bất kỳ `fixture_roots` nào. |
| 2 | [`src/seap/pronunciation/service.py`](file:///G:/NCKH_SEAP/src/seap/pronunciation/service.py) | Sửa đổi | Sửa fallback của `self.evidence_base_dir` thành `self.repo_root / "data" / "pronunciation_evidence"`. |
| 3 | [`tests/unit/test_audit_batch01_remediation.py`](file:///G:/NCKH_SEAP/tests/unit/test_audit_batch01_remediation.py) | Sửa đổi | Bổ sung 5 regression tests chuyên sâu cho R4 (Case A, B, C, D cho F01 và injected repo_root cho F02). |
| 4 | [`.gitignore`](file:///G:/NCKH_SEAP/.gitignore) | Sửa đổi | Thêm ngoại lệ `!tests/evidence/audio3_gate_r4/*.log` để theo dõi và commit bằng chứng kiểm thử raw. |
| 5 | `tests/evidence/audio3_gate_r4/*.log` | **MỚI** | 4 tệp bằng chứng kiểm thử raw output (UTF-8) lưu trực tiếp kết quả chạy thật của 4 gates. |
| 6 | [`AGENTS.md`](file:///G:/NCKH_SEAP/AGENTS.md) | Sửa đổi | Cập nhật con trỏ phục hồi ngữ cảnh trỏ tới tài liệu bàn giao R4 này. |
| 7 | [`docs/handoffs/ANTI_SEAP_AUDIO3_ENTRY_GATE_REMEDIATION_R4_20260923.md`](file:///G:/NCKH_SEAP/docs/handoffs/ANTI_SEAP_AUDIO3_ENTRY_GATE_REMEDIATION_R4_20260923.md) | **MỚI** | Tài liệu bàn giao chính thức cho Astra. |

---

## 3. Danh mục Regression Tests Mới (R4 Coverage)

Trong [`tests/unit/test_audit_batch01_remediation.py`](file:///G:/NCKH_SEAP/tests/unit/test_audit_batch01_remediation.py), Anti đã bổ sung 5 tests ranh giới trực tiếp theo đúng đặc tả của Astra:

1. **`test_r4_f01_nested_fixture_root_rejected_for_store_scheme_pronunciation_service` (Case A):**
   - Cấu trúc: Tạo `<evidence_base_dir>/fixtures/cross_scheme.wav`.
   - Kiểm chứng: `fixture://cross_scheme.wav` giải quyết thành công; `store://fixtures/cross_scheme.wav` bị từ chối fail-closed (`None`).
2. **`test_r4_f01_nested_fixture_root_rejected_for_store_scheme_audio_verify_store` (Case B):**
   - Cấu trúc: Tạo `<evidence_store_dir>/fixtures/cross_scheme.wav`.
   - Kiểm chứng: `fixture://cross_scheme.wav` giải quyết thành công; `store://fixtures/cross_scheme.wav` ném `FileNotFoundError` (fail-closed).
3. **`test_r4_f01_store_normal_path_still_works` (Case C):**
   - Cấu trúc: Tạo `<store-root>/normal.raw`.
   - Kiểm chứng: `store://normal.raw` giải quyết thành công trên cả `AudioVerifyStore` và `PronunciationService`.
4. **`test_r4_f01_symlink_into_fixture_subtree_rejected_for_store_scheme` (Case D):**
   - Cấu trúc: Tạo symlink dưới store namespace trỏ vào fixture artifact trong fixture subtree.
   - Kiểm chứng: `store://...` qua symlink bị từ chối dựa trên real path ownership (loại trừ vì target thuộc fixture subtree). Nếu hệ điều hành Windows thiếu privilege để tạo symlink, test skip có lý do rõ ràng.
5. **`test_r4_f02_injected_repo_root_governs_default_evidence_dir`:**
   - Cấu trúc: Khởi tạo `PronunciationService(repo_root=temp_repo)`.
   - Kiểm chứng: `service.evidence_base_dir.resolve()` bằng chính xác `(temp_repo / "data" / "pronunciation_evidence").resolve()`, hoàn toàn không tham chiếu tới `REPO_ROOT` toàn cục.

---

## 4. Lệnh Kiểm thử & Bằng chứng Thực thi Thật (Raw Evidence & Pass/Fail/Skip)

Toàn bộ các lệnh kiểm thử được chạy trong môi trường Python chuẩn của dự án (`.\.venv_isolated_py311\Scripts\python.exe` - Python 3.11.15 x64 trên Windows). Kết quả raw console output đã được lưu trữ nguyên vẹn dưới định dạng UTF-8 tại `tests/evidence/audio3_gate_r4/`.

### Gate 1: Bộ kiểm thử Remediation & Provenance R4
- **Lệnh thực thi:**
  ```powershell
  .\.venv_isolated_py311\Scripts\python.exe -m unittest tests/unit/test_audit_batch01_remediation.py
  ```
- **Bằng chứng raw:** [`tests/evidence/audio3_gate_r4/test_audit_batch01_remediation.log`](file:///G:/NCKH_SEAP/tests/evidence/audio3_gate_r4/test_audit_batch01_remediation.log)
- **Kết quả thực tế:**
  ```text
  Ran 33 tests in 0.292s
  OK
  ```
- **Thống kê:**
  - **PASS:** 33
  - **FAIL:** 0
  - **ERROR:** 0
  - **SKIP:** 0
  - **Tỷ lệ:** **100% PASS**

### Gate 2: Bộ kiểm thử Giao diện Âm thanh UI & Playback Verify00
- **Lệnh thực thi:**
  ```powershell
  .\.venv_isolated_py311\Scripts\python.exe -m unittest tests/unit/test_audio_verify00_ui.py
  ```
- **Bằng chứng raw:** [`tests/evidence/audio3_gate_r4/test_audio_verify00_ui.log`](file:///G:/NCKH_SEAP/tests/evidence/audio3_gate_r4/test_audio_verify00_ui.log)
- **Kết quả thực tế:**
  ```text
  Ran 28 tests in 9.612s
  OK
  ```
- **Thống kê:**
  - **PASS:** 28
  - **FAIL:** 0
  - **ERROR:** 0
  - **SKIP:** 0
  - **Tỷ lệ:** **100% PASS**

### Gate 3: Bộ kiểm thử Đánh giá Phát âm V0B
- **Lệnh thực thi:**
  ```powershell
  .\.venv_isolated_py311\Scripts\python.exe -m unittest tests/unit/test_pronunciation_v0b.py
  ```
- **Bằng chứng raw:** [`tests/evidence/audio3_gate_r4/test_pronunciation_v0b.log`](file:///G:/NCKH_SEAP/tests/evidence/audio3_gate_r4/test_pronunciation_v0b.log)
- **Kết quả thực tế:**
  ```text
  Ran 31 tests in 16.157s
  OK
  ```
- **Thống kê:**
  - **PASS:** 31
  - **FAIL:** 0
  - **ERROR:** 0
  - **SKIP:** 0
  - **Tỷ lệ:** **100% PASS**

### Gate 4: Full Unit Suite Regression Toàn hệ thống
- **Lệnh thực thi:**
  ```powershell
  .\.venv_isolated_py311\Scripts\python.exe -m unittest discover -s tests/unit -p "test_*.py"
  ```
- **Bằng chứng raw:** [`tests/evidence/audio3_gate_r4/full_unit_regression.log`](file:///G:/NCKH_SEAP/tests/evidence/audio3_gate_r4/full_unit_regression.log)
- **Kết quả thực tế:**
  ```text
  Ran 450 tests in 57.719s
  OK
  ```
- **Thống kê:**
  - **PASS:** 450
  - **FAIL:** 0
  - **ERROR:** 0
  - **SKIP:** 0
  - **Tỷ lệ:** **100% PASS (0 failures, 0 errors, 0 skips)**

---

## 5. Đối chiếu Definition of Done (DoD) của Astra R4

| STT | Tiêu chí Definition of Done (Astra R4) | Hiện trạng thực hiện | Kết quả |
| :--- | :--- | :--- | :--- |
| 1 | `store://fixtures/...` fail-closed khi fixture root nằm trong store root | Kiểm tra exclusion theo real path trong `SafeStoreResolver` | **ĐẠT** |
| 2 | `fixture://...` hợp lệ vẫn hoạt động bình thường | Case A & Case B test kiểm chứng `fixture://` resolve thành công | **ĐẠT** |
| 3 | `store://normal.raw` hợp lệ vẫn hoạt động bình thường | Case C test kiểm chứng `store://` đường dẫn chuẩn hoạt động tốt | **ĐẠT** |
| 4 | `PronunciationService` và `AudioVerifyStore` cùng verdict | Cùng sử dụng `SafeStoreResolver`, từ chối đồng nhất | **ĐẠT** |
| 5 | Injected `repo_root` tạo đúng default evidence root | Sửa fallback dẫn xuất từ `self.repo_root`; test F02 khẳng định | **ĐẠT** |
| 6 | R3 traversal / symlink / playback tests không regression | Toàn bộ 28 tests R3 & playback tests đạt 100% PASS | **ĐẠT** |
| 7 | Full unit suite không xuất hiện bất kỳ regression nào | 450/450 tests PASS, không có lỗi hay thất bại | **ĐẠT** |
| 8 | Raw test evidence được lưu trữ đầy đủ | Đã lưu 4 tệp log UTF-8 tại `tests/evidence/audio3_gate_r4/` | **ĐẠT** |
| 9 | Commit lineage được giải thích rõ ràng | Đã giải trình chi tiết commit amend giữa `d7e2d7d` và `8f6f06d` | **ĐẠT** |
| 10 | Trạng thái Audio 3 duy trì NO-GO | Không dùng Audio 3 thật; bàn giao Astra thẩm định | **ĐẠT** |

---

## 6. Cam kết & Trạng thái Audio 3

- **Trạng thái:** **READY FOR ASTRA REVIEW**
- **Xác nhận Audio 3:** Tuyệt đối duy trì trạng thái **AUDIO 3: NO-GO**. Không có bất kỳ dữ liệu âm thanh Audio 3 thật nào được truy cập, xử lý hoặc kiểm thử trong suốt quá trình triển khai và hoàn thiện R4. Anti tuyệt đối tuân thủ thẩm quyền: chỉ Astra mới có quyền đưa ra quyết định mở gate Audio 3 sau khi hoàn tất rà soát độc lập.
