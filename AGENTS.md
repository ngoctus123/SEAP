# SEAP — Điểm khôi phục ngữ cảnh

**Điểm tiếp tục mới nhất (23/09/2026):** đọc `docs/handoffs/ANTI_SEAP_AUDIO3_ENTRY_GATE_REMEDIATION_R4_20260923.md` (kèm review trước đó `G:\SEAP-review\ASTRA_SEAP_AUDIO3_ENTRY_GATE_R3_REVIEW_AND_ANTI_R4_ASSIGNMENT_20260923.md`). Anti đã khắc phục triệt để A3-R4-F01 đến F03: bổ sung namespace exclusion trong `SafeStoreResolver` ngăn chặn nested fixture roots leak khi dùng `store://`, neo default evidence root theo injected `repo_root` trong `PronunciationService`, và giải trình minh bạch commit lineage giữa `d7e2d7d` và `8f6f06d`. Toàn bộ 450/450 unit tests PASS 100% (0 failures, 0 errors, 0 skips). Bằng chứng kiểm thử raw lưu tại `tests/evidence/audio3_gate_r4/`. Trạng thái: READY FOR ASTRA REVIEW. AUDIO 3: NO-GO.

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
