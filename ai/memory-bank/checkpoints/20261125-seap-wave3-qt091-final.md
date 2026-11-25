# SEAP Checkpoint — Wave 3 Complete (`QT-09.1` Closed, 2026-11-25)

- **Timestamp:** `2026-11-25T02:27:00+07:00`
- **Workspace:** `G:\NCKH_SEAP`
- **Status:** **`QT-08.1` + `QT-09.1` CLOSED (Wave 3 Complete except external blocker `QT-07.1`)**

## Verified Deliverables (`QT-09.1`)
- **Dev Seed & Fixture ASR (`src/seap/bootstrap/dev_seed.py`):**
  - Đồng bộ preset UUIDs (`1111...`, `2222...`, `3333...`, `4444...`) với `api_client.js`.
  - Tạo file WAV thuyết trình 45 giây có khoảng lặng 3 giây (`build_vietnamese_presentation_wav`) và `DevFixtureASRProvider` cho chế độ `--asr-mode dev-fixture`.
  - Cô lập từng transaction theo `provider.tenant_session(...)` tương thích PG16 `FORCE RLS`.
- **Live Server CLI Runner (`tools/run_seap_api.py`):**
  - Hỗ trợ `--host`, `--port`, `--admin-dsn`, `--app-dsn`, `--schema`, `--storage-root`, `--inline-pipeline`, `--asr-mode` (`live` mặc định fail-closed | `dev-fixture`), `--seed-dev`, `--seed-sample`; chặn cờ dev khi `SEAP_ENV=production`.
- **Full-Stack PG16 E2E Suite (`tests/integration/test_qt091_end_to_end_integration.py`):**
  - `6/6 PASS` trên PG16 + `seap_app_user` + `FORCE RLS` (45s WAV -> pipeline -> HITL review/reload -> report `v1` -> reopen + BR-11 transcript correction `STALE` -> reprocess -> report `v2`, cùng kiểm chứng fail-closed audio hỏng/im lặng, lỗi mạng ASR và chặn chưa đồng ý consent).
- **Live Uvicorn + Browser E2E Walkthrough (`http://127.0.0.1:8001`):**
  - Xác nhận qua `BROWSER_HOST_FACTS` (`visited_origins: http://127.0.0.1:8001`, `blocked_origins: none`): `/login` -> `/student` (consent unchecked, `blob:` audio, zero teacher controls) -> `/reviewer` (3 cột desktop `1440x900`, `#pronSimulationBadge` BR-15, CRIT-01 `ACCEPT`, CRIT-02 `OVERRIDE 8.5`, F5 persist) -> `/report` `v1` (`IS_LATEST`, `Hash verified`, `sha_v1 = 67d56c9b47814f65a167af1cc1494e8ef44d00310cfe485eec69724fd3b99887`) -> reopen + BR-11 transcript edit (`STALE`, `#inputRevisionLabel = Revision 2`, `#finalizeBtn` disabled) -> `#reprocessRunBtn` -> `OVERRIDE 9.0` -> `/report` `v2` (`IS_LATEST`, `sha_v2 = b57b00b578e9978591c2cb7eaf1c3ab18fce8594e3b05023bf5ad0f2ab17e823`, chuyển ngược `v1` hiện `ARCHIVED (Not Latest)`). Console error = `0`, Page error = `0`.
  - Đã dừng server tạm và dọn sạch schema `test_e2e_e584e8b27706` + thư mục temp.
- **Full Precheck & 27-Module Regression Suite:**
  - `seap_ops.ps1 -Action precheck-code`: **PASS** (`133` files scanned, `0 errors`, `6 advisory warnings`).
  - `unittest` 27 module (21 unit + 6 PG16 integration): **`433/433 PASS` trong `86.839s` (`0 skipped`, `0 failures`, `0 errors`, `EXIT_CODE=0`)**.
  - Artifact log: `SEAP-review/QUY_TRINH/artifacts/qt09_1_e2e_and_regression_output.txt`.
- **Checklist:** `[x] QT-08.1`, `[x] QT-09.1` đã tick trong `SEAP-review/QUY_TRINH/02_CHECKLIST_LO_TRINH_BU_UU_TIEN.md`.

## Environment & Git Isolation
- PostgreSQL 16 (`16/main`, WSL2 Debian): `online`, `0` orphaned schemas (`MATCHED_ORPHANED_SCHEMAS (0): []`).
- Git Isolation preserved: không commit/push (`HEAD` giữ ở `bfdad87`); không sửa `.env`, `demo_app/`, migrations `001–006`, `src/seap/voice/groq_adapter.py` (`QT-07.1` vẫn là blocker ngoài phạm vi).

## Next Milestone (Wave 4)
- `QT-10.1a`, `QT-10.1b`, `QT-10.1c` (Validation 3 mẫu audio thuyết trình thật + trích xuất bằng chứng thực nghiệm)
- `QT-10.2` (Benchmark latency & resource footprint end-to-end)
- `QT-10.3` (Security / Privacy / RLS / Fail-closed / Provenance Audit chính thức)
- Giải quyết blocker ngoài `QT-07.1` (`src/seap/voice/groq_adapter.py`) sau khi nhận sign-off cần thiết.
