# Astra — Nghiệm thu G1.3 và giao G1.4

Ngày 2026-09-08. Review bản closure mới nhất trên disk.

## Quyết định

- G1.1 APPROVED native Linux host; Dockerfile/Compose chưa được nghiệm thu.
- G1.2 APPROVED pure Python domain; atomic DB fencing thuộc G1.7.
- G1.3 APPROVED cho migration/schema constraints, audit app permissions và harness lifecycle đã thử. Chưa phải duyệt toàn Gate 1; chưa chứng minh RLS/resource authorization, dispatcher, consumer fencing hay pipeline audio.

### Bằng chứng reviewer

- Đã đọc phần sửa harness và toàn bộ test migration/schema liên quan trước khi chạy.
- Astra chạy `python -m unittest discover -s tests/unit -p test_g1_migration_schema.py -q` trên Windows: 23 tests PASS, 4.175s.
- Probe độc lập: dùng method cleanup thực và tearDownClass thực trong TextTestRunner, mock driver ném exception có password tổng hợp. Kết quả: runner có đúng một ERROR, toàn bộ output không chứa secret tổng hợp. Không kết nối DB hoặc dùng secret thật.
- So sánh 10/10 SHA-256 trong evidence/g1-linux/file_hashes.json với disk: tất cả khớp, gồm migrations/env.py và pyproject.toml.
- Log Linux của Antigravity: 67 unit PASS (5.253s), 9 integration PASS (3.093s), không skip. Đây là bằng chứng implementer đã đối chiếu, không phải lần chạy Linux độc lập của Astra.
- Finding traceback cause/context và finding setup failure kiểm tra chuỗi source được đóng cho các nhánh đã review. Không suy mọi failure path trong project đều đã được bảo vệ.

## Việc phụ cần sửa trước lần dùng audit tiếp theo

Script evidence/g1-linux/run_g1_audit.sh là blueprint mới, không coi exit code của nó là bằng chứng đủ cho mọi bước:

1. Bỏ `psql ... || true` ở schema verification: query lỗi hiện trả chuỗi rỗng và bị ghi SUCCESS. Chỉ báo 0 schema khi query thành công; lấy đúng database/host đã chạy test, không mặc định local DB nếu DSN được cấu hình khác.
2. Ghi và kiểm exit code riêng của venv creation, pip install lock, pip install project; pip check thành công không thay thế các bước đó. Chặn all-skipped integration khi dùng làm nghiệm thu.
3. Không dùng `rm -rf "$VENV_DIR"` từ biến môi trường. Tạo đường dẫn venv mới, từ chối ghi đè khi đã tồn tại; không xóa egg-info như một bước audit mặc định.
4. Phân biệt lỗi đọc dmesg với không có OOM; snapshot mid hiện nằm giữa unit và integration, không gọi đó là CPU/RAM đo trong lúc integration chạy.

Đây là sửa công cụ hỗ trợ, không yêu cầu lặp clean install/benchmark đã duyệt hoặc mở lại migration gate. Không chạy script trước khi sửa các nhánh trên.

## Prompt giao Antigravity — G1.4

Bạn là implementer; Astra là leader/reviewer. G1.1 native, G1.2 domain, G1.3 được duyệt theo tài liệu này. Đọc execution plan, domain entities/enums và migration hiện tại, giữ phạm vi G1.4: JWT verifier và resource authorization với cross-tenant/ownership tests. Không triển khai G1.5–G1.8/G2/G3.

### Macro — Phạm vi

Xây lớp xác thực và phân quyền dùng được cho API sau này; chưa xây IAM đầy đủ, giao diện đăng nhập hay tích hợp SSO tổ chức thật. Local fixture issuer chỉ development/test, không bypass authorization. Dùng dependencies đã khóa; không thêm framework/identity provider mới nếu chưa có nhu cầu trong kế hoạch.

### Meso — Hợp đồng cần chốt trong handoff

- Principal đã xác minh: subject, issuer, tenant, role và mapping sang user nội bộ. Identity theo (issuer, subject), không suy student_id/submissions.student_id là users.id. Nếu schema thiếu mapping cần thiết, bổ sung migration mới có lý do, không sửa lịch sử migration đã duyệt.
- Ma trận quyền tối thiểu cho student/owner, instructor/reviewer và tenant admin dựa trên vai trò đã có trong repo. Reviewer phải có phạm vi được cấp rõ; role instructor không mặc nhiên được truy cập mọi tenant. Không thêm global admin bypass.
- Quyền truy cập theo resource ID phải kiểm tra tenant và ownership/reviewer scope từ dữ liệu tin cậy; không tin tenant/role/owner trong request body hoặc header tự khai.
- Tách authentication failure và permission denial, quy định 401/403/404 nhất quán để tránh lộ sự tồn tại tài nguyên tenant khác. Contract và tests đi cùng implementation.

### Micro — JWT và DB enforcement

- Dùng PyJWT đã khóa; cấu hình thuật toán allowlist cố định, không lấy thuật toán chấp nhận từ token. Kiểm chữ ký, issuer, audience, expiry; yêu cầu claims cần thiết, validate kiểu/dữ liệu và nbf khi có. Từ chối unsigned token, key/algorithm mismatch, token thiếu claim hoặc sai scope. Clock/leeway phải cấu hình rõ và test được.
- Public key/issuer config tin cậy từ server; không fetch URL tùy ý từ jku/x5u trong token. Fixture signing key chỉ dùng test/development, không lưu token/key thật trong log. Không xây remote JWKS cache/rotation ngoài nhu cầu của phạm vi hiện tại.
- Thực hiện tenant enforcement phù hợp yêu cầu execution plan: app role không superuser/BYPASSRLS và không dùng owner role để né policy. Nếu dùng tenant context trong connection pool, scope theo transaction, fail closed khi thiếu context; test tái sử dụng connection không mang tenant trước sang request sau.
- Tách repository/query có tenant scope và policy ownership. FK composite là integrity, không thay RLS hay resource authorization. Migration mới chỉ áp dụng trên DB test riêng qua harness; ghi rõ bảng nào được bảo vệ và cách API/worker thiết lập context sau này.

### Nano — Acceptance và evidence

1. JWT tests: token hợp lệ; chữ ký/issuer/audience sai; hết hạn; nbf tương lai; thiếu claims; alg none/algorithm mismatch; role/tenant không hợp lệ. Fixture và clock deterministic.
2. Authorization tests: owner đúng được phép, người khác cùng tenant bị chặn, tenant khác bị chặn cho đọc/ghi; reviewer đúng scope được phép, ngoài scope bị chặn; tenant admin không vượt tenant. Kiểm request cố đổi owner/tenant không nâng quyền.
3. Integration PostgreSQL thật bằng app role: cross-tenant SELECT/INSERT/UPDATE/DELETE bị chặn theo contract; thiếu context fail closed; reuse connection/transaction không rò tenant; audit permissions cũ giữ đúng. Không đánh dấu acceptance bằng SQLite hoặc mock.
4. Chạy regression G1 phù hợp sau khi đọc tests, giữ evidence riêng `docs/handoffs/evidence/g1-4/` với commands, versions, exit codes, PASS/FAIL/SKIP, hashes và các giới hạn. Không ghi đè evidence G1.3 đã duyệt.
5. Bàn giao `docs/handoffs/G1.4.md`: ma trận quyền, identity mapping, file/migration thay đổi, threat cases đã thử, kết quả và phần chưa chạy. Backlog G1.4 giữ chờ Astra cho tới khi review, không tự mở gate sau.

Sửa các điểm audit hỗ trợ ở trên trong phạm vi file công cụ; không sửa lại application/domain đã duyệt nếu không có dependency trực tiếp với G1.4. Giữ native WSL/Groq demo direction, không tự reboot/kill Windows service, không stage/commit/push.
