# Astra — Review closure G1, vòng 2

Ngày: 2026-09-08. Căn cứ: handoff G1 cập nhật 16:37, evidence/g1-linux, runbook v2 và mã nguồn hiện tại.

## Quyết định reviewer

- G1.1: APPROVED trong phạm vi native Linux host đã thử, dựa trên hồ sơ implementer đã đối chiếu. Dockerfile/Compose chưa nghiệm thu. Không yêu cầu cài lại môi trường hoặc lặp clean install cho vòng sửa harness tiếp theo.
- G1.2: giữ APPROVED domain.
- G1.3: REQUEST CHANGES, còn lỗi lộ credential qua traceback và thiếu test hành vi setup failure. Các log runtime 9 PASS được ghi nhận, không phủ nhận kết quả đó.

Astra đối chiếu cả 8 hash trong file_hashes.json: đều khớp file hiện tại. So sánh pip_list.json với requirements.lock: 48/48 phiên bản khớp. Log cài editable project thành công, pip check không broken requirements; log unit 65 PASS và integration 9 PASS. Đây là log implementer, không phải lần chạy runtime độc lập của Astra.

Probe mới từ cwd C:/Users/WINDOWS bằng wsl -d Debian -u seap vẫn chưa trả output trong thời gian review. Không suy WSL hỏng và không kill LxssManager/svchost, restart service hay shutdown WSL. Các khẳng định root cause về spin-up HDD, ALPC và việc timeout gây STOP_PENDING trong handoff chưa có trace/timeline tương ứng; cần ghi là giả thuyết, tách khỏi các thao tác khôi phục Anti báo đã thực hiện.

## Finding còn phải sửa

**P1 — Credential vẫn xuất hiện trong traceback failure path.**

- `tests/integration/test_g1_pg_broker_integration.py:273`: `raise RuntimeError(...) from e` giữ exception nguyên bản. Che mật khẩu trong outer message không che exception cause mà unittest in ra.
- `:238-239`: nhánh setup + cleanup cùng lỗi nội suy trực tiếp setup_exc và chain lại setup_exc chưa được khử secret.
- `tests/unit/test_g1_migration_schema.py:389`: chỉ kiểm str(exception), không kiểm toàn bộ traceback.

Astra đã tái hiện bằng chính method `_cleanup_test_schema` trích qua AST và connection giả ném lỗi chứa DSN với secret tổng hợp; không dùng credential thật, không kết nối DB:

```text
OUTER_MESSAGE_REDACTED= True
FULL_TRACEBACK_LEAKS_SYNTHETIC_SECRET= True
```

**P2 — Test setup failure vẫn là kiểm tra chuỗi source.**

`test_harness_setup_failure_recovery_and_error_chaining` chỉ assertIn, chưa thực thi setup thất bại và xác nhận cleanup. Không bảo đảm lifecycle như tên và handoff mô tả.

## Prompt giao Antigravity — vòng sửa nhỏ cuối

1. Chỉ sửa failure reporting của harness và các test liên quan. Không nội suy exception thô hoặc giữ cause/context thô trong traceback hiển thị. Có thể dùng thông tin an toàn dạng tên giai đoạn, loại lỗi, SQLSTATE đã kiểm tra, schema UUID; bảo toàn nhận biết setup lỗi và cleanup lỗi bằng dữ liệu đã khử secret. Ưu tiên thông báo allowlist thay vì cố regex mọi định dạng mật khẩu. Xem cả setup-only failure, cleanup-only failure và double failure. Không in env/DSN.
2. Viết test hành vi với mock có phạm vi rõ ràng, không DNS/network thật: gây lỗi sau CREATE SCHEMA rồi assert cleanup được gọi đúng schema; setup và cleanup cùng lỗi phải báo được cả hai giai đoạn; teardown cleanup lỗi phải làm test runner báo ERROR. Kiểm cả traceback.format_exception và output TextTestRunner không chứa secret tổng hợp (URI và dạng password=...). Không yêu cầu mô phỏng này thay bằng chứng PG thật.
3. Chạy các unit G1 liên quan, sau đó integration thật trên venv đã nghiệm thu, DB/vhost test riêng. Cập nhật log và hash các file thay đổi; thêm hash migrations/env.py và pyproject.toml để hồ sơ sau bao phủ migration runtime và packaging. Không cần clean install lại nếu dependency không đổi.
4. Lưu bản script `/home/seap/run_g1_audit.sh` đã khử secret vào thư mục evidence để tái lập; nếu script chứa credential thì thay bằng biến môi trường, không sao chép credential. Ghi exit code theo từng bước. Không chạy lại toàn bộ audit chỉ vì sao chép script.
5. Sửa phần giới hạn tài liệu: telemetry_mid chỉ có memory snapshot, chưa có CPU trong lúc test; snapshot trước/sau không chứng minh không memory leak hoặc tuyệt đối không crash. Ghi đúng PID quan sát không đổi và không phát hiện OOM trong log đã xem. Chuyển root-cause WSL chưa có trace thành giả thuyết; không lặp thao tác terminate svchost để thử nghiệm. Không cần mở thêm vòng benchmark để đóng G1.3.
6. Đồng bộ trạng thái handoff/backlog: G1.1 approved native theo review này; G1.3 chờ fix trên. Không tự mở G1.4 trong lượt sửa này. Sau khi diff và test đạt, Astra sẽ giao JWT/resource authorization G1.4.

Giữ nguyên phạm vi native WSL, Groq cloud ASR và tài nguyên thử nghiệm. Không mở rộng công nghệ, không cài lại dịch vụ. Không commit/push trong vòng này.
