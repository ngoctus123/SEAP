---
status: in-progress
branch: master
timestamp: 2026-09-21T22:48:30+07:00
reviewed_head: fe30433d4a27c88e1dca529c1a8e6e01614471e2
---

# Điểm tiếp tục: Astra kiểm định dự án, REQUEST CHANGES

Lưu theo yêu cầu user: “lưu lại phiên để sau k phải đọc lại toàn bộ”. Lượt lưu không sửa implementation, không chạy lại tests, không commit/push.

## Khôi phục nhanh

1. Đọc checkpoint này và `docs/handoffs/ASTRA_PROJECT_AUDIT_20260921.md` (báo cáo đầy đủ F01–F08).
2. Kiểm `git status --short`, HEAD và diff từ reviewed_head; đọc handoff mới của Anti nếu có. Chỉ mở source/tests liên quan finding đang xử lý; không đọc lại toàn bộ review lịch sử.
3. Astra reviewer, Anti implementer. User yêu cầu phê bình gắt gao nhưng có căn cứ; không tự sửa code khi chỉ được giao review.

## Trạng thái đã xác minh trong phiên

- HEAD: `fe30433d4a27c88e1dca529c1a8e6e01614471e2`, branch master.
- Source commit RUN-003B: `b0631ada51c866ba7da602495dfac9306b686e74`; evidence commit `e5c17b6cfc65ea3eaf938ab35e6e27ddbba97523`.
- Diff S..HEAD cho `src demo_app tests/unit` rỗng tại lúc audit. Không mặc định kết quả đó còn đúng ở phiên sau.
- Source hiện có FLR, student UI, pronunciation V0B; checkpoint 15/09 và README không đủ mô tả trạng thái mới.
- G1.4 approval lịch sử vẫn chỉ trong native Linux scope; phiên này không thu hồi/mở rộng approval. Chưa cấp acceptance CVD/Pronunciation/full E2E.

## Findings cần giữ nguyên mức bằng chứng

1. **F01/P1, đã probe:** `demo_app/app.py:568–572,1275` static traversal `/static/../../README.md` trả 200 và đúng README root qua gọi trực tiếp handler. Chỉ đọc README vô hại. Listener loopback; chưa chứng minh remote/browser exploit.
2. **F02/P1, đã probe:** `src/seap/pronunciation/service.py:483` append-only sai: lưu cùng analysis ID, revision timestamp nguyên giây, mode w. Lần 3 cùng giây ghi đè revision 2; 3 lần lưu còn 2 file. Không nói UUID mặc định luôn va chạm.
3. **F03/P1, đã probe:** identity provenance dùng fixture/hash đúng nhưng run record tạm `{}` vẫn VERIFIED. `service.py:315–342`; conversion fields còn optional ở 295–305; resolver chấp nhận arbitrary absolute path/fallback. Không nói audio hash bị bypass hay HTTP caller điều khiển được hết tham số thư viện.
4. **F04/P2, đã probe:** StudentCorrector đánh `Em thấy vui vui.` thành REPETITION cho `vui.`; candidate xóa nhưng corrected không đổi do punctuation regex. Raw `  Xin chào.  ` bị strip trái contract. `student_corrector.py:102,158,323`.
5. **F05/P1 evidence, đối chiếu file:** RUN-003B handoff ghi pipeline 20.44s/RTF 1.2942, artifact `performance_benchmark.json` ghi 10.5562s/0.6685; tổng test 290.42s vs JSON 440.9844s; discovery 133.48s vs stderr 175.637s; Windows build 26100 vs 19045. Chưa kết luận nguyên nhân/gian dối; cần đồng bộ đúng run trước dùng số liệu bảo vệ.
6. **F06, giới hạn khoa học:** threshold -0.75 UNCALIBRATED_RESEARCH_THRESHOLD; tone PRESERVED_NOT_SCORED; FREE_SPEECH tất cả word decision UNCERTAIN, bỏ word_score. Không phải lỗi nếu đúng scope prototype, nhưng không chứng minh accuracy/hiệu quả học tập.
7. **F07/P2, source:** Docker CMD trỏ `seap.adapters.http.app`/`seap.adapters.messaging.celery_app`, thư mục src/seap/adapters chưa có. Compose đánh app profile future, không coi thiếu module là regression của infra gate. README cần phân biệt designed/implemented/runtime.
8. **F08/P2, source only:** `app.py:674,758,933,1010` đọc Content-Length trực tiếp trước cap body/timeout. Chưa stress/OOM probe. Loopback giảm phạm vi.

Ưu tiên Anti: F01 → F02/F03 → F05 → F04/F08; sau đó sửa claims/capability matrix. Reviewer kiểm độc lập từng invariant sau sửa.

## Probe, runtime, giới hạn

- Script reviewer: `tmp/astra_audit_20260921.py` (còn tồn tại, tmp có thể bị git ignore). Đọc trước khi chạy. Không dùng evidence cũ làm output ghi đè.
- Chạy bằng `.venv_isolated_py311/Scripts/python.exe`, HF_HUB_OFFLINE=1, PYTHONDONTWRITEBYTECODE=1, PYTHONIOENCODING=utf-8; exit 0. Import thư viện có thể khá chậm trước output đầu tiên.
- Script dùng direct HTTP handler, StudentCorrector, FixtureAcousticAdapter; fixture thật cho bytes/hash, không inference real model. Fake persistence/empty JSON trong TemporaryDirectory tự dọn.
- Outputs quan trọng đã chép vào báo cáo audit. Không gọi cloud, DB/broker, không migrate, không chạy full suite hay benchmark acoustic mới; không browser/screenshot QA.
- 505 total/437 pass/68 skip là artifact Anti, không phải reviewer rerun, không coi skip là pass hoặc proof full E2E.
- PowerShell gọi Python -c chứa quote từng làm mất quote và SyntaxError; dùng script file thay thế.

## File và công việc đang dở

- Báo cáo audit là file mới chưa commit ở thời điểm lưu.
- `git status --short` trước lưu còn hai file user/unrelated: `docs/SEAP_TOOL_PIPELINE_ARCHITECTURE.docx`, `docs/~$AP_TOOL_PIPELINE_ARCHITECTURE.docx`; giữ nguyên, không stage/xóa.
- Tracked diff và staged diff rỗng trước lưu; global git ignore báo Permission denied, nên không tuyên bố đã inventory mọi ignored file.
- Phiên có khôi phục MCP local bridge/tunnel và cấp pairing theo yêu cầu trước đó, nhưng chưa có `workspace_info` từ ChatGPT xác nhận end-to-end. Không lưu URL tạm, pairing code, token/API key vào checkpoint hay memory. Nếu cần MCP thì kiểm trạng thái mới, không tái sử dụng thông tin phiên.

## Phạm vi đã lưu

Checkpoint + báo cáo là điểm bắt đầu cho phiên sau. User chưa yêu cầu triển khai sửa F01–F08. Khi Anti nói đã sửa, đọc đúng diff/handoff/probes mới rồi kiểm lại; không nghiệm thu chỉ dựa test count hoặc COMPLETE/READY FOR AUDIT.
