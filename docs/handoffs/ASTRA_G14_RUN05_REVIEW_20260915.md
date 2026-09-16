# Astra review Run 05 — APPROVED trong phạm vi native Linux G1.4

Ngày: 2026-09-15. Reviewer: Astra. Đối chiếu handoff Run 05 với `ASTRA_G14_RUN04_REVIEW_20260915.md`, code và bằng chứng chạy độc lập.

## Quyết định

**Duyệt G1.4 trên Debian 12 WSL2, Python 3.11.2, PostgreSQL 16.15 và RabbitMQ 3.10.8 thật.** Các điều kiện nghiệm thu Run 04 đã đạt trong phạm vi dưới đây. Lượt này chưa triển khai hoặc mở công việc G1.5.

| Hạng mục reviewer chạy | Kết quả |
|---|---|
| Unit G1 | 130 PASS, 0 error/failure/skip |
| Integration baseline + auth/RLS | 16/16 PASS, 0 error/failure/skip |
| Script audit nguyên bản | Bash chạy trực tiếp file trên disk; 8/8 steps exit 0, toàn script exit 0; không cần chuẩn hóa trong bộ nhớ |
| Lifecycle DBAPI sau commit + query mới | Database tenant bằng registry tenant, khác null |
| Lifecycle SQLAlchemy sau commit | Database tenant bằng registry tenant, khác null |
| Cleanup scope synthetic-secret probe | Formatted traceback không có marker; context không giữ marker; cause=None |
| SQLSTATE synthetic-marker rejection | PASS |
| Migration 001 → 002 | users.is_active hiện diện, truy vấn cột thành công |
| App role | superuser=false, bypassrls=false; kiểm ownership trong integration PASS |
| Integrity | 27/27 SHA-256 khớp `offline-run-05/file_hashes.json` |
| Cleanup | 0 schema test sau suite và sau probes |
| Health trước/sau | PostgreSQL/RabbitMQ exit 0 |
| Dependencies | Existing venv, pip check PASS; không phải clean-install mới |

## Đóng findings Run 04

1. **P1 schema/resolver:** migration SQL và Alembic thêm `is_active BOOLEAN NOT NULL DEFAULT TRUE`; fixture bỏ `password_hash`. Mapping hợp lệ, forged uid, missing mapping, unassigned 403, inactive 403, role mismatch 403, cross-tenant 404 và body tamper đều được suite thực thi PASS.
2. **P1 fail-closed transaction:** SAVEPOINT và ROLLBACK TO SAVEPOINT sau INSERT bị RLS từ chối cho phép UPDATE/DELETE tiếp tục kiểm tra 0 rows. Ca thực chạy PASS.
3. **P2 lifecycle:** nested same-tenant phát lại SET LOCAL trên psycopg2 và SQLAlchemy; nhánh SQLAlchemy mở transaction khi cần. Hai probe driver thật của Run 04 nay cho tenant DB khớp registry. Hợp đồng này phục hồi context khi vào nested scope; không đồng nghĩa mọi query tùy ý sau commit đều tự có context nếu caller chưa vào lại scope.
4. **P2 reporting/SQLSTATE:** mã đã lọc SQLSTATE và xóa cause/context trên lỗi đi ra từ `tenant_transaction_scope`; unit và synthetic probes hiện có PASS. Duyệt các đường được thử, không xác nhận tuyên bố “zero-leak tuyệt đối toàn object graph” cho mọi entry point, traceback locals hoặc công cụ ghi lỗi tùy ý.
5. **P2 Bash CRLF:** file script có 0 CRLF; `.gitattributes` quy định LF. Reviewer gọi Bash trực tiếp file gốc, thành công đủ 8 bước.

## Evidence và lệnh tái hiện

- `docs/handoffs/evidence/g1-4/astra-run05-live-20260915/`: `unit_tests.log`, `integration_tests.log`, `file_hashes.json`, dependency checks, telemetry, service health và cleanup.
- `docs/handoffs/evidence/g1-4/astra-run05-review-20260915/launch.py`: launcher test-only, xác nhận Python 3.11/LF và gọi script nguyên bản. `audit_console.log` ghi kết quả tổng hợp.
- `docs/handoffs/evidence/g1-4/astra-run05-review-20260915/probes.py` và `probes.json`: bản probe reviewer chạy độc lập, so hash với Run 05, lưu output vào thư mục mới.

```powershell
wsl -d Debian -u seap -- /home/seap/.venvs/seap-g1-audit/bin/python /mnt/g/NCKH_SEAP/docs/handoffs/evidence/g1-4/astra-run05-review-20260915/launch.py
wsl -d Debian -u seap -- /home/seap/.venvs/seap-g1-audit/bin/python /mnt/g/NCKH_SEAP/docs/handoffs/evidence/g1-4/astra-run05-review-20260915/probes.py
```

Launcher có RUN_ID cố định; lần mới phải dùng ID/thư mục mới để bảo toàn evidence. Không chạy lại probe cũ vào thư mục Run 04 vì script ghi `probes.json` cạnh chính nó. Handoff Anti ghi đã chạy probe cũ tại đó, nên không dùng JSON ở thư mục Run 04 làm snapshot bất biến của lần review trước.

## Ranh giới duyệt

- Chỉ runtime native Linux và các hợp đồng G1.4 được kiểm tra. Không duyệt Docker/Compose, production deployment, full API/worker/audio E2E hay toàn bộ G1–G3.
- Migration 002 sửa trong gate chưa được duyệt trước đó; lần nghiệm thu này áp dụng schema mới/upgrade từ 001. Database đã ghi revision 002 cũ không tự nhận cột mới chỉ bằng `upgrade head`; phải có migration tiến tới tương ứng nếu sau này cần nâng cấp loại database đó. Không tự thao tác database nghiệp vụ.
- Toàn bộ DB test nằm trong `seap_test`, schema UUID của từng run, broker vhost `seap_test`. Schema của từng run đã được harness dọn; không xóa public hay dữ liệu nghiệp vụ.
- Reviewer chỉ thêm launcher/probes/evidence và review, không sửa implementation, migration hay test của Anti; không commit/push.

**G1.4 APPROVED trong phạm vi trên. G1.5 chưa được triển khai trong lượt này.**
