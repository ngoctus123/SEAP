# SEAP — Backlog Antigravity

Tham chiếu chính: docs/SEAP_Antigravity_Execution_Plan.md. Tất cả task chưa bắt đầu. Mỗi task cập nhật evidence trong docs/handoffs/Gn.md; checkbox chỉ đánh dấu khi acceptance đã đạt.

## G0 — Khảo sát và tính trung thực

- [x] G0.1 Inventory môi trường/repo/fixtures; output confirmed vs unverified, không secret.
- [x] G0.2 Git local/ignore nếu chưa có; audio, credentials, generated data không bị stage nhầm.
- [x] G0.3 Simulation/live và engine status; không ghép mock transcript với audio upload tùy ý.
- [x] G0.4 File request snapshot; test đổi file trong lúc chờ không lệch audio/result.
- [x] G0.5 Transcript rendering an toàn; markup hiện như text trong cả bảng.
- [x] G0.6 MIME recording đúng; browser evidence hoặc NOT RUN.
- [x] G0.7 Backend credential config; không lưu key browser, nhãn latency/claim được sửa đúng.
- [x] G0.8 Handoff kèm kiểm thử phù hợp và danh sách không chạy; Astra review.

## G1 — Nền tảng

- [x] G1.1 Python/Linux compatibility lock và Compose/host runbook; không dùng latest (Astra đã APPROVED trong phạm vi native Linux host đã thử; Dockerfile/Compose bảo lưu).
- [x] G1.2 Domain transitions và negative transition tests (Astra đã duyệt mức domain thuần Python; atomic fencing DB thuộc G1.7).
- [x] G1.3 Migrations upload/asset/run/stage/outbox/inbox + tenant constraints (Astra duy?t ph?m vi G1.3; 23/23 test reviewer PASS, 10/10 hash kh?p; evidence Linux Anti 67 unit v? 9 integration PASS. Xem docs/handoffs/ASTRA_G1_APPROVAL_AND_G14_TASK_20260908.md; ch?a bao g?m RLS/resource authorization G1.4).
- [x] G1.4 JWT verifier và resource authorization; cross-tenant/ownership tests (Astra đã APPROVED trong phạm vi native Linux Debian 12 WSL2, Python 3.11.2, PostgreSQL 16.15, RabbitMQ 3.10.8 thật; 130 unit PASS, 16 integration PASS, 8/8 audit steps exit 0, probes PASS. Xem docs/handoffs/ASTRA_G14_RUN05_REVIEW_20260915.md).
- [ ] G1.5 Idempotency fingerprint/unique constraints; duplicate/concurrent conflict tests trên PG.
- [ ] G1.6 Outbox dispatcher và publisher confirm; broker outage/recovery test.
- [ ] G1.7 Consumer dedup/claim/fencing; worker stale completion rejected.
- [ ] G1.8 Retry budget/circuit/DLQ và operator replay audit; bounded failure test.

## CVD — Thử nghiệm chọn từ theo audio và ngữ cảnh (ưu tiên mới)

Kế hoạch/giao Anti: [ASTRA_CVD_PLAN_AND_ANTI_ASSIGNMENT_20260915.md](../../../docs/handoffs/ASTRA_CVD_PLAN_AND_ANTI_ASSIGNMENT_20260915.md). Prototype free speech độc lập; chưa mở G1.5 hoặc tích hợp pipeline chính trong assignment này.

Review mới nhất: [ASTRA_CVD_RUN02_REVIEW_20260916.md](../../../docs/handoffs/ASTRA_CVD_RUN02_REVIEW_20260916.md) — REQUEST CHANGES. Astra đã đối chiếu chứng cứ Linux Python 3.11.2: 27 unit PASS, 0 failure/error/skip; 7 probe đạt, 14 không đạt, 1 ca alias Windows không áp dụng trên filesystem Linux. 16/16 hash khớp disk. Đã có chứng cứ môi trường đích; CVD-0/1 vẫn chưa duyệt do lỗi live guard, scores/alignment, preservation/provenance và failure handling. Anti sửa theo Run 02, không chờ corpus. Lượt đối chiếu artifact không phải Astra chạy lại Linux độc lập.

- [ ] CVD-0 Contracts, ADR/capability probe plan và corpus/consent/budget protocol.
- [ ] CVD-1 Audio QA + ASR/context/decision prototype mode shadow; offline tests và provenance.
- [ ] CVD-2 Live feasibility, held-out benchmark en/vi; Astra review trước auto-select.
- [ ] CVD-3 Tích hợp G2.4–G2.6/G3.4 sau G1 dependencies và CVD acceptance; chưa mở.

## G2 — Audio thật

- [ ] G2.1 Storage capability probe; version/checksum/multipart/resume/CORS documented.
- [ ] G2.2 Metadata API initiate/complete/status; audio không qua app payload.
- [ ] G2.3 VERIFYING worker, missing parts/checksum mismatch test.
- [ ] G2.4 Decoder QA/normalization resource caps, source timeline retained.
- [ ] G2.5 Một ASR adapter thật; model provenance, no mock fallback.
- [ ] G2.6 Word timing và manual-alignment state; asset/time bounds tests.
- [ ] G2.7 Stage checkpoint/restart và browser reload job test.

## G3 — Giá trị nghiệp vụ

- [ ] G3.1 Rubric thử nghiệm hai criteria + snapshot revision.
- [ ] G3.2 Evidence selection UI và validation word/audio/criterion ownership.
- [ ] G3.3 Review accept/reject/override + required reason và persistent decisions.
- [ ] G3.4 Transcript correction invalidates dependencies; finalize stale rejected.
- [ ] G3.5 Optimistic concurrency và append-only audit transaction tests.
- [ ] G3.6 HTML report v1/v2, provenance/hash; publish failure không đổi latest.
- [ ] G3.7 E2E giảng viên chấm/lưu/reload/report; ảnh và assertions nghiệp vụ.

## G4 — AI và thực nghiệm

- [ ] G4.1 Waveform pause candidates với ngưỡng versioned và gold labels.
- [ ] G4.2 Filler non-overlap/context; units/tokenizer của rate rõ ràng.
- [ ] G4.3 Semantic output schema/evidence/abstention + injection fixtures.
- [ ] G4.4 Benchmark thật; failed/mock excluded; gold-vs-ASR error propagation.
- [ ] G4.5 Pilot protocol, consent, counterbalancing và raw observations; limitations.

## G5 — Pilot tổ chức

- [ ] G5.1 Hold scope/dependency closure và release audit.
- [ ] G5.2 Purge coordinator race tests, partial failures, backup scope.
- [ ] G5.3 Encryption/TLS/key management verification từng hop; development limitations.
- [ ] G5.4 Provenance retention, audit checkpoint và restore rehearsal.
- [ ] G5.5 F1–F8 fault suite và final handoff có evidence thật.
