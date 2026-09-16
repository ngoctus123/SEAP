# CVD Run 02 — Báo cáo dọn tài liệu và kiểm tra luồng

Ngày: 16/09/2026. Reviewer: Astra. **Quyết định: REQUEST CHANGES — CVD-0/1 chưa duyệt.**

## Cập nhật nghiệm thu từ chứng cứ Linux — 16/09/2026

Astra đã đối chiếu bộ artifact mới tại `evidence/cvd/astra-linux-check-20260916/`, được ghi khoảng 07:25. Đây là xác minh chứng cứ trên disk; Astra không chạy lại Linux độc lập trong lượt đối chiếu này.

- Runtime ghi nhận: **Linux WSL2 kernel 5.10.16.3, Python 3.11.2**, executable `/home/seap/.venvs/seap-g1-audit/bin/python`, `jsonschema==4.26.0`.
- **27 unit PASS**, 0 failure/error/skip, 0.296 giây.
- **7 probe đạt, 14 không đạt, 1 không áp dụng**. Ca alias hoa/thường Windows không áp dụng trên filesystem tạm Linux phân biệt hoa/thường; không được tính là lỗi đã sửa hoặc PASS trên Windows.
- **16/16 hash source/test/schema/dependency khớp disk**. Summary khớp JSON chi tiết và stdout logs. Harness có sửa chuẩn hóa dấu phân cách đường dẫn Windows sang Linux khi đối chiếu hash; không thay tiêu chí kiểm tra. Mạng bị chặn bằng mocks.
- Trạng thái target Python 3.11 chuyển từ **NOT RUN** sang **ĐÃ CHẠY OFFLINE, CÒN 14 PROBE KHÔNG ĐẠT**. Blocker thiếu chứng cứ môi trường đích của lượt trước đã được gỡ; **CVD-0/1 vẫn REQUEST CHANGES**, chưa mở auto-select/CVD-2/CVD-3/G1.5. Không có bằng chứng cloud accuracy hoặc full E2E.
- Dấu vết đối chiếu và SHA-256 của 11 artifact: `evidence/cvd/astra-linux-check-20260916/astra_artifact_verification.json`.

**Lưu ý nguồn bằng chứng:** `unit_tests.log`, `probes.json`, `flow_probes.json` trong thư mục `astra-review-02-20260916` hiện đã bị chạy ghi đè thành kết quả Python 3.11 (mtime khoảng 07:14). Không dùng ba file đó làm snapshot Windows bất biến. Các số Windows bên dưới là kết quả Astra đã quan sát ở lượt trước; bộ Linux mới trong thư mục riêng là nguồn đối chiếu hiện tại. Giữ nguyên artifact hiện có, không tiếp tục ghi đè. Các dòng NOT RUN và tình trạng WSL bên dưới mô tả lần kiểm trước cập nhật này.

## 1. Kết luận

Tool đã có chuỗi QA → baseline ASR → phát hiện span → crop/context → challenger → policy → result/CLI. Một số lỗi Run 01 đã sửa, nhưng chưa bảo đảm đúng audio, đúng occurrence và bảo toàn dữ liệu ở các nhánh biên. Không bật auto-select hoặc mở CVD-2/CVD-3/G1.5 theo kết quả này.

G1.4 giữ quyết định đã duyệt trong native Linux scope. Lượt này không tái kiểm G1.4, không thay code implementation của Anti, không gọi cloud/DB/broker.

## 2. Công nghệ thực tế và giới hạn

- Prototype Python dạng thư viện `src/seap/voice/` và CLI `tools/cvd/cli.py`; WAV PCM 16-bit, QA bằng `wave`/`struct`.
- Adapter Groq dùng HTTP multipart qua `urllib`; model mặc định `whisper-large-v3-turbo`. Runner dùng cùng adapter/model cho baseline và challenger; chưa có cấu hình riêng cho challenger `whisper-large-v3` như phương án thử trong assignment.
- Input: audio/path, language, context/glossary và một số metadata. Output: baseline/resolved transcript, quality report, decisions, simulation/shadow flags.
- Chọn span bằng confusion sets EN/VI và confidence nếu có; challenger nhận crop và context. Đây chưa phải phonetic scorer, chưa có bằng chứng cải thiện accuracy.
- Không tìm thấy import `seap.voice`/`CVDRunner` ngoài module voice trong `demo_app` và `src/seap`: phạm vi đang là prototype độc lập, chưa chứng minh full E2E nghiệp vụ.

## 3. Dọn Markdown

Đã sao lưu, đối chiếu SHA-256 rồi xóa **8 file** khỏi workspace:

1. `SEAP_Finetune_Data_Preparation_Guide.md`
2. `SEAP_Experimental_Recording_Scripts.md`
3. `Whisper_Large_v3_Turbo_Review.md`
4. `docs/handoffs/ASTRA_G14_REVIEW_20260908.md`
5. `docs/handoffs/ASTRA_G14_REVIEW_20260909.md`
6. `docs/handoffs/ASTRA_G14_RUN03_REVIEW_20260909.md`
7. `docs/handoffs/ASTRA_G14_RUN04_REVIEW_20260915.md`
8. `docs/handoffs/ASTRA_G14_NEXT_ASSIGNMENT_20260909.md`

Ba tài liệu gốc là nghiên cứu/fine-tune/kịch bản đọc cũ ngoài nhánh free speech hiện tại. Năm tài liệu G1.4 là review/chỉ thị lịch sử đã được Run 05 thay thế về quyết định nghiệm thu. Đây là dọn tạm thời, không phủ nhận giá trị lịch sử.

Bản khôi phục: `G:/SEAP_MD_Archive/20260916-cvd-review/`, giữ nguyên đường dẫn tương đối. `manifest.json` tại đó ghi đường dẫn gốc, đường dẫn bản sao, hash và lý do. Manifest cũng được lưu trong evidence của lượt này. Các tham chiếu lịch sử tới 5 review đã dọn được tra qua manifest; không sửa nội dung quyết định nghiệm thu cũ để che lịch sử.

Giữ AGENTS, README/runbook, kiến trúc/kế hoạch/backlog, checkpoints, quyết định duyệt G1, assignment/review CVD và toàn bộ bằng chứng thực thi. Không xóa tài liệu phụ thuộc hay thư viện bên ngoài chỉ vì có đuôi Markdown.

## 4. Bằng chứng chạy độc lập

| Kiểm tra | Kết quả |
|---|---|
| CVD unit suites hiện tại | **27 PASS**, 0 failure/error/skip, 0.673 giây |
| Reviewer probes bổ sung theo invariant | **7 đạt, 15 không đạt**, tổng 22 |
| Runtime thực thi | Windows, Python **3.14.5** |
| Python 3.11/Linux | **NOT RUN**; kiểm SCM hiện tại thấy `LxssManager=StopPending`; `py -0p` chỉ liệt kê 3.14 |
| Cloud / ASR accuracy / DB / broker | Không chạy; audio tổng hợp và fake transport, không suy accuracy |

Unit PASS xác nhận các test hiện có, không xác nhận toàn bộ assignment. 15 probe không đạt là 15 trường hợp kiểm tra, được nhóm thành các finding bên dưới, không phải 15 lỗi độc lập. Probe tên riêng là ca bảo thủ với token `Mine`, chưa chứng minh khả năng nhận diện tên riêng tổng quát.

Evidence mới, không ghi đè Run 01 hay Run 02 của Anti:

`docs/handoffs/evidence/cvd/astra-review-02-20260916/`

- `review.py`, `unit_tests.log`, `probes.json`, `review_stdout.log`: chạy lại suite/probe cũ sau khi đọc an toàn script/tests.
- `flow_probes.py`, `flow_probes.json`: kiểm tra các invariant bổ sung, chặn `urlopen` và socket connect; dùng key giả, không đọc/in key thật.
- `markdown_archive_manifest.json`: danh sách tài liệu đã dọn.
- `source_hashes.json`, `handoff_hash_check.json`: snapshot source/test và đối chiếu bảng hash Anti.

Lệnh tái hiện từ root dự án (chạy trong thư mục evidence mới nếu cần lần khác):

```powershell
$env:PYTHONIOENCODING='utf-8'
python docs/handoffs/evidence/cvd/astra-review-02-20260916/review.py
python docs/handoffs/evidence/cvd/astra-review-02-20260916/flow_probes.py
```

Các script ghi artifact cạnh chính chúng; không chạy lại lên snapshot hiện có. Script probe hiện báo kết quả qua JSON, không dùng exit 0 làm bằng chứng toàn bộ invariant PASS.

## 5. Các nhánh đã xác nhận đạt

- Mặc định shadow giữ resolved bằng baseline đã được runner tiếp nhận.
- Replay có fixture vẫn chặn live khi có key giả; gắn simulation.
- Live thiếu key trả FAILED, không sinh mock transcript.
- `seat` không còn bị thay thành `sit` chỉ do challenger là `situation`.
- `mine and mine`: chỉ occurrence đầu được thay, occurrence thứ hai timeout giữ nguyên và DEGRADED.
- 10 spans chỉ tạo 4 adapter calls: 1 baseline + 3 challenger.
- Audio gốc của bộ probe giữ nguyên hash. Phép thử overwrite chỉ tác động bản sao tạm riêng trong TemporaryDirectory.

## 6. Findings cần Anti sửa

### P1-01 — Live guard và bảo toàn raw chưa an toàn

`tools/cvd/cli.py:53,63,67`: không có fixture thì tạo adapter live; `--live` chỉ điều khiển shadow/edit. Fake transport ghi nhận **1 lần vào `_live_transcribe` dù CLI không có `--live`, consent hoặc budget manifest**. Không có request ra mạng thật.

`cli.py:40,43,97`: so đường dẫn bằng chuỗi phân biệt hoa/thường. Trên Windows, output `CASEGUARD.WAV` + `--force` ghi đè input `caseguard.wav`: exit 0, raw hash đổi trên bản sao tạm.

**Sửa:** tách network mode khỏi decision mode; enforce opt-in, consent và session request/audio budget trước bất kỳ transport call. So nhận dạng file/path chuẩn hóa có xử lý alias, kiểm lại an toàn lúc publish; `--force` không được cho phép ghi đè raw/fixture. Test khác hoa/thường, hardlink/symlink nếu môi trường hỗ trợ, output race và fixture alias bằng file tạm.

### P1-02 — Policy vẫn dùng điểm tự gán

`runner.py:315–316`, `policy.py:150`: challenger thiếu confidence có thể kế thừa confidence baseline; context score vẫn cố định **0.90**, đủ vượt ngưỡng 0.85. Probe không có acoustic confidence vẫn `mine → my`, SELECT_ALTERNATIVE. Handoff ghi RESOLVED chưa đúng.

**Sửa:** metadata chưa có phải null, giữ đúng nguồn; không cấp xác suất/context score hằng số. Auto-select chỉ mở sau policy revision và benchmark gate từng ngôn ngữ. Trước đó proposal/needs_review phải thể hiện thiếu bằng chứng, không giả danh superior.

### P1-03 — Candidate chưa gắn đúng vị trí, timing vẫn có thể sai

`runner.py:215,285–316`: crop offsets nhận về nhưng không dùng để kiểm/mapping candidate; bất kỳ word list khác rỗng đều được coi precise.

Probe đã tái hiện:

- Challenger text `my` nhưng words chỉ có `friend` vẫn PRECISE_ALIGNED.
- Candidate word ở giây **99–100** trên audio 5 giây/crop ngắn vẫn được chọn.
- Crop text có target `mine` ở 0–0.2 và từ hàng xóm `my` ở 0.4–0.6: target vẫn bị sửa thành `my`.
- Baseline chỉ có segment 3–4 giây: runner tạo các word 0–0 và vẫn gửi challenger crop đầu file.

**Sửa:** mapping source span → crop-local interval → đúng candidate word/sequence, validate finite/order/bounds/duration, cấm lấy token hàng xóm. Không có timing thì giữ segment bounds/needs alignment, không dùng 0–0 làm timing thật. Cần tests crop offset, multiword/tokenizer changes và overflow.

### P1-04 — Transcript và protected entities chưa được giữ nguyên

`runner.py:120,344`: `.strip()` sửa baseline ngay khi tiếp nhận; reconstruct bằng join làm mất spacing/newline/dấu câu gắn vào token bị sửa.

Probe: `Well,  mine!\nfriend.` thành `Well, my friend.`. Shadow với baseline có khoảng trắng đầu/cuối cũng không giữ nguyên raw text. Ca `Mine` bị thay thành `my`; policy mới bảo vệ phủ định/số, chưa có guard tên riêng/đơn vị/thuật ngữ theo assignment.

**Sửa:** lưu baseline nguyên trạng, áp edits bằng source character/span offsets và revision; giữ mọi vùng không sửa. Thực thi protected-category/unknown handling, thêm punctuation, casing, fillers, multiword regression.

### P1-05 — Provenance/ownership mới là trường dữ liệu, chưa được kiểm

`contracts.py:145–157`, `runner.py`: tenant/hash tùy chọn và truyền nguyên vào output. Probe `asset_hash=INCORRECT_HASH`, tenant tùy ý vẫn gọi ASR và COMPLETED.

Chưa có ASRRun/candidate/crop/source revision refs theo contract đã giao; model/policy revision không thành manifest kiểm được. Replay fixture không ràng buộc hash audio/crop.

**Sửa:** trusted boundary hoặc explicit offline verifier; kiểm hash/version/ownership trước ASR, ràng buộc fixture/source và stale response. Hoàn thiện contracts v1, validate Candidate/Decision/result và serialization; chưa cần migration DB để thực hiện prototype.

### P1-06 — Failure handling còn publish sai trạng thái

- Provider trả JSON array: runner thoát **AttributeError** ở `.get`, không structured FAILED.
- Challenger timestamp `bad`: lỗi parse bị nuốt; vẫn SELECT_ALTERNATIVE, resolved `my`, **COMPLETED**.
- Baseline span vượt duration gây crop failure nhưng pipeline vẫn **COMPLETED**.

**Sửa:** validate provider envelope trước truy cập; baseline malformed → FAILED; challenger/crop malformed → DEGRADED + giữ baseline + needs_review. Không tái sử dụng text không hợp lệ để chọn từ. Test null/list/wrong-field-types, HTTP 5xx, timeout và partial result.

### P2-07 — QA truncation còn hở; context/language/caps chưa đầy đủ

`quality.py:118–119,183–188`: so file size với data size +36, không kiểm đủ số byte/frame thực đọc. WAV bị cắt mất **4 byte cuối** vẫn `is_valid=true`.

Source review thêm: context budget dùng heuristic 4 chars/token, chưa phải tokenizer thực; auto language trộn EN/VI dictionaries, chưa dùng policy detected language/code-switch; crop giới hạn 5s/padding 0.4s chưa có rationale/evidence cho thay đổi khỏi assignment; chưa merge overlapping crops, retry/Retry-After/wall-time/session caps. Đây là source findings, không tuyên bố đã tái hiện tất cả bằng runtime.

**Sửa:** kiểm byte/frame đọc đủ theo data chunk, giới hạn tài nguyên; budget theo tokenizer hoặc định nghĩa bảo thủ có chứng minh; language/crop policy versioned, không tự đổi tiêu chí; giữ QA warnings trong decision policy.

### P2-08 — Handoff và nhãn corpus vẫn sai

`docs/handoffs/CVD.md:80` định nghĩa heard transcript là “what baseline ASR perceived”, trái assignment: **hai người nghe độc lập chép verbatim**, adjudicate bất đồng, intended do người nói xác nhận riêng. ASR không phải ground truth.

Các dòng RESOLVED toàn bộ chưa khớp findings trên. Tên unit test chứa “live” vẫn dùng replay fixtures, không chứng minh cloud. Cần ghi CVD-0/1 awaiting reviewer approval; accuracy unverified; Python 3.11 chưa chạy.

## 7. Giao Anti vòng tiếp theo

Anti giữ ownership implementation: `src/seap/voice/`, `tools/cvd/`, `tests/unit/test_cvd_*.py`, `docs/cvd/`, handoff `CVD.md`. Không sửa/xóa evidence reviewer để làm xanh kết quả.

1. Đóng cloud opt-in/consent/budget và raw overwrite alias trước.
2. Bỏ fake scores; hoàn thiện trusted contracts/provenance và exact candidate alignment.
3. Bảo toàn transcript/protected spans; sửa typed failure states, QA truncation và các caps còn thiếu.
4. Biến từng probe không đạt thành regression assertions theo yêu cầu, thêm ca bắt buộc assignment chưa được bao phủ; không thay expectation thành hành vi lỗi hiện tại.
5. Sửa nhãn corpus/handoff, chuẩn bị Run 03 với hashes/evidence mới. Target Python 3.11 khi runtime truy cập được, không dùng Windows PASS thay thế.

Không cần thu audio thật, mua tier hoặc triển khai thêm công nghệ để sửa những lỗi offline này. Live accuracy/chi phí chỉ đánh giá sau technical gate và consent/budget hợp lệ.
