# Astra CVD Run 04 — REQUEST CHANGES

Ngày: 16/09/2026. **CVD-0/1 chưa nghiệm thu.** Anti đã sửa nhiều ca cụ thể, nhưng các guard chưa thực thi đầy đủ requirement. Giữ G1.4 native Linux scope; chưa mở auto-select, CVD-2/CVD-3/G1.5.

## Bằng chứng

- **15/15 SHA-256 trong handoff khớp disk**.
- Artifact Anti Linux Python **3.11.2**: **27 unit PASS**, 0 failure/error/skip; **21 flow PASS, 1 N/A**; **9 extended PASS**. Đã đối chiếu summary và JSON chi tiết; không coi đây là Astra chạy Linux độc lập trong lượt này.
- Astra chạy lại Windows Python **3.14.5**: **27 unit PASS (0.418s), 22 flow PASS, 9 extended PASS**.
- Astra kiểm tính tổng quát của guard: **8 probe không đạt**, các giá trị chi tiết trong `generalization_probes.json`. Các probe này chỉ được chạy Windows trong lượt review này.
- Không gọi cloud/DB/broker; toàn bộ transport giả, key giả, WAV tổng hợp trong thư mục tạm. Không sửa implementation của Anti.

Evidence reviewer: `docs/handoffs/evidence/cvd/astra-review-04-20260916/`, gồm suites/probes đã chạy, `handoff_hash_check.json`, `generalization_probes.py`, `generalization_probes.json`, `verification.json`. Script ghi output cạnh chính nó; copy sang thư mục run mới trước khi tái chạy, không ghi đè snapshot.

## Phần đã sửa đúng phạm vi

- Bỏ context score hằng số khỏi runner.
- Challenger crop dùng bytes snapshot đã đọc/kiểm hash; probe thay path sau baseline đã PASS.
- Bảo vệ source token boundary chặn trường hợp `mineral → myral` đã biết.
- Baseline text null được reject; segment-only candidate không tự sửa theo confidence delta.
- Library mặc định chặn live; CLI thiếu cờ/consent/budget chặn. Tuy nhiên tính hợp lệ và enforcement của consent/budget còn lỗi như dưới đây.

## P1-01 — Thiếu confidence vẫn tự sửa theo dấu câu/từ lặp

`policy.py:156–159`: thiếu confidence delta nhưng `has_attached_punct` hoặc `is_repeated` và precise timing thì SELECT_ALTERNATIVE. Đây không phải bằng chứng từ nào được nói đúng.

Probe cùng điều kiện thiếu confidence:

- `mine` → giữ `mine`, NEEDS_REVIEW.
- `mine!` → **my!**, SELECT_ALTERNATIVE.
- `mine?` → **my?**, SELECT_ALTERNATIVE.
- `mine mine` → **my my**.

**Sửa:** bỏ ngoại lệ dấu câu/lặp khỏi policy bằng chứng. Mọi thiếu evidence hợp lệ đều abstain; feature flag/config không được bypass gate benchmark auto-select. Giữ proposal riêng, không dùng cấu trúc token thay cho acoustic evidence.

### Điều chỉnh test bắt buộc, không giữ PASS bằng workaround

Một số test/probe cũ của reviewer và unit suite trộn hai mục đích: kiểm occurrence/punctuation và kỳ vọng SELECT_ALTERNATIVE dù fixture thiếu evidence. Đây là thiếu sót thiết kế test, không phải yêu cầu nghiệp vụ chọn từ thiếu bằng chứng.

Anti được sửa **test hiện hành hoặc bản copy run mới** theo invariant gốc: tách test policy phải abstain khi thiếu evidence khỏi test apply-edit dùng quyết định cho phép được inject rõ ràng hoặc fixture evidence hợp lệ. Không sửa artifact lịch sử; lập mapping test cũ → test mới và lý do. Không cần giữ số lượng test hoặc mọi assertion cũ khi chúng trái contract. Regression phải kiểm dấu câu/từ lặp không tự thay đổi quyết định evidence.

## P1-02 — Tenant guard chặn tên mẫu, chưa kiểm ownership

`runner.py:135`: kiểm literal `tenant_id == "unverified-tenant"` hoặc thiếu hash. Probe cùng hash audio hợp lệ, không có trusted verifier:

| Tenant tự khai | Adapter calls | Status |
|---|---:|---|
| unverified-tenant | 0 | FAILED |
| unverified-tenant-2 | 1 | COMPLETED |
| tenant-other | 1 | COMPLETED |

Hash chỉ chứng minh nội dung, không chứng minh tenant sở hữu asset. **Sửa:** bỏ blacklist literal; dùng trusted application boundary hoặc explicit injected test verifier, validate ownership/asset/version/revisions. Đổi identifier không được đổi kết quả xác thực khi authorization evidence như nhau. Không cần DB migration cho prototype nhưng không được tự nhận provenance đầy đủ.

## P1-03 — Consent/budget chỉ kiểm truthiness, chưa có enforcement

`cli.py:74,91`: không mở/validate manifest, không trừ budget. Consent path không tồn tại và budget **1, -1, NaN** đều dẫn tới **4 fake transport calls, exit 0**. File `{}` với budget 1 cũng tạo 4 calls. Đơn vị budget hiện ghi mơ hồ request/audio-seconds; nếu là request thì vượt 1, nếu là audio-seconds thì baseline 5 giây đã vượt 1.

`groq_adapter.py:46`: chỉ `SEAP_LIVE_OPT_IN=true` đã cho library gọi transport mà không manifest/budget. Probe tạo 1 call. `cli.py:96` còn gắn `--live` với `is_shadow=False`.

**Sửa:** consent record hợp lệ gắn đúng audio/hash và quyền xử lý; budget có đơn vị, finite/positive và reserve/decrement trước từng baseline/challenger/retry. Cùng gate cho CLI/library; env/boolean không thay authorization object đã validate. Live transcription mặc định shadow, auto-edit cần gate riêng. Chưa triển khai được thì disable live rõ ràng và fail closed; không giả lập kiểm manifest bằng sự tồn tại chuỗi path. Không yêu cầu thêm hình thức ký pháp lý/cryptographic ngoài scope đã giao.

## P1-04 — Alignment phụ thuộc số từ challenger, malformed text vẫn được chọn

`runner.py:493`: challenger nhiều từ dùng strict interval, một từ lại được tolerance 0.15s. Probe target `mine` 0–0.2s, challenger một từ `my` **0.21–0.3s** với confidence cao → **my friend**, COMPLETED. Token ở ngoài target vẫn lọt khi danh sách chỉ còn một từ.

`runner.py:461`: text challenger bị ép `str(...)`, chưa validate như baseline. Probe challenger `text=null` nhưng words chứa `my` → **my friend**, COMPLETED; phải DEGRADED và giữ baseline.

**Sửa:** mapping/time bounds và provider validation thống nhất, không phụ thuộc số phần tử trong fixture. Validate text/word consistency, finite timestamps, crop bounds và occurrence. Bất kỳ mismatch/malformed phải abstain/degrade, không publish như complete. Kiểm hoán đổi một/nhiều word cùng dữ kiện timing.

## P2-05 — Contract và traceability vẫn chưa đóng toàn bộ

Contract changes thêm `is_repeated` chưa thay thế ASRRun/candidate/crop/context/policy/source revisions và verifier đã giao. Các gaps tokenizer, language policy, retry/Retry-After/deadline/session caps và fixture binding từ review trước chưa được đóng chỉ bởi các probe hữu hạn PASS. Handoff “Fully Remediated”, toàn bộ RESOLVED chưa phù hợp.

**Sửa:** bảng từng subrequirement phải ghi implemented/tested/open/unavailable. Không bổ sung rule theo tên, dấu câu, số từ của test để đạt count. Không mở rộng công nghệ; đóng đúng contract hiện có. Các scope chưa làm phải fail closed và báo trạng thái thật, không tự thay tiêu chí nghiệm thu.

## Assignment Anti Run 05

1. Bỏ hai workaround: structural auto-select và tenant blacklist. Sửa thiết kế test như P1-01, giữ các artifact cũ nguyên trạng.
2. Enforce consent/budget có kiểu và đơn vị rõ tại boundary chung; tách live/shadow/auto-select.
3. Hoàn thiện candidate/provider contracts, source/crop mapping và failure semantics; giữ snapshot bytes đã sửa tốt.
4. Viết regression theo lớp dữ liệu: đổi tenant IDs, punctuation, số lần lặp, một/nhiều word; missing/invalid/wrong-asset consent; budget âm/NaN/Inf/exhausted; baseline/challenger malformed. Chứng minh guard bằng assertions và call counts, không chỉ tên test.
5. Chạy trên Linux Python 3.11 trong thư mục Run 05 mới, Windows cho ca filesystem-specific; xuất manifests/hash và traceability đúng phạm vi. Astra review lại; không cần thu corpus/mua tier để sửa những lỗi offline này.

Anti sở hữu implementation, unit tests và handoff; Astra chỉ thêm evidence/review và cập nhật trạng thái. G0/G1.4 không bị thay đổi bởi lượt review CVD này.
