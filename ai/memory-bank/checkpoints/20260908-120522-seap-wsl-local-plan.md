# SEAP — Khôi phục phiên: kế hoạch WSL2 local

Lưu theo yêu cầu trực tiếp của user ngày 2026-09-08 12:05, Asia/Saigon.

## Trạng thái cần nhớ

- Mục tiêu user: demo bảo vệ đề tài có nghiệp vụ thật, tạo niềm tin để nhà trường/doanh nghiệp đầu tư. Chưa triển khai production toàn trường.
- Ưu tiên tận dụng laptop Windows hiện có (~7.9 GiB RAM đã đo), không mặc định cần VPS. Chưa thuê VPS, chưa chọn nhà cung cấp. Không kết luận máy không đủ sức khi chưa đo full stack.
- Astra là leader/reviewer, Antigravity là implementer; user chuyển prompt giữa hai bên. Giao tiếp tiếng Việt.
- Demo cũ đã chạy Windows và gọi Groq live thành công trong phiên trước. Không lặp lại yêu cầu nhập key chỉ vì process tool không có env. Không lưu/in key.
- G1.2 APPROVED mức domain pure Python. G1.1/G1.3 còn PENDING RUNTIME VERIFICATION; chưa hoàn thành G1/G2/G3.
- Lần chạy gần nhất trước checkpoint này: 62/62 unit G1 PASS trên Windows. Không chạy lại test ở lượt chỉ lưu này. Trước đó localhost:5432/5672 unavailable; chưa có nghiệm thu Linux/PostgreSQL/RabbitMQ thật.
- Finding cuối: verify_conn đóng sau GRANT USAGE mà chưa commit. Anti đã thêm verify_conn.autocommit=True; Astra đã đọc và xác nhận sửa ở mức code. Chưa coi là runtime PASS.
- Harness hiện tạo schema seap_test_run_<uuid>, dọn schema của lượt chạy; dùng Alembic, escape % cho ConfigParser, search_path qua connect_args; verify revision bằng connection mới. Không drop public, không grant ALL TO public.

## Kế hoạch Anti vừa đề xuất và ý kiến Astra

User đưa kế hoạch: tạo .wslconfig giới hạn 2GB RAM/2 processors/2GB swap → bật Microsoft-Windows-Subsystem-Linux và VirtualMachinePlatform bằng Administrator → user reboot → cài Debian 12, Python 3.11, PostgreSQL, RabbitMQ trực tiếp → chạy G1 tests và đo RAM/CPU.

Astra đồng ý kế hoạch để kiểm chứng ban đầu với các bổ sung sau:

0. Inventory read-only trước: Windows build, virtualization, WSL version/distro, dung lượng trống và file C:/Users/WINDOWS/.wslconfig hiện có. Nếu file tồn tại, sao lưu rồi merge đúng các mục, không ghi đè toàn bộ.
1. Cấu hình giả thuyết:

```ini
[wsl2]
memory=2GB
processors=2
swap=2GB
```

.wslconfig áp dụng toàn bộ distro WSL2 trên máy. Swap là ổ đĩa, không tương đương RAM vật lý; 2GB chỉ là giới hạn thử nghiệm, không phải cấu hình đã được benchmark/duyệt. Theo dõi cả độ phản hồi Windows.
2. Chỉ bật Windows features còn thiếu, kiểm tra virtualization; nêu rõ phần cần Administrator/reboot. User tự reboot sau khi lưu công việc.
3. Xác nhận distro chạy WSL2. Không mặc định lệnh cài distro tên Debian cho ra Debian 12; xác minh /etc/os-release, chọn nguồn chính thức nếu cần đúng release.
4. Kế hoạch hiện tại là Linux host trực tiếp trong WSL, CHƯA dùng Docker. Python dùng virtualenv; ghi rõ PostgreSQL/RabbitMQ version và cách quản lý/start services. Đối chiếu baseline repo, không coi gói apt mặc định là đúng phiên bản thiết kế.
5. Nghiệm thu: clean dependency install/pip check; Alembic + constraints + audit app permissions trên schema test riêng; broker thật; số liệu RAM/swap/CPU idle và khi chạy test, OOM/restart nếu có. Kết quả này chỉ chứng minh Linux host đã thử, không chứng minh Dockerfile/Compose.
6. Kết luận 2GB đủ cho hạ tầng G1 hay chưa. Chưa kết luận đủ cho full demo audio vì API/worker còn phải hoàn thiện. Khi đến end-to-end dùng một worker/concurrency 1, xử lý một bài mỗi lần, ASR qua Groq; cần Internet, không cần GPU cho phương án cloud này.

## Việc đầu tiên ở phiên sau

Đọc checkpoint này và hỏi/kiểm tra trạng thái tiến hành của Anti trên disk/máy để tránh cài trùng. Trong hội thoại chưa có bằng chứng đã ghi .wslconfig, bật Windows features, reboot hay cài Debian; đừng trình bày chúng là đã hoàn thành. User vừa yêu cầu lưu phiên, không phải chạy cài đặt trong lượt lưu.

Nếu chưa thực hiện: bắt đầu inventory read-only. Khi triển khai cài đặt, dựa vào yêu cầu user và trạng thái thực tế; không tự reboot. Sau khi có Linux, ưu tiên chạy integration thật để thoát vòng test source-only. Cập nhật handoff phân biệt Linux host với container verification; chưa bật adapters/app profile chưa tồn tại.

## Nguồn và giới hạn

- docs/SEAP_Antigravity_Execution_Plan.md, ai/memory-bank/tasks/seap-tasklist.md, docs/handoffs/G1.md và code hiện tại là căn cứ triển khai/review.
- Checkpoint 20260908-114909-seap-local-demo-direction.md chứa roadmap demo end-to-end và thảo luận chi phí. Giá là tham khảo ngày tra, chưa chốt ngân sách/mua dịch vụ.
- Checkpoint 20260908-065634-seap-g1-review.md chứa lịch sử G0/Groq, không áp findings cũ cho code đã sửa.
- Đã tham khảo Microsoft: https://learn.microsoft.com/en-us/windows/wsl/wsl-config ; https://learn.microsoft.com/en-us/windows/wsl/install-manual . Kiểm tra tài liệu phù hợp Windows/WSL hiện tại trước thay đổi hệ thống.
- Read tests before run; không ghi/xóa .env, không xóa volume/public schema, không migration trên DB nghiệp vụ, không gọi cloud tùy tiện.
- Git status tại lúc lưu vẫn toàn bộ project untracked; không stage/commit/push. Lượt này chỉ cập nhật checkpoint, AGENTS pointer và ghi chú bộ nhớ; không sửa application logic hay cấu hình OS.
