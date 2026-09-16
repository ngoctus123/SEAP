# Astra review — G1 runtime và giao việc Antigravity

Ngày: 2026-09-08. Phạm vi: G1.1/G1.3 trên Linux host WSL2.

## Kết luận

Đã đọc handoff G1 cập nhật lúc 15:05, backlog, runbook, integration harness, Alembic env và phần phân quyền migration. Antigravity báo cáo Debian 12 / Python 3.11.2 / PostgreSQL 16.15 / RabbitMQ 3.10.8, 62 unit PASS, 9 integration PASS và pip check thành công. Đây là tiến triển so với checkpoint trước; không tiếp tục coi môi trường là chưa cài.

Astra xác nhận file C:/Users/WINDOWS/.wslconfig có memory=2GB, processors=2, swap=2GB. Tuy nhiên wsl --list --verbose không trả kết quả trong phiên review; lần thử giới hạn 15 giây cũng timeout. Chỉ dừng tiến trình probe do Astra tạo, không shutdown WSL hay dịch vụ. Chưa xác minh lại distro, dịch vụ hoặc chạy lại tests. Timeout này không đủ để kết luận WSL hỏng.

G1.2 giữ APPROVED domain. G1.1/G1.3: REQUEST CHANGES cho hồ sơ tái lập và harness dưới đây; kết quả PASS trong handoff là kết quả implementer báo cáo, chưa phải lượt chạy độc lập của reviewer. Docker/Compose vẫn chưa được kiểm chứng. Không yêu cầu cài lại hoặc nâng phiên bản chỉ để giống Docker baseline.

## Findings

1. **P2 — Runbook không tái lập được môi trường vừa báo cáo.** `deploy/RUNBOOK_LINUX.md:37` còn ghi chưa có distro; quy trình start dịch vụ vẫn dùng Docker, thiếu đường dẫn venv Linux thực tế, start/stop/status native và bootstrap test DB/vhost đã dùng. Baseline Python 3.11.9 / PG 16.4 / RabbitMQ 3.13.7 khác runtime báo cáo. Cần bảng phiên bản planned/observed và giới hạn công nhận từng môi trường. Python 3.11.2 nằm trong requires-python của pyproject; không tự coi chênh patch là lỗi.

2. **P2 — Một số claim thiếu bằng chứng tương ứng.** `docs/handoffs/G1.md:155-156` nói đã thử business UPDATE, CREATE TABLE bị từ chối và AMQP gửi/nhận message. Test permission hiện chỉ thử business INSERT/SELECT và audit INSERT/SELECT cùng UPDATE/DELETE/TRUNCATE bị từ chối; test broker tại `tests/integration/test_g1_pg_broker_integration.py:702` chỉ khai báo queue rồi đóng kết nối. Nếu có probe riêng, lưu script và output; nếu không, sửa claim đúng phạm vi đã thử. Không bắt buộc làm thêm message flow của G1.6 chỉ để giữ câu mô tả. FK cross-tenant không chứng minh đầy đủ tenant authorization/RLS. Bỏ câu khẳng định tính đúng đắn 100% và trạng thái “đã nghiệm thu” trước khi reviewer duyệt.

3. **P2 — Telemetry và clean install chưa đủ để tái lập kết luận.** Handoff có output trích dẫn nhưng thiếu đường dẫn interpreter/venv, thao tác tạo venv sạch, package install của chính project và log gắn thời điểm/exit code. 3.44 giây là thời lượng test, không phải CPU utilization. Cần mẫu đo có timestamp trong lúc test; không suy “Windows mượt” chỉ từ RAM trống, không suy không restart chỉ từ trạng thái UP. Chỉ kết luận smoke workload G1 đã đo; giữ kế hoạch demo ASR qua Groq, không tự thêm local Whisper/WavLM/quantization từ đoạn dự báo RAM.

4. **P2 — Cleanup có thể thất bại mà suite vẫn xanh.** `tests/integration/test_g1_pg_broker_integration.py:246-259` nuốt mọi exception cleanup. Setup có một nhánh tạo schema trước khối cleanup chính; lỗi sau CREATE SCHEMA trong nhánh này có thể để lại schema. Sửa đăng ký cleanup ngay sau tạo schema thành công, bao phủ setup failure, và hiển thị cleanup failure đã khử secret. Không để lỗi cleanup che lỗi setup gốc; không xóa schema cũ hoặc public. Đây là lỗi lifecycle của harness, không phải finding transaction cũ đã sửa.

## Prompt giao Antigravity

Bạn là implementer, Astra là reviewer. Đọc file review này cùng execution plan và handoff G1. Hoàn tất một vòng closure G1.1/G1.3 theo thứ tự dưới đây; chưa triển khai G1.4–G1.8/G2/G3 trong vòng này.

1. Kiểm tra read-only môi trường đã cài. Ghi tên distro/WSL version, os-release, đường dẫn Python/venv, Python/PG/RabbitMQ/Erlang versions, cách quản lý service. Điều tra vì sao probe WSL từ phiên Astra timeout nếu tái hiện; không tự reboot, shutdown WSL hoặc cài lại. Ghi rõ terminal/context lệnh nào chạy được.
2. Sửa harness cleanup theo finding 4, chỉ sở hữu schema UUID của lượt chạy. Thêm kiểm thử failure path có ý nghĩa: setup lỗi sau tạo schema vẫn cleanup; cleanup lỗi phải hiện trong kết quả, không bị nuốt. Đọc tất cả test liên quan trước khi chạy.
3. Hoàn thiện runbook native WSL có lệnh tái lập venv và dịch vụ, test DB/vhost, role và cách chạy test. Lưu cấu hình kết nối theo cách không đưa secret vào tài liệu/log. Không chạy migration mặc định trên DB seap. Ghi rõ migration hiện có thao tác role cấp cluster; test database riêng không đồng nghĩa role cũng cô lập.
4. Trong venv nghiệm thu mới, cài lock, cài project với --no-deps -e ., chạy pip check. Lưu commands, thời điểm, executable/version, exit codes, danh sách package hoặc pip report và hash các file lock/test/migration được chạy. Không ghi đè môi trường đang hoạt động, không sửa resolver report gốc để làm bằng chứng mới. So sánh package thực tế với lock, giải thích dependency thêm nếu có.
5. Chạy unit G1 và integration thật trên seap_test + vhost test riêng; lưu log không secret, tổng PASS/FAIL/SKIP và xác nhận schema của lượt chạy đã dọn. Nếu chỉ còn 9 integration tests thì kỳ vọng 9 PASS, 0 SKIP; nếu bổ sung test phải cập nhật số lượng thật. Gắn script/output riêng cho các claim ngoài suite hoặc bỏ claim.
6. Thu telemetry ngắn trong chính lượt nghiệm thu: RAM available/used, swap, CPU samples có timestamp trước/trong/sau test; kiểm tra OOM và service restart theo khoảng đo. Ghi phương pháp và giới hạn lấy mẫu; không gọi suite vài giây là benchmark full stack hoặc test tải nặng.
7. Lưu evidence đã khử secret trong docs/handoffs/evidence/g1-linux/ và sửa docs/handoffs/G1.md, deploy/RUNBOOK_LINUX.md. Backlog giữ G1.1/G1.3 chờ Astra, không tự đánh dấu reviewer approved. Trả bảng finding -> file thay đổi -> lệnh/exit code -> log. Không sửa application logic ngoài phạm vi closure.

Tiêu chí bàn giao: tái lập native host được, dependencies/project install kiểm chứng, integration không skip, cleanup có lỗi thì báo lỗi, claim khớp script/log và giới hạn telemetry minh bạch. Sau vòng này Astra quyết định duyệt G1.1/G1.3 và giao G1.4 (JWT + resource authorization); không yêu cầu Docker như điều kiện để tiếp tục hướng demo native đã chọn.
