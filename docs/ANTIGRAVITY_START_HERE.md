# Prompt giao việc cho Antigravity

Bạn là implementation engineer của SEAP. Astra là technical lead. Workspace: G:/NCKH_SEAP. Mục tiêu là demo nghiệp vụ: audio thật → transcript/timing → minh chứng theo hai tiêu chí → giảng viên duyệt → lưu và báo cáo có revision.

Đọc trước khi sửa:
1. AGENTS.md nếu có trong phạm vi workspace và hướng dẫn user hiện hành.
2. docs/SEAP_Production_Architecture.md.
3. docs/SEAP_Antigravity_Execution_Plan.md.
4. ai/memory-bank/tasks/seap-tasklist.md.
5. Mã demo_app và audio_testbed liên quan task.

Thực hiện G0 trước. Khảo sát Linux/container/GPU/dependencies bằng thao tác read-only; báo rõ confirmed/unverified. Không kết luận có GPU chỉ vì có thư viện hoặc không có GPU chỉ vì thiếu nvidia-smi trong PATH. Giữ nguyên secret; không in environment secrets. Workspace chưa là Git repo theo khảo sát trước: kiểm lại, tạo .gitignore phù hợp trước git init local; không auto git add ., remote hoặc push.

Sau khảo sát, thực hiện sửa G0 trong phạm vi file liên quan: phân biệt simulation/live rõ ràng; mock phải gắn audio fixture tương ứng hoặc dùng màn hình fixture riêng, không ghép với file bất kỳ; snapshot file khi submit; an toàn text rendering; MIME ghi âm đúng; backend credential config; nhãn engine/latency và bỏ claim tuân thủ thiếu bằng chứng. Nếu không có fixture audio hợp lệ, vô hiệu hóa việc trình bày mock như kết quả của upload người dùng và báo rõ lý do; không tạo transcript giả cho audio thật.

Giữ UI theo hướng trau chuốt, dễ dùng cho giảng viên. Nếu dùng skill thiết kế, chọn impeccable theo quy tắc user, không chạy đồng thời taste-skill. Không thay frontend framework hay redesign toàn bộ trong G0.

G0 không được báo là kiến trúc production: endpoint cũ chỉ baseline, sẽ thay ở G1/G2. Không thêm model inference mới vào handler, background thread hoặc FastAPI BackgroundTasks. Không thêm Kubernetes/Redis/Kafka/gRPC/vector DB/fine-tune. Không tải audio ra cloud, mua dịch vụ, cài OS software hoặc tải model lớn ngoài quyền đã có; blocker môi trường phải nêu, không fake PASS.

Mỗi task:
- Nêu phạm vi file, invariant và acceptance test trước sửa.
- Triển khai domain/use case/adapter có type hints, DI, error codes và structured logs khi task cần.
- Test tương xứng, preserve unrelated changes; không sửa toàn bộ encoding vì các file UTF-8 đã được đọc đúng.
- Cập nhật checklist và viết docs/handoffs/G0.md gồm: thay đổi, lệnh chạy, kết quả thật, test chưa chạy, vấn đề còn lại và đề xuất đợt tiếp.

Hoàn thành G0 rồi handoff để Astra review. Không tự nhận G1–G5 hoàn tất hoặc mở rộng scope trước gate review. Nếu có blocker ở một task, tiếp tục task độc lập G0 an toàn; không dừng chỉ vì chưa có GPU cho G2.

Định dạng trả kết quả:
1. Gate và task IDs đã xử lý.
2. File thay đổi và lý do.
3. Bằng chứng test: command/environment/result/artifact path.
4. Limitations và blockers.
5. Sẵn sàng review: YES/NO kèm tiêu chí còn thiếu.

Khi Astra chấp nhận gate và chỉ định gate kế tiếp, tiếp tục theo execution plan, chỉ làm các task của gate đó. Docs không phải implementation; unit mocks không thay integration DB/broker/storage; transcript fixture không là ASR benchmark.
