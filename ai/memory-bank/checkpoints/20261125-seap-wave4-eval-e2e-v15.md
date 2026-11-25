# SEAP Checkpoint — Wave 4 Engineering Toolkit, Security & Playwright E2E, Master Doc v1.5 (`2026-11-25`)

- **Timestamp:** `2026-11-25T10:42:00+07:00`
- **Workspace:** `G:\NCKH_SEAP`
- **Status:** **`QT-10.1a` + `QT-10.3` CLOSED; `QT-10.2` Engineering Engine & `QT-10.1b/c` Corpus Pipeline READY** *(chờ thu thêm `>= 2` bài 2–5 phút + hoàn tất gán nhãn người dùng `human_verified=true` / `instructor_verified=true` để chạy `--mode official`; `QT-07.1` vẫn giữ cô lập ngoài Git).*

---

## 1. Hạng mục Hoàn thành Trong Đợt Này

1. **Quản trị Dữ liệu Thực nghiệm & Ẩn danh PII (`QT-10.1a` + Khung `QT-10.1b/c`):**
   - Tạo `src/seap/eval/schemas.py`, `tools/prepare_corpus_vi.py`, `tools/validate_gold_corpus.py`, và giao thức `SEAP-review/QUY_TRINH/artifacts/10_Informed_Consent_and_Anonymization_Protocol.md`.
   - Đã chuẩn hóa và ẩn danh một chiều `13` bài tiếng Việt từ `SEAP_VOICE/` sang `data/corpus_vi_v1/` (`S01..S13`: `9` bài `short_1_2m` `55s–119.9s`, `4` bài `standard_2_5m` `>= 120s`), tách riêng mẫu tiếng Anh `CASE-003` (`CTRL-EN-01`), lưu bảng đối chiếu cục bộ ngoài Git tại `data/corpus_vi_private/pii_vault.local.json`.
   - `validate_gold_corpus.py --allow-incomplete`: **0 lỗi cấu trúc, 0 rò rỉ PII**.
2. **Gói Đo lường Khoa học Tất định (`src/seap/eval/` — `QT-10.2`):**
   - Cài đặt thuần Python + NumPy: `asr_metrics.py` (chuẩn hóa NFC, `WER`, `CER`, `IT Term Error Rate`, phân tầng `SNR`/`Duration`), `evidence_metrics.py` (đối sánh 1–1 không chồng lấn `IoU >= 0.5` / collar `±500ms`), `error_propagation.py` ($\Delta \text{F1}$ Gold vs ASR), `agreement_metrics.py` (`Cohen's Kappa`, `Linear/Quadratic Weighted Kappa`, `Abstention Rate`, `Override Rate`), `efficiency_metrics.py` ($\Delta T$ kèm 95% Paired Bootstrap CI & `RTF`/`p50`/`p95`).
   - Tạo `tools/run_scientific_benchmark.py` (fail-closed ở `--mode official` nếu phát hiện `DevFixtureASRProvider` hoặc corpus chưa xác nhận; hỗ trợ `--mode synthetic-selftest`) và `tests/unit/test_scientific_eval_metrics.py`.
3. **Playwright E2E & Hồi quy Bảo mật (`QT-10.3`):**
   - `tests/e2e/test_reviewer_workflow_playwright.py`: chạy Chromium headless trên Uvicorn thật + PG16 (`seap_app_user` + `FORCE RLS`), kiểm chứng `/login` → `/student` (`BR-01`, `BR-14`) → `/reviewer` (Layout A1, rail `264px↔56px`, tạo `SPAN_DIRECT`, `ACCEPT`, `OVERRIDE` bắt buộc lý do, `F5` reload) → `/report` `v1` (`IS_LATEST`, `Hash verified`, 10 nhãn audit) → `reopen` + `BR-11` (`STALE`) → `reprocess` → `/report` `v2` (`ARCHIVED` ở `v1`) + `1024×768` / `390×844` không tràn ngang (`0` console/page/HTTP errors).
   - `tests/integration/test_qt103_security_regression.py`: kiểm thử PG16 cross-tenant RLS (`404`), horizontal/vertical escalation, `Authorization-First` (0 storage I/O khi thiếu quyền), XSS escaping, Path Traversal, `Range 416`, giới hạn upload và `409 Conflict`.
4. **Kiểm định Toàn kho Mã (Sau Lần Sửa Cuối):**
   - `seap_ops.ps1 -Action precheck-code`: **PASS** (`145` files scanned, `0` errors).
   - Toàn bộ **31 module kiểm thử (`23` unit + `7` PG16 `FORCE RLS` integration + `1` Playwright E2E)**: **`459/459 PASS` trong `135.024s` (`0` failures, `0` errors, `0` skipped, `EXIT_CODE=0`)**; log lưu tại `SEAP-review/QUY_TRINH/artifacts/qt10_3_full_regression_output.txt`.
   - `tools/run_scientific_benchmark.py --mode synthetic-selftest`: **PASS** (`4` samples), `--mode official`: fail-closed (`EXIT_CODE=2`).
   - `clean-test-schemas -Apply`: **`0` orphaned schemas**.
5. **Đồng bộ Hồ sơ Thiết kế 12 Bước lên `v1.5`:**
   - Cập nhật `SEAP_HO_SO_THIET_KE_TONG_HOP_12_BUOC.md` (Chương 6.4 Academic Reading Room, Chương 7, 8, 9, 10) và tái xuất bản `.docx`.

---

## 2. Vùng Bảo toàn & Hướng Tiếp theo

- **Vùng cấm chạm được giữ nguyên 100%:** `demo_app/`, `migrations/001–007`, `docs/sql/seap_schema_full.sql`, `report_renderer.py`, `src/seap/voice/groq_adapter.py`, `.env`, `.git/hooks/pre-push`, `.git/info/exclude`, `SEAP_VOICE/`.
- **Bước tiếp theo cho nhóm NCKH:**
  1. Thu bổ sung tối thiểu `2–7` bài thuyết trình tiếng Việt (`2–5 phút`) kèm phiếu đồng thuận, chạy lại `prepare_corpus_vi.py`, hoàn tất đối chiếu `gold_transcripts/` & `gold_labels/` và chạy `run_scientific_benchmark.py --mode official` với `SEAP_GROQ_API_KEY`.
  2. Chuyển sang **Wave 5 (`QT-11.1` → `QT-12.2`)**: sửa 4 điểm `docker-compose.yml`/`Dockerfile.api`, chạy Pilot Khoa CNTT, viết Báo cáo tổng kết & Slide bảo vệ 16:9.
