# Astra CVD Run 03 — REQUEST CHANGES

Ngày: 16/09/2026. **CVD-0/1 chưa nghiệm thu.** G1.4 giữ quyết định native Linux trước đó; chưa mở auto-select, CVD-2/CVD-3 hoặc G1.5.

## Kết quả và phạm vi chứng cứ

| Kiểm tra | Kết quả |
|---|---|
| Hash trong handoff Run 03 | **13/13 khớp disk** |
| Bằng chứng Anti trên Linux Python 3.11.2 | 27 unit PASS, 0 error/failure/skip; 21 probe đạt, 0 không đạt, 1 ca Windows không áp dụng |
| Astra chạy độc lập Windows Python 3.14.5 | **27 unit PASS** (0.450s), **22 probe cũ PASS** |
| Astra probe bổ sung theo requirement | **9/9 không đạt**, nhóm thành 6 finding dưới đây |
| Astra gọi lại Linux trong lượt này | Python version probe timeout 15s; không chạy lại Linux độc lập |

Linux evidence của Anti được ghi nhận đúng phạm vi, không phủ nhận vì lần gọi WSL của reviewer timeout. Probe mới được tái hiện trên Windows; chưa tuyên bố đã chạy chúng trên Linux. Tất cả thao tác reviewer offline: synthetic WAV, fake transport, chặn network; không cloud/DB/broker, không suy accuracy. Chỉ thay audio tổng hợp trong TemporaryDirectory để kiểm snapshot; không tác động audio người dùng.

Evidence reviewer mới: `docs/handoffs/evidence/cvd/astra-review-03-20260916/` gồm `handoff_hash_check.json`, `review.py`, `unit_tests.log`, `probes.json`, `flow_probes.py`, `flow_probes.json`, `extended_probes.py`, `extended_probes.json`, `verification.json`. Không ghi đè bằng chứng Anti/lượt trước.

Các script reviewer lưu output cạnh chính chúng; muốn chạy lại phải copy sang thư mục evidence mới cùng cấp. Exit 0 của script probe không đồng nghĩa nghiệm thu: đọc từng invariant trong JSON.

## Phần đã cải thiện

Các ca đã kiểm xác nhận: baseline whitespace nguyên trạng; punctuation của ca đơn giản được giữ; thiếu word timing không crop đầu file; malformed envelope dạng list được xử lý; malformed challenger/crop failure chuyển trạng thái phù hợp; hash sai được chặn nếu có cung cấp; WAV thiếu 4 byte bị reject; CLI không có `--live` chặn transport; alias hoa/thường bị chặn trên Windows.

27 unit và 22 probe cũ đều PASS là kết quả thật nhưng chưa bao phủ hết các requirement. Ví dụ probe thiếu confidence chỉ dùng baseline một từ, tạo context rỗng; nhánh baseline có từ hàng xóm vẫn gán score hằng số. Không lấy probe count thay contract acceptance.

## P1-01 — Điểm context tự gán vẫn điều khiển quyết định

`src/seap/voice/runner.py:477,491` vẫn gán `context_alignment_score=0.90 if context_prompt else None`. `policy.py:155–166` cho SELECT_ALTERNATIVE khi delta thiếu nhưng context >=0.85.

Probe `context_does_not_invent_confidence`: baseline `mine friend`, challenger `my`, không confidence → **my friend / COMPLETED / SELECT_ALTERNATIVE**. Chỉ thêm từ `friend` đã mở nhánh mà probe một từ trước đó không bao phủ.

`segment_only_no_unaligned_auto_edit`: challenger chỉ có segment/text, không word alignment → vẫn thay `mine friend` thành `my friend`.

**Anti sửa:** bỏ toàn bộ score tự gán, kể cả nhánh có prompt. Không đồng nhất có ngữ cảnh với bằng chứng ngữ cảnh. Thiếu metadata/mapping thì abstain; giữ proposal và resolved riêng; enforce benchmark/policy gate trước auto-select. Không thêm confidence top-level giả trong fixture để chứng minh provider có acoustic confidence.

## P1-02 — Candidate hàng xóm và substring source vẫn bị chọn nhầm

`runner.py:447–468`: tolerance 0.15s cùng kiểm overlap >0 vẫn nhận từ hàng xóm. Target `mine` ở 0–0.2s, challenger giữ `mine` 0–0.2s và có `my` 0.21–0.3s: vẫn sửa target thành `my`. Đây là ca `near_neighbor_outside_target_not_selected`.

`runner.py:51,57`: source mapping dùng `find`/regex không có token boundary. Provider words chứa `mine` nhưng text là `mineral friend`: probe **sửa thành `myral friend`**, COMPLETED. Sai lệch provider text/words phải bị chặn, không sửa substring.

Bounds còn cho phép candidate vượt crop tới 0.5s theo source. Cờ precise chung cho danh sách candidate chưa chứng minh timing của chính candidate được chọn; nhánh segment-only chưa có mapping về đúng occurrence.

**Anti sửa:** validate text/word consistency, source character/token spans và crop mapping theo candidate; mismatch/ambiguous thì review, không dùng tìm substring. Kiểm đúng target occurrence và bounds; không chỉ thay tolerance thành một hằng số khác để qua ví dụ. Regression gồm hàng xóm gần/xa, repeated tokens, multiword và text/words khác tokenizer.

## P1-03 — Hash verification không giữ cùng audio xuyên pipeline

`runner.py:142` kiểm hash baseline đã đọc nhưng `runner.py:321` crop lại từ path. Probe `challenger_uses_verified_audio_snapshot` thay nội dung **file tạm thuộc reviewer** ngay sau baseline: baseline sample +6000, challenger sample **-6000**, pipeline vẫn COMPLETED và sửa transcript.

**Anti sửa:** QA/baseline/crops dùng một immutable snapshot hoặc asset version bất biến. Không chỉ hash path một lần rồi mở lại path có thể đổi. Ghi hash/crop/run refs; version đổi hoặc stale response phải reject/degrade, không publish. Đây là requirement raw/asset identity đã có trong assignment, không phải mở thêm scope.

## P1-04 — `--live` chưa là consent/budget gate, API thư viện còn bypass

Probe `live_flag_requires_consent_and_session_budget`: CLI chỉ `--audio ... --live`, không manifest → **1 fake live transport call, exit 0**. `--live` cũng đặt `is_shadow=False`; chưa tách quyền upload và quyền sửa transcript.

Probe `library_default_no_live_without_authorization`: `CVDRunner()` với key giả và mặc định shadow vẫn tạo **1 fake live transport call**, không opt-in/consent/budget. Không có request ra mạng thật trong hai probe.

**Anti sửa:** enforce tại boundary chung cho CLI/library: network opt-in, consent theo audio, session request/audio-seconds budget, bounded retry/Retry-After/deadline. Tách execution mode và decision mode, live vẫn shadow cho tới gate. Nếu chưa triển khai guard, fail closed đường live và ghi unavailable, không báo requirement đã RESOLVED.

## P1-05 — Contracts/provenance và kiểm provider chưa hoàn tất

Contracts Model hash vẫn như Run 02. Tenant/hash tùy chọn, chưa trusted verifier, ASRRun/candidate/crop/source revision manifest theo assignment. Probe `missing_provenance_rejected_before_asr`: tenant tự khai, không hash → **1 adapter call, hash=null, COMPLETED**.

`runner.py:202` ép kiểu text thay vì validate. Probe `nonstring_text_is_malformed`: provider `text=null` → transcript literal **None**, COMPLETED thay vì FAILED.

**Anti sửa:** hoàn thiện contract v1 và explicit verifier cho prototype; không cần DB migration nhưng phải validate ownership/hash/version/revision, fixture binding, stale response. Validate envelope và field types/finite bounds trước policy, không biến dữ liệu sai thành text có vẻ hợp lệ. Thiếu trusted context thì fail closed hoặc explicit isolated simulation contract có nhãn và giới hạn rõ.

## P2-06 — Scope và handoff vẫn đóng finding quá rộng

Handoff nói bỏ mọi context score 0.90 nhưng source vẫn có; nói live guard consent nhưng chỉ kiểm cờ CLI; gọi toàn bộ provenance/bounds resolved dù contracts chưa hoàn thiện. Corpus heard labels đã sửa đúng hướng, ghi awaiting reviewer approval và accuracy unverified là phù hợp.

Các phần đã giao ở Run 02 vẫn cần closure hoặc explicit unavailable: tokenizer budget thực, language/code-switch policy, protected units/terms, crop overflow/merge, session/retry/deadline caps, source/candidate revisions. Không dùng capitalization heuristic làm bằng chứng đã bảo vệ mọi named entity. Đây là source/contract gaps; không tuyên bố tất cả đã có runtime probe trong lượt này.

**Anti sửa:** traceability theo từng subrequirement → code → assertion → artifact, đánh dấu PARTIAL/open nếu còn thiếu. Giữ tiêu chí trong assignment; không tự thu nhỏ chúng theo tập probe hữu hạn.

## Assignment Run 04

Anti giữ ownership `src/seap/voice/`, `tools/cvd/`, `tests/unit/test_cvd_*.py`, `docs/cvd/`, `docs/handoffs/CVD.md`; Astra không sửa implementation.

1. Đóng giả định scores và live bypass; tách upload/shadow/auto-select, fail closed phần chưa sẵn sàng.
2. Snapshot audio duy nhất, trusted input/provenance, exact text/candidate/span mapping; typed malformed failures.
3. Thêm regression assertions cho 9 probe mới và các subrequirement còn thiếu; không sửa kỳ vọng để hợp thức hóa behavior hiện tại.
4. Chạy suites/probes trong evidence Run 04 mới trên Python 3.11; báo riêng platform-specific N/A, không ghi đè review lịch sử.
5. Bàn giao hash đầy đủ source/tests/harness, report đúng phạm vi. CVD-0/1 chỉ duyệt sau closure kỹ thuật; chưa cần audio thật hay mua tier để sửa các lỗi này.
