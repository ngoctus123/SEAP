# SEAP — Checkpoint: demo bảo vệ đề tài, ưu tiên laptop hiện có

Ngày lưu: 2026-09-08, Asia/Saigon. User yêu cầu lưu thảo luận và xây dựng hướng đi tiếp theo.

## Quyết định của user

- SEAP chủ yếu phục vụ demo bảo vệ đề tài có nghiệp vụ thật, tạo niềm tin để nhà trường và doanh nghiệp cân nhắc đầu tư. Chưa phải triển khai production toàn trường.
- Ưu tiên tận dụng laptop Windows hiện có để chạy backend local. Không mặc định máy không chạy được, không mặc định phải thuê VPS.
- Máy đã kiểm tra có khoảng 7.9 GiB RAM. Chưa benchmark full stack; không kết luận máy đủ hoặc thiếu tài nguyên chỉ từ cấu hình.
- Demo backend cũ đã chạy trực tiếp trên Windows và Groq live đã thành công. Backend mới hướng tới Linux container; có thể chạy qua WSL2 trên Windows, không cần thay hệ điều hành chính.
- Khởi đầu một worker, một bài xử lý tại một thời điểm, ASR qua Groq. Không cần GPU local/VPS GPU cho phương án này. Cần Internet khi gọi Groq.
- VPS là phương án tùy chọn khi cần link truy cập từ xa hoặc thử nghiệm local không đạt; chưa được yêu cầu mua/thuê. Chưa chốt nhà cung cấp, ngân sách hay thời gian thuê.
- Giữ độ tin cậy cốt lõi: lưu/reload, ownership/tenant authorization, chống xử lý trùng, lỗi có thể phục hồi, provenance và revision. HA/mở rộng nhiều máy/legal hold đầy đủ để lộ trình sau demo.

## Review bản sửa Anti tại lần lưu này

- Astra là reviewer/leader, Antigravity implementer; user chuyển prompt giữa hai bên.
- Đã đọc bản sửa: verify_conn.autocommit = True trước SELECT/GRANT USAGE. Finding GRANT bị rollback khi đóng connection được giải quyết ở mức code.
- Chạy lại 62/62 unit G1 PASS trên host. Các test schema chủ yếu kiểm tra source; không thay thế PostgreSQL thật.
- Probe localhost:5432 và :5672 đều unavailable. Không chạy integration/migration thật trong lần này.
- G1.2 APPROVED mức domain pure Python. Atomic fencing DB vẫn thuộc G1.7.
- G1.1/G1.3: các finding đã giao gần nhất được sửa ở mức code; còn PENDING RUNTIME VERIFICATION, không coi là gate đã pass. Cần Linux clean install/pip check và Alembic/constraints/permissions thật.
- Harness hiện tạo schema seap_test_run_<uuid>, chỉ dọn schema lượt chạy; không drop public, không grant ALL TO public. Alembic URL escape %, search_path qua connect_args, verify bằng connection mới.
- Report pip gốc và phần bổ sung Linux tách riêng; chưa có bằng chứng clean Linux install.

## Hướng đi tiếp theo

1. Inventory local read-only: Windows build, hỗ trợ virtualization, WSL status/distro, Docker availability, RAM/disk trống. Hiện Docker chưa thấy trong PATH ở lượt trước, không đồng nghĩa đã kiểm tra toàn bộ cài đặt hệ thống.
2. Chốt cách chạy Linux local theo inventory. Nêu rõ các bước cần quyền admin/restart/cài phần mềm trước khi thực hiện; user mới đồng ý ưu tiên local, chưa yêu cầu thực hiện cài WSL/Docker trong lần lưu này.
3. Chuẩn bị profile demo local gọn: PostgreSQL, RabbitMQ, sau đó API/worker khi adapters tồn tại; một worker và concurrency 1, giới hạn tài nguyên dựa trên đo thực tế. Không bật app entrypoint chưa tồn tại.
4. Nghiệm thu G1.1/G1.3 trên Linux thực: clean install Python target, pip check, Alembic trên schema test riêng, fresh connection xác nhận commit, FK/unique/audit quyền app, broker test đúng phạm vi. Ghi peak RAM, CPU, disk và lỗi startup.
5. Hoàn thành G1.4–G1.8 theo kế hoạch trước luồng G2/G3: auth, idempotency, outbox, dedup/fencing, retry hữu hạn. Giao từng phần cho Anti và review bằng runtime evidence.
6. Dựng demo end-to-end: upload audio thật → transcript/timing → minh chứng hai tiêu chí → giảng viên duyệt/sửa → lưu/reload → báo cáo revision có provenance. Teacher quyết định cuối; descriptor rubric cần xác nhận, không tuyên bố chuẩn hóa.
7. Diễn tập trên chính laptop: một bài mỗi lần, đo latency end-to-end và tài nguyên, thử trùng upload/job lỗi/mạng gián đoạn. Có bài đã xử lý và video dự phòng với nhãn rõ; không giả live khi mất mạng.
8. Chuẩn bị bằng chứng đầu tư: bộ audio thử có ground truth phù hợp, kết quả chất lượng và giới hạn, chi phí mỗi bài, quan sát người dùng, roadmap pilot. Chỉ bàn VPS nếu cần remote hoặc local thực nghiệm không đạt.

## Chi phí đã thảo luận (tham khảo, phải kiểm tra lại khi mua)

- Chạy máy sẵn có: không tiền thuê VPS, vẫn có điện/mạng/API/lưu trữ nếu dùng dịch vụ.
- Giá tra ngày 2026-09-08: DigitalOcean Basic 2 vCPU/4 GiB 24 USD/tháng; 4 vCPU/8 GiB 48 USD/tháng. Chưa chốt mua.
- Groq Whisper Large V3 Turbo 0.04 USD/giờ audio; ví dụ 1000 bài x 5 phút x một lượt ASR ≈ 3.33 USD. Chưa gồm retry, LLM rubric, storage, backup, domain, thuế.
- Nguồn: https://www.digitalocean.com/pricing/droplets ; https://console.groq.com/docs/speech-to-text . Không dùng con số cũ như báo giá hiện hành.

## Cách tiếp tục

Đọc checkpoint này trước, sau đó handoff/code trên disk. Kế hoạch gốc: docs/SEAP_Antigravity_Execution_Plan.md; backlog: ai/memory-bank/tasks/seap-tasklist.md. Checkpoint cũ 20260908-065634-seap-g1-review.md giữ lịch sử G0/Groq và findings cũ, không dùng trạng thái review cũ để phủ nhận bản sửa mới.

Không lưu/in secrets; không chạy test chưa đọc; không chạy migration trên DB nghiệp vụ; không xóa volume. Không tự nhận đã deploy, có VPS hoặc đã đo full stack.
