# SEAP Checkpoint — Academic Reading Room UI/UX Redesign (Phases 1–4) & Approved Phase 5 Hardening (`2026-11-25`)

- **Timestamp:** `2026-11-25T09:55:00+07:00`
- **Workspace:** `G:\NCKH_SEAP`
- **Git HEAD:** `bfdad87` *(working tree uncommitted theo quy tắc Git isolation; không commit/push/reset)*
- **Status:** **COMPLETE & VERIFIED** — Wave 1–3 (`QT-01.1` → `QT-09.1`, trừ external blocker `QT-07.1`) **CLOSED**, đồng thời hoàn tất nâng cấp giao diện **Academic Reading Room (Phases 1–4, Layout A1)** và **Phase 5 Backend Hardening đã duyệt** theo phán quyết `APPROVED WITH CONDITIONS` của ChatGPT Independent Design Reviewer.

---

## 1. Tổng quan Hạng mục Hoàn thành & Được Phê duyệt

### A. Giao diện Academic Reading Room (Phases 1–4, Layout A1)
Triển khai theo [SEAP_UI_UX_RESEARCH_PROPOSAL.md](../../docs/design/SEAP_UI_UX_RESEARCH_PROPOSAL.md) và đánh giá độc lập từ ChatGPT (`VERDICT: APPROVED WITH CONDITIONS`):
- **Bảng màu & Hệ thị giác (Academic Reading Room):**
  - Canvas giấy ấm `#EEEDE7`, bề mặt đọc `#FBFAF6`, bề mặt phụ `#E6E6DD`, chữ chính `#111A13`, viền mảnh `#D4D4CC`.
  - Rail trái rừng sâu matte `#253A28` và màu nhấn chủ đạo `#1C4B29` (giữ nguyên toàn bộ badge trạng thái WCAG AA `VERIFIED`, `PROPOSED`, `ACCEPTED`, `OVERRIDDEN`, `STALE`, `UNCERTAIN`, `ABSTAINED`).
- **Typography:** `Source Serif 4` cho tiêu đề tài liệu/trang, `Be Vietnam Pro` cho UI & nội dung đọc, `JetBrains Mono` (`tabular-nums`) cho timestamp/chỉ số/hash.
- **Reviewer Layout A1:**
  - Desktop `264px minmax(0, 1fr) 416px` (`[data-rail-collapsed="true"]` thu gọn rail còn `56px`).
  - Cột trái: `#queueRail` (danh sách bài nộp có tìm kiếm + lọc trạng thái).
  - Cột giữa: Transcript workspace tích hợp nhúng `.audio-dock` (`Phát`, `-5s/+5s`, tốc độ `0.75x`/`1x`/`1.25x`, thanh trượt + marker `BR-06`).
  - Cột phải (`416px`): Rubric & Evidence panel, `.decision-footer-sticky` đặt `position: static` để không cắt ngang thẻ khi cuộn.
  - Responsive tablet/mobile (`<= 1024px`, `390×844`): `#queueRail` trở thành drawer trượt ở `y = 0` nổi trên `.topbar` với `#closeQueueDrawerBtn`; xếp chồng dọc gọn, `0` tràn ngang.
- **Kỷ luật Impeccable & Zero-XSS:**
  - Không viền trang trí `> 1px`, không thẻ lồng thẻ, không eyebrow, không `clamp()`, không `<style>` nội tuyến trong HTML, không `@import` trong CSS, `[hidden] { display: none !important; }`.
  - Kiến trúc ES Modules thuần DOM API (`createElement`/`textContent`/`DOMParser`, 0 `innerHTML`/eval/inline event): thêm `lib/formatters.js` (chứa `FEATURE_TYPE_LABELS` và bộ phân tích thuần đệ quy `formatProposalRationale` Việt hóa chuỗi lý giải của `CRIT-01` thay vì hiển thị raw Python dict), `components/audio_dock.js`, `components/transcript_viewer.js`, `components/report_parser.js`, `favicon.svg`.
- **Trang `/report` tiếng Việt & Bất biến Snapshot:**
  - Việt hóa toàn bộ hiển thị trên `/report` mà **không sửa** `src/seap/adapters/http/report_renderer.py` và giữ nguyên vẹn 10 nhãn audit được bảo vệ (`IS_LATEST`, `ARCHIVED (Not Latest)`, `Hash verified`, `content_sha256`, `run_id`, `rubric_revision_id`, `input_revision`, `storage_ref`, `published_by`, `published_at`).

### B. Phase 5 Backend Hardening (Chỉ phần Đã Duyệt)
- **`asr_mode` chỉ đọc trên `/workspace`:** `DevFixtureASRProvider.asr_mode = "dev-fixture"` (`src/seap/bootstrap/dev_seed.py`), `@property def asr_mode` trên `ServiceContainer` (`src/seap/bootstrap/container.py`), trả trường `asr_mode` trong `GET /api/v1/submissions/{id}/workspace` (`src/seap/adapters/http/routers/submissions.py`).
- **Siết chặt `criterion_id: UUID` bắt buộc:** `CreateEvidenceRequest.criterion_id: UUID` (`src/seap/adapters/http/schemas.py`) + guard tại `src/seap/adapters/http/routers/evidence.py`, loại bỏ hoàn toàn lỗi ép chuỗi `"None"`.
- **Đo `duration_ms` thực tế cho âm thanh không phải WAV:** `measure_audio_duration_ms(raw_bytes)` qua WAV header → `soundfile.info` → `canonicalize_audio` (`submissions.py`), loại bỏ fallback giả `1000ms` (trả `0` nếu không đo được và chặn bằng `AUDIO_DURATION_UNKNOWN` ở `evidence.py`).
- **Route `/favicon.ico`:** Phục vụ trực tiếp tại `src/seap/adapters/http/app.py` (`200 OK`).
- **HẠNG MỤC HOÃN (`DEFERRED` — CHƯA LÀM):** Lưu bền vững `rule_id`, `note`, `text_span` lên bảng/API `evidence` được hoãn có chủ đích theo phán quyết review (chờ thiết kế migration + API contract riêng; tuyệt đối không gắn control giả trên UI).

---

## 2. Danh sách Tệp Đã Tạo Mới & Chỉnh sửa

### Tệp tạo mới (7 tệp)
1. `docs/design/SEAP_UI_UX_RESEARCH_PROPOSAL.md` *(tài liệu nghiên cứu & đặc tả thiết kế 13 mục)*
2. `src/seap/adapters/http/static/favicon.svg`
3. `src/seap/adapters/http/static/lib/formatters.js`
4. `src/seap/adapters/http/static/components/audio_dock.js`
5. `src/seap/adapters/http/static/components/transcript_viewer.js`
6. `src/seap/adapters/http/static/components/report_parser.js`
7. `tests/unit/test_phase5_api_hardening.py` *(10 unit tests)*

### Tệp chỉnh sửa (17 tệp)
- **Backend Phase 5 (6):** `src/seap/bootstrap/dev_seed.py`, `src/seap/bootstrap/container.py`, `src/seap/adapters/http/routers/submissions.py`, `src/seap/adapters/http/schemas.py`, `src/seap/adapters/http/routers/evidence.py`, `src/seap/adapters/http/app.py`.
- **Frontend Phases 1–4 + Wave D Polish (10):** `src/seap/adapters/http/static/seap_ui.css`, `api_client.js`, `login.html`, `login.js`, `student.html`, `student.js`, `reviewer.html` (`body.reviewer-page`, `#closeQueueDrawerBtn`, `#evidenceForm novalidate`), `reviewer.js` (`formatProposalRationale`, `#closeQueueDrawerBtn`, `syncEvidenceTypeMode()`), `report.html`, `report.js`.
- **Contract Tests (1):** `tests/unit/test_frontend_ui_contracts.py` (`DesignSystemContractTests` đồng bộ token Academic Reading Room + lưới A1; giữ nguyên toàn bộ kiểm thử bảo mật, route và `BR-01..BR-15`).

### Vùng Được Bảo vệ (Đã đối chiếu Snapshot gốc `pre_impl_snapshot.txt` — Nguyên vẹn 100%)
- Không chỉnh sửa `demo_app/` *(chỉ 3 artifact runtime gitignored `demo_app/evidence_store/ASR-CANON-*.json` được `test_student_ui` ghi lại cùng kích thước)*.
- Không chỉnh sửa `src/seap/adapters/http/report_renderer.py`, `migrations/` (`001`–`007`), `docs/sql/seap_schema_full.sql`, `src/seap/voice/groq_adapter.py`, `.env`, hoặc lịch sử Git.

---

## 3. Bằng chứng Kiểm thử Thực tế (Sau Lần Sửa Cuối Cùng)

### A. Kiểm thử Tự động (`290/290` Python + `9/9` JS Syntax + `precheck-code` PASS)
- `seap_ops.ps1 -Action precheck-code`: **PASS** (`134` files scanned, `0` errors, `6` advisory warnings có sẵn từ trước).
- `tests.unit.test_frontend_ui_contracts` (12) + `tests.unit.test_phase5_api_hardening` (10) + `tests.unit.test_student_ui` (16): **38/38 OK** (`24.037s`).
- `tests.unit.test_adapters_storage_and_bootstrap` + `tests.unit.test_audio_canonicalize`: **28/28 OK** (`3.190s`).
- 10 core unit modules (`migration_007_schema`, `rubric_mapper`, `features_acoustic`, `features_linguistic`, `g1_*`, `flr_*`): **206/206 OK** (`5.135s`).
- PG16 Integration (`test_http_api_integration`): **12/12 OK** (`13.382s`).
- PG16 E2E Integration (`test_qt091_end_to_end_integration`): **6/6 OK** (`25.304s`).
- `node --check` trên toàn bộ 9 tệp `.js` trong `src/seap/adapters/http/static/`: **9/9 OK** (`exit 0`).
- `seap_ops.ps1 -Action clean-test-schemas -Apply`: **`0` orphaned schemas** (`[]`).

### B. Kiểm thử Trình duyệt Trực tiếp (`http://127.0.0.1:8001`, 4 Viewports)
Xác thực qua `BROWSER_HOST_FACTS` (`visited_origins: http://127.0.0.1:8001`, `blocked_origins: none`), `0` console errors, `0` uncaught pageerrors, `0` HTTP `>= 400`, `/favicon.ico` `200 OK`, `0` tràn ngang:
- **`/reviewer` (`1440×900`, `1280×800`, `1024×768`) & `/report` (`1440×900`)** *(subagent `925f5455-2b1b-49e7-9b40-c7a836eb0a75`)*: `#queueStatusFilter` `40px`, `#decisionAction` `40px`, `#submissionPicker` `34px` (1 dòng, 1 chevron SVG, không còn `▼`); `#closeQueueDrawerBtn` ẩn trên `>= 1280px`; tại `1024×768`, `#queueRail` nổi ở `y = 0` trên `.topbar` và đóng mở trơn tru; lý giải `CRIT-01` tiếng Việt sạch đẹp, đủ 10 nhãn audit bảo vệ.
- **`/student` (`1280×800`, `390×844`) & `/reviewer` (`390×844`)** *(subagent `99b4e13d-2cff-40ab-9137-b415f33000a6`)*: `.topbar` (`52px`/`61px`) cách `h1` `24px` không chồng đè, không có control giảng viên trên `/student`; trên `/reviewer` `390×844`, luồng dọc `.topbar` → `.audio-dock` → transcript → rubric sạch sẽ, `.decision-footer-sticky` là `position: static` không cắt thẻ, `#decisionAction` và `#queueStatusFilter` cao `44px` 1 dòng, drawer `300×844` nổi tại `y = 0` trên `.topbar` với `#closeQueueDrawerBtn` bấm đóng sạch (`data-drawer-open="false"`).

---

## 4. Ràng buộc Kỹ thuật Quan trọng (Không được phá vỡ ở các pha sau)
1. **Zero-XSS Static Scanner (`test_frontend_ui_contracts.py`):** Quét mọi `*.html` và `*.js` dưới `static/` cho `.innerHTML`, `.outerHTML`, `.insertAdjacentHTML(`, `eval(`, `on[a-z]+=`, `?token=` — **kể cả trong comment** không được chứa các chuỗi này.
2. **`DesignSystemContractTests`:** Bắt buộc giữ bộ hex Academic Reading Room, `.b-*` badge colors, `264px minmax(0, 1fr) 416px`, `[data-rail-collapsed="true"]` `56px`, `[hidden] { display: none !important; }`, `@media (max-width: 1024px)`, `@media print`, `prefers-reduced-motion`, 0 `<style>` trong HTML, 0 `@import` trong CSS.
3. **Quirk `<select>` của Chromium/Blink:** Đặt `display: block` trên `<select>` làm `select::picker-icon` (`▼`) rớt xuống dòng 2 (~61px). Luôn giữ `display: flex; align-items: center;` (hoặc `inline-flex` cho `.select-compact`) kết hợp `.select::picker-icon { display: none; }` (chỉ khôi phục trong `@media (forced-colors: active)`).
4. **Stacking Context & Specificity trong `seap_ui.css`:** Tuyệt đối không đặt `z-index` lên `.workspace-grid` (sẽ nhốt `.queue-rail` dưới `.topbar`); giữ specificity `.btn.rail-drawer-close` và `.queue-rail .field label`.

---

## 5. Trạng thái Môi trường & Hướng Tiếp theo
- **Môi trường phát triển sống:** Schema `seap_dev_live` trên WSL2 PG16 (`16/main`), storage `%LOCALAPPDATA%\SEAP\dev_live_store`. Khi mở context mới, kiểm tra bằng `seap_ops.ps1 -Action preflight` (và khởi chạy keepalive + `tools/run_seap_api.py` nếu máy vừa khởi động lại hoặc port `8001` chưa nghe).
- **Lựa chọn bước tiếp theo:**
  1. Nghiệm thu UI/UX Academic Reading Room + Phase 5 với ChatGPT Independent Reviewer.
  2. Triển khai **Wave 4 (`QT-10.1a/b/c`, `QT-10.2`, `QT-10.3`)** theo `SEAP-review/QUY_TRINH/02_CHECKLIST_LO_TRINH_BU_UU_TIEN.md`.
  3. Thiết kế migration & API contract cho phần Phase 5 hoãn (`rule_id`, `note`, `text_span`) hoặc đóng blocker `QT-07.1` (`src/seap/voice/groq_adapter.py`) khi có sign-off.
