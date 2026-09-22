# Astra — kiểm định độc lập dự án SEAP, 21/09/2026

Kết luận: REQUEST CHANGES đối với các vấn đề dưới đây. Đây là review source và probe chọn lọc, không phải chứng nhận toàn bộ hệ thống hay thu hồi quyết định G1.4 trong phạm vi Linux trước đây.

HEAD được kiểm tra: `fe30433d4a27c88e1dca529c1a8e6e01614471e2`.
`git diff --name-only b0631ada51c866ba7da602495dfac9306b686e74 HEAD -- src demo_app tests/unit` không trả file: các phần này không đổi so với source commit được handoff RUN-003B nêu.

Đã đọc checkpoint, review CVD lịch sử, handoff hiện tại, đường HTTP demo, student corrector, pronunciation service/scorer/contracts, evidence RUN-003B và Docker entrypoints. Không chạy toàn bộ suite; không gọi provider, không chạy migrations, không benchmark acoustic model mới, không kiểm UI bằng trình duyệt. Các con số suite/benchmark dưới đây là artifact có sẵn, không phải kết quả reviewer chạy lại.

Hai skill agency-code-reviewer và agency-reality-checker được dùng để ưu tiên correctness và đối chiếu tuyên bố với bằng chứng. Không dùng checklist screenshot để suy diễn lỗi UI chưa quan sát.

## Findings

### F01 — P1: Static route đọc file ngoài static

`demo_app/app.py:568–572,1275–1287` nối path do request cung cấp vào STATIC_DIR rồi mở file, không resolve và kiểm containment. Probe gọi trực tiếp SEAPHandler.do_GET với `/static/../../README.md`, không Origin, nhận status 200 và bytes trùng README ở root repo.

Đây là lỗi traversal đã tái hiện tại handler. Listener mặc định loopback làm giảm phạm vi tiếp cận; chưa chứng minh khai thác từ Internet hay trình duyệt website khác. Không đọc file bí mật trong probe.

Giao Anti: resolve/canonicalize path; bắt buộc nằm dưới static root, xử lý absolute path, separator Windows và symlink; bổ sung test HTTP request thô với file sentinel vô hại.

### F02 — P1: Append-only pronunciation evidence có thể ghi đè

`src/seap/pronunciation/service.py:483–497`: revision dùng timestamp nguyên giây và mở mode `w`. Probe lưu ba lần cùng analysis ID, cố định đồng hồ cho lần 2/3: hai revision cùng path, nội dung revision 2 bị thay bởi revision 3, chỉ còn hai file.

Lỗi xảy ra khi tái sử dụng analysis ID trong cùng giây; không khẳng định mọi request UI mặc định đều va chạm UUID. Đây vẫn là vi phạm contract append-only của API persistence.

Giao Anti: cấp revision độc nhất và exclusive create; không dựa vào exists-then-write để bảo vệ concurrency. Test nhiều writer/cùng timestamp/cùng ID.

### F03 — P1: VERIFIED chưa chứng minh run record được ràng buộc đầy đủ

`src/seap/pronunciation/service.py:315–342`: identity branch chỉ kiểm hash nếu field hiện diện. Probe dùng fixture thật, hash đúng, source/canonical ref đúng, nhưng canonicalization_run_id trỏ tới JSON tạm `{}`: service vẫn trả provenance_status=VERIFIED.

`service.py:295–305` cũng bỏ qua source/canonical refs hoặc conversion flag bị thiếu ở nhánh conversion. `resolve_run_record` chấp nhận absolute path và nhiều fallback, kể cả test evidence. Vì vậy có-file-trên-disk chưa đủ chứng minh record thuộc trusted store.

Giới hạn: probe chứng minh run metadata không đầy đủ vẫn được chấp nhận; không chứng minh hash audio bị qua mặt hay người dùng HTTP điều khiển được toàn bộ tham số thư viện.

Giao Anti: schema bắt buộc, so khớp run ID/hash/ref/conversion cho từng nhánh, giới hạn trusted namespace; tách trạng thái verified bytes khỏi verified transformation nếu identity không cần run record.

### F04 — P2: Bộ sửa transcript gán nhãn nói lắp quá đơn giản và phá raw contract

`src/seap/voice/student_corrector.py:158` coi hai token giống nhau là REPETITION. Probe `Em thấy vui vui.` bị gắn STUTTER_DETECTOR dù đây có thể là cách dùng hợp lệ. Candidate đề nghị xóa `vui.` nhưng corrected transcript không đổi vì regex synthesis không khớp dấu câu: candidate và bản sửa không đồng nhất.

`student_corrector.py:102,262` strip raw trước khi trả về. Probe input `  Xin chào.  ` trả raw `Xin chào.` dù docstring cam kết raw hoàn toàn không đổi.

Giao Anti: không suy nói lắp chỉ từ token lặp; phân biệt quan sát repetition với kết luận lỗi. Dùng occurrence/character offsets cho edit và giữ nguyên raw bytes/text; kiểm punctuation và reduplication hợp lệ.

### F05 — P1 cho nghiệm thu evidence: Handoff RUN-003B lệch artifact

Handoff `ANTI_SEAP_PRONUNCIATION_V0B_RUN003B_20260921.md:81,97,110–114` ghi tổng test 290.42s, discovery 133.48s, inference 20.31s, pipeline 20.44s, RTF 1.2942.

Artifact RUN-003B hiện tại:

- `pronunciation_v0b_test_execution_record.json`: total_duration_seconds=440.9844; discovery stderr ghi 175.637s.
- `performance_benchmark.json`: inference=10.5102s; pipeline=10.5562s; RTF=0.6685.
- Handoff ghi Windows build 26100; JSON environment ghi 19045.

Không kết luận gian dối hay nguyên nhân lệch. Nhưng bộ hồ sơ này chưa nhất quán và không thể dùng nguyên văn làm số liệu bảo vệ.

Giao Anti: sinh bảng tóm tắt từ artifact đúng run, ghi rõ các lần đo khác nhau; đóng binding reviewed HEAD đang PENDING trước khi tuyên bố reviewer acceptance.

### F06 — Giới hạn nghiên cứu quan trọng: chạy được chưa phải chấm đúng

`src/seap/pronunciation/scorer.py:33–34` dùng ngưỡng -0.75 với nhãn UNCALIBRATED_RESEARCH_THRESHOLD. Contracts ghi PRESERVED_NOT_SCORED cho thanh điệu; service FREE_SPEECH chuyển tất cả word decisions thành UNCERTAIN và bỏ word score (`service.py:408–415`).

Đây là giới hạn được code khai báo trung thực, không phải bằng chứng implementation làm sai nhiệm vụ đã giao. Tuy nhiên nó chặn tuyên bố hệ thống đã chấm phát âm tiếng Việt toàn diện hoặc phát hiện lỗi nói tự do đáng tin cậy. Alignment coverage và unit pass không phải accuracy.

Điều kiện cho claim mạnh hơn: corpus có nhãn chuyên gia, speaker/topic held-out, false-positive/false-negative và abstention, phân tầng phương ngữ/độ nhiễu; đánh giá thanh điệu riêng. Không đưa accuracy hoặc hiệu quả học tập chưa đo vào báo cáo.

### F07 — P2: Kiến trúc triển khai chưa nối thành app được mô tả

`deploy/Dockerfile.api:40` trỏ `seap.adapters.http.app:app`; `deploy/Dockerfile.worker:35` trỏ `seap.adapters.messaging.celery_app`. `src/seap/adapters` không tồn tại trên disk đã kiểm. Vì vậy các application entrypoint này chưa có implementation trong repo; không cần chạy Docker để xác nhận module đích thiếu.

Compose đã ghi rõ app profile dành cho giai đoạn sau, nên không coi đây là regression của gate infra đã duyệt. Nhưng README mô tả asynchronous execution engine ở hiện tại dễ làm người đọc hiểu nhầm hệ thống đã hoàn thiện. Demo hiện dùng ThreadingHTTPServer và store trên filesystem.

Giao Anti: capability matrix phân biệt thiết kế/domain/runtime/E2E; quickstart chạy được cho local demo và ghi app profile chưa khả dụng.

### F08 — P2, source finding: HTTP ingress chưa giới hạn body trước khi đọc

`demo_app/app.py:674,758,933,1010` đọc Content-Length trực tiếp bằng rfile.read; chưa có giới hạn body và timeout tại những boundary này. Audio cap ở bước xử lý sau không ngăn allocation/blocking ở HTTP ingress. ThreadingHTTPServer làm rủi ro tài nguyên tăng khi nhiều request cùng tới.

Chưa stress test hay gây OOM. Listener loopback giới hạn phạm vi rủi ro. Giao Anti: cap Content-Length, từ chối invalid/negative/oversize, timeout và giới hạn concurrent inference; regression bằng fake stream và request nhỏ.

## Bằng chứng reviewer chạy mới

Script: `tmp/astra_audit_20260921.py` (thư mục tmp có thể bị git ignore). Runtime: `.venv_isolated_py311/Scripts/python.exe`; HF_HUB_OFFLINE=1; PYTHONDONTWRITEBYTECODE=1. Exit 0.

Kết quả quan sát:

```json
{"probe":"static_traversal_readme_only","status":[200],"readme_match":true}
{"probe":"append_only_collision","same_revision_path":true,"second_file_now":{"revision":3},"file_count":2}
{"probe":"empty_identity_run_record","provenance_status":"VERIFIED"}
```

Student probes: `Em thấy vui vui.` sinh candidate REPETITION cho `vui.` nhưng corrected không đổi; `  Xin chào.  ` mất whitespace ngoài ở raw trả về. File ghi trong probe chỉ là evidence giả trong TemporaryDirectory và tự dọn; không ghi đè evidence dự án.

## Thứ tự xử lý

F01 → F02/F03 → F05 → F04/F08. Sau đó đối chiếu lại các claim khoa học và phạm vi triển khai. Suite có sẵn ghi 505 tests, 437 pass, 68 skip: không gộp 68 skip thành PASS hay dùng làm bằng chứng E2E hiện tại. Chưa rerun PostgreSQL/RabbitMQ hoặc suite full trong lượt review này.

Không sửa implementation trong lượt kiểm định. Chỉ thêm probe reviewer và tài liệu review này.
