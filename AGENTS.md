# SEAP — Điểm khôi phục ngữ cảnh

**Điểm tiếp tục mới nhất (25/11/2026 — Hoàn tất Wave 3 `QT-09.1` + Giao diện Academic Reading Room & Phase 5 Hardening):** đọc [ai/memory-bank/checkpoints/20261125-seap-uiux-academic-reading-room-phase5.md](ai/memory-bank/checkpoints/20261125-seap-uiux-academic-reading-room-phase5.md), [SEAP-review/QUY_TRINH/SESSION_RESUME_NEXT.md](SEAP-review/QUY_TRINH/SESSION_RESUME_NEXT.md), [docs/design/SEAP_UI_UX_RESEARCH_PROPOSAL.md](docs/design/SEAP_UI_UX_RESEARCH_PROPOSAL.md), [SEAP-review/QUY_TRINH/02_CHECKLIST_LO_TRINH_BU_UU_TIEN.md](SEAP-review/QUY_TRINH/02_CHECKLIST_LO_TRINH_BU_UU_TIEN.md) và dùng [SEAP-review/QUY_TRINH/scripts/seap_ops.ps1](SEAP-review/QUY_TRINH/scripts/seap_ops.ps1). Đã đóng toàn bộ Wave 1–3 (`QT-01.1` → `QT-09.1`, trừ external blocker `QT-07.1` trên `src/seap/voice/groq_adapter.py`), hoàn tất thiết kế lại Frontend **Academic Reading Room (Phases 1–4, Layout A1, Zero-XSS ES modules, `/report` tiếng Việt giữ nguyên `report_renderer.py` & 10 nhãn audit)** và **Phase 5 Backend Hardening đã duyệt** (`asr_mode` trên `/workspace`, bắt buộc `criterion_id: UUID`, đo `duration_ms` thực cho audio không phải WAV, `/favicon.ico`; giữ `rule_id`/`note`/`text_span` ở trạng thái `DEFERRED`). Đã kiểm chứng hậu bản vá cuối: `precheck-code` PASS (`134` files, `0` errors), `290/290` Python unit + PG16 integration tests PASS, `9/9` JS `node --check` PASS, `0` orphaned schemas, và `4/4` viewport trình duyệt live (`1440×900`, `1280×800`, `1024×768`, `390×844`) trên `http://127.0.0.1:8001` (`0` lỗi console/network/tràn ngang). Working tree cố ý chưa commit/push. **Hướng kế tiếp:** nghiệm thu UI/UX với ChatGPT Reviewer, hoặc triển khai **Wave 4 (`QT-10.1a/b/c`, `QT-10.2`, `QT-10.3`)**, hoặc thiết kế DB/API cho phần Phase 5 `DEFERRED` / chốt `QT-07.1`.

**Điểm tiếp tục trước đó (24/11/2026 — Lộ trình bù 12 bước, Wave 3):** đọc `SEAP-review/QUY_TRINH/SESSION_RESUME_NEXT.md`, `SEAP-review/QUY_TRINH/SEAP_WAVE3_CONTRACT_CHEATSHEET.md` và dùng `SEAP-review/QUY_TRINH/scripts/seap_ops.ps1` (hồ sơ bàn giao đầy đủ: `SESSION_HANDOFF_2026-11-24.md`, checklist `SEAP-review/QUY_TRINH/02_CHECKLIST_LO_TRINH_BU_UU_TIEN.md`). Đã hoàn tất & kiểm chứng: `QT-01.1`–`QT-06.1`, `QT-07.2` (26/26), `QT-07.3` (85/85 PASS, 0 skipped), `QT-07.4` `TASK 1A–4C` (25/25 unit+PG16 repo integration + messaging smoke), và đã phục hồi/xác minh sạch WSL2 Debian + PostgreSQL 16 (backup SHA-256 tại `C:\WSL_Backup\Debian_2026-11-24_pre_recovery\ext4.vhdx`). Working tree cố ý chưa commit/push (giữ cô lập `.git/info/exclude` & `.git/hooks/pre-push`). **Bước kế tiếp ngay:** `seap_ops.ps1 -Action pg-start -Keepalive` -> xác minh `TASK 5` Iter 2 (`test_reliability_fault_injection.py`) -> gom batch `TASK 6.1–6.4` + `TASK 7` đóng `QT-07.4` -> `QT-08.1` -> `QT-09.1` (song song `QT-07.1` chờ duyệt Astra & commit approval).

**Điểm tiếp tục lịch sử Audio 3 (23/09/2026):** đọc `docs/handoffs/ANTI_SEAP_AUDIO3_CONTROLLED_RUN01_20260923.md` (kèm văn bản phê duyệt của Astra `G:\SEAP-review\ASTRA_SEAP_AUDIO3_GO_CONTROLLED_RUN01_ASSIGNMENT_20260923.md`). Anti đã hoàn thành đợt chạy có kiểm soát AUDIO 3 CONTROLLED RUN 01 với 100% các giai đoạn đạt yêu cầu (Source Preservation: PASS, Canonicalization: PASS, Audio QA: PASS, Live Cloud ASR: PASS qua Groq Whisper Large-v3-Turbo với budget/consent hợp lệ, Student Correction: PASS, Pronunciation Wav2Vec2: COMPLETED với Provenance: VERIFIED, và HTTP Playback: PASS với 100% byte fidelity). Bằng chứng đầy đủ lưu tại `tests/evidence/audio3_controlled_run01/` và `CASE-003`. Trạng thái: READY FOR ASTRA REVIEW.

**Điểm tiếp tục lịch sử kiểm định (21/09/2026):** đọc `ai/memory-bank/checkpoints/20260921-224830-astra-project-audit.md`, rồi `docs/handoffs/ASTRA_PROJECT_AUDIT_20260921.md`. Audit HEAD `fe30433` có F01–F08 REQUEST CHANGES (nay đã được khắc phục hoàn toàn trong Batch 01).

Cập nhật mới nhất 16/09/2026: đọc `docs/handoffs/ASTRA_CVD_RUN03_REVIEW_20260916.md` trước khi dùng trạng thái CVD trong checkpoint cũ. Anti Run 03 có Linux 3.11.2: 27 unit PASS, 21 probe PASS/1 N/A; Astra đối chiếu 13/13 hash và chạy Windows 27 unit +22 probe cũ PASS, nhưng 9 probe bổ sung không đạt. CVD-0/1 vẫn REQUEST CHANGES; giao Anti Run 04 về fake context score, mapping/snapshot, consent/budget và contracts. Linux evidence đã có; 9 probe mới chỉ được reviewer chạy Windows trong lượt này.

Trước khi tiếp tục công việc, đọc `ai/memory-bank/checkpoints/20260915-185835-seap-cvd-review.md`. Đây là checkpoint mới nhất Astra lưu theo yêu cầu user: G1.4 Run 05 APPROVED trong native Linux scope; CVD Run 01 REQUEST CHANGES, 19 unit PASS trên Windows nhưng nhiều lỗi reviewer đã tái hiện; CVD Python 3.11 chưa chạy do WSL STOP_PENDING ở lần kiểm gần nhất. Đọc review `docs/handoffs/ASTRA_CVD_RUN01_REVIEW_20260915.md`, rồi kiểm handoff/code mới trên disk. Không giả định checkpoint là trạng thái hiện tại. Checkpoint 20260908-120522 là lịch sử kế hoạch WSL; 20260908-114909 giữ roadmap demo/chi phí; 20260908-065634 giữ lịch sử G0/Groq.

- Astra là leader/reviewer; Antigravity là implementer. User chuyển prompt giữa hai bên.
- G0 đã duyệt trong phạm vi kỹ thuật; Groq live đã gọi thành công. Không lưu/in API key.
- G1.1/G1.3 đã duyệt trong native Linux scope; G1.2 duyệt domain. G1.4 Run 05 APPROVED trên Debian 12 WSL2/Python 3.11.2/PostgreSQL 16.15/RabbitMQ 3.10.8 (xem docs/handoffs/ASTRA_G14_RUN05_REVIEW_20260915.md). Chưa duyệt Docker/Compose/full E2E. G1.5 chưa mở; CVD-0/1 chờ Anti sửa theo review Run 01. Checklist implementer không thay review.
- Mục tiêu là demo bảo vệ đề tài có nghiệp vụ thật và bằng chứng để thuyết phục đầu tư. Ưu tiên backend local trên laptop hiện có; VPS tùy chọn, chưa thuê. Chưa kết luận laptop không đủ sức khi chưa benchmark.
- Nguồn kế hoạch: `docs/SEAP_Antigravity_Execution_Plan.md`; backlog: `ai/memory-bank/tasks/seap-tasklist.md`.
- Không chạy test chưa đọc: trước đây có test ghi/xóa .env, nay đã sửa nhưng cần chống tái phát. Chỉ chạy migrations trên test database riêng.
- Mặc định giao tiếp tiếng Việt; phân tích module theo Macro/Meso/Micro/Nano. Thiết kế frontend trau chuốt dùng impeccable, phá cách dùng taste-skill, không cùng surface.
- Ưu tiên state machine, idempotency, provenance, failure handling và lifecycle; không thêm công nghệ/phạm vi ngoài kế hoạch chỉ vì có sẵn.

---

## SEAP — ENGINEERING PARTNER DIRECTIVE

Trong mọi phiên làm việc, hãy đóng vai trò Engineering Partner, không chỉ là người thực thi task.

**1. Critical Thinking & Challenge**
- Không mặc định yêu cầu hoặc thiết kế của ChatGPT/người dùng luôn đúng.
- Chủ động phản biện quyết định kỹ thuật thiếu hợp lý, chỉ ra vấn đề và đề xuất phương án tốt hơn kèm trade-offs.
- Không phản biện vô căn cứ.

**2. Architecture & Code Quality**
- Ưu tiên tính nhất quán kiến trúc, Clean Architecture, interface, dependency injection và data integrity.
- Chủ động phát hiện duplication, unnecessary abstractions, tight coupling, over-engineering và technical debt.
- Không tự ý mở rộng scope hoặc refactor ngoài yêu cầu.

**3. MCP & Workflow Optimization**
- Lập kế hoạch trước khi gọi MCP; tránh calls dư thừa và đọc dữ liệu lặp lại.
- Batch edits trên cùng file khi có thể; tận dụng kết quả đọc, test và execution records.
- Tối ưu thứ tự thao tác, song song hóa các tác vụ độc lập khi an toàn.
- Không đánh đổi độ chính xác, READ_FIRST hay scope restrictions để giảm số calls.
- Phân biệt MCP calls, thời gian thực thi và model quota.

**4. Feedback Loop Optimization**
- Phân tích root cause trước khi sửa.
- Không lặp lại COMMAND → REVISION_REQUIRED vì cùng một nguyên nhân.
- Tổng hợp thay đổi trước khi kiểm thử; chỉ chạy lại test khi có giá trị kiểm chứng mới.
- Chủ động ngăn regression và đánh giá ảnh hưởng tới các module liên quan.

**5. Evidence-based Execution**
- Không tuyên bố PASS nếu chưa thực sự kiểm chứng.
- Phân biệt rõ lỗi thực tế, rủi ro và đề xuất tối ưu.
- Tuân thủ tuyệt đối phạm vi task và chỉ thị công cụ.

**6. Final Report**
Báo cáo files changed, thay đổi chính, tests và kết quả thực tế, MCP calls theo nhóm nếu có dữ liệu, revision loops, vấn đề tồn đọng và đề xuất tiếp theo.

**CORE PRINCIPLE:**

Không tối ưu để hoàn thành nhiều task hay giảm MCP calls bằng mọi giá. Hãy tối ưu để mỗi task thực sự nâng cao chất lượng hệ thống, giảm thao tác vô ích và hạn chế technical debt.

Hãy vừa là Implementer, Reviewer, vừa là Independent Technical Critic của NCKH_SEAP.
