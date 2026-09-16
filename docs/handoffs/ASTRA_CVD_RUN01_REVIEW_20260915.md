# Astra CVD Run 01 review — REQUEST CHANGES

Ngày: 2026-09-15. Đối chiếu `CVD.md` revision 1.0.0 và `ASTRA_CVD_PLAN_AND_ANTI_ASSIGNMENT_20260915.md`.

## Quyết định

**CVD-0/CVD-1 chưa duyệt.** Đã có skeleton module và 19 unit tests, nhưng nhiều invariant cốt lõi bị vi phạm. Chưa chuyển sang CVD-2 live hoặc G1.5; không yêu cầu người dùng thu corpus/mua tier để giải quyết những lỗi offline này.

- Reviewer chạy **19/19 unit PASS, 0 error/failure/skip trên Windows Python 3.14.5** với network `urllib.request.urlopen` bị chặn bằng mock.
- Các probe reviewer offline phía dưới đã tái hiện lỗi. Audio probe là PCM tổng hợp để kiểm đường code, không phải tiếng nói và không chứng minh độ chính xác ASR.
- Python 3.11 WSL: lệnh không trả output, chưa tạo log; SCM báo `LxssManager=STOP_PENDING`. Reviewer dừng riêng launcher `wsl.exe` PID 14044 do mình khởi chạy, không dừng service/svchost, không reboot. **Target Python 3.11 NOT RUN**, không coi Windows PASS là target acceptance.
- Không gọi cloud, DB hay broker trong lượt này. Không thay implementation của Anti.

## P1-01 — Điểm confidence/ngữ cảnh tự gán và auto-select chưa qua gate

`src/seap/voice/runner.py:161–162`: challenger được gán `min(1.0, baseline_confidence + 0.20)` và `context_alignment_score=0.90` bất kể bằng chứng provider. `policy.py` dùng context>=0.85 hoặc delta>=0.15 để tự chọn. `groq_adapter.py:168` mặc định confidence=0.90; segment logprob còn bị biến thành số confidence bằng công thức tùy ý.

Đây là điểm do code tạo ra, không phải acoustic evidence hay calibration. Runner không đọc `SEAP_CVD_ENABLED`, không có shadow policy được thực thi. Probe với biến này bằng `false` vẫn đổi transcript.

**Anti sửa:** giữ metadata đúng nguồn/cấp segment, confidence chưa có phải nullable; bỏ các score cộng cố định. Mặc định shadow chỉ lưu proposal, resolved/published transcript không tự thay. Auto-select cần policy/config revision và gate benchmark từng ngôn ngữ. Test cờ off/shadow cùng thiếu metadata; không hardcode ngưỡng mới để làm xanh test cũ.

## P1-02 — Thay nhầm mọi lần xuất hiện và nhận candidate bằng substring

`runner.py:156`: so `c_word in clean_challenger`; `sit` khớp bên trong `situation`. Probe baseline=`seat`, challenger=`situation` → kết quả **sit**, SELECT_ALTERNATIVE, PRECISE_ALIGNED.

`runner.py:175,197–200`: replacement map keyed theo từ thay vì span occurrence. Probe baseline=`mine and mine`, lần đầu challenger=`my`, lần hai timeout → **my and my**, trong khi decision thứ hai ghi NEEDS_REVIEW/selected_text=mine. Text kết quả và audit decision mâu thuẫn.

**Anti sửa:** candidate phải token/sequence match có nguồn word/span trong đúng crop; align crop-local offsets về source. Apply edit theo source span IDs/indices/revision, không theo text toàn bài. Giữ nguyên punctuation/spacing và các vùng không sửa. Tests bắt buộc: lặp từ khác quyết định, substring, candidate nằm ở từ hàng xóm trong crop, punctuation, multiword edits và degraded lần thứ hai.

## P1-03 — Timestamp giả được gắn nhãn precise

`groq_adapter.py:179–201` chia đều duration segment cho từng từ. Probe segment `mine friend` từ 1–3 giây → hai word intervals 1–2 và 2–3, confidence=0.9.

`runner.py:170` coi bất kỳ danh sách words khác rỗng là `has_precise_timing=True`; danh sách đó có thể vừa được suy từ segments. Probe challenger chỉ có segments vẫn dẫn đến **PRECISE_ALIGNED**. Candidate/Decision cũng không lưu offsets hoặc evidence word tương ứng để chứng minh alignment.

**Anti sửa:** bỏ fallback chia đều. Thiếu word timing thì lưu segment/crop bounds với TIMING_UNAVAILABLE/NEEDS_MANUAL_ALIGNMENT; không đánh dấu precise vì list truthy. Validate finite/ordered/bounded times và source mapping. Tests segment-only, missing/end<start/NaN/out-of-bounds, crop padding/offset và candidate không được word alignment hỗ trợ.

## P1-04 — Live/mock mode sai và thiếu nhãn simulation

`groq_adapter.py:41,71–80`: thiếu key tự chuyển offline và trả `mock transcript` mặc định. Probe audio hợp lệ + key trống → **COMPLETED**, resolved=`mock transcript`, không có trường simulation trong result.

`tools/cvd/cli.py:40`: `--mock-fixture` không truyền offline_mode=True. Probe adapter có fixture và synthetic key → offline_mode=False; theo code sẽ vào `_live_transcribe`. Lượt reviewer đã chặn network, không có upload thật. Prompt còn được dùng để phân biệt baseline/challenger fixture, nên baseline có prompt có thể nhận nhầm challenger.

**Anti sửa:** explicit live/replay mode, no-key live báo unavailable/FAILED; không tạo default mock. Replay bắt buộc fixture chỉ định, source hash/mapping và simulation=true xuyên suốt. `--mock-fixture` phải chặn network ngay cả khi process có key. Baseline/challenger dùng explicit request kind, không suy từ prompt. Missing fixture phải fail, không rơi sang live.

## P1-05 — Thiếu contracts/provenance và runtime validation đã giao

`contracts.py`: CVDInput chỉ có utterance/path/language/prompt/glossary/temperature; thiếu tenant, asset/hash/version, transcript/context/policy/model revisions, ASRRun, candidate/source/crop references. Decision không giữ candidate list hoặc source occurrence. Frozen dataclass không bảo đảm validation hoặc bất biến list bên trong.

Probe `CVDWordSpan('bad', -1, -2, 9)` vẫn tạo được. Result REJECTED_AUDIO có sample_rate/channels=0 bị chính schema từ chối (minimum=1); unit schema chỉ thử success. CLI xuất result trực tiếp trong khi schema test dùng wrapper version/cvd_result.

**Anti sửa:** implement contracts v1 đã giao, validation tại ingress/provider boundary và serialization nhất quán cho success/rejected/degraded. Prototype không cần DB migration, nhưng phải mang/kiểm ownership/revision/hash qua trusted boundary hoặc explicit test verifier; không báo tenant-safe khi chỉ có path. Thêm stale response/wrong asset/hash/tenant, candidate provenance, invalid schema/unknown fields tests. Không ghi raw transcript/key/provider error body vào general log.

## P1-06 — Chưa thực thi giới hạn live/budget và preservation

`runner.py:103` gọi challenger cho mọi span, không cap/merge. Probe 10 từ mine → **11 adapter calls** (1 baseline + 10 challenger), vượt cap kế hoạch 1+3. Không có live consent/budget manifest gate, session cap hoặc retry/deadline policy. CLI mặc định có key là có thể upload; lời ghi trong handoff không phải guard thực thi.

`tools/cvd/cli.py:57` mở output mode w không overwrite guard. Nếu output trùng input audio có thể ghi JSON đè raw sau xử lý, làm mất bằng chứng. Đây là finding từ source, reviewer không thực hiện thao tác phá hủy.

**Anti sửa:** live opt-in + consent/budget manifest, cap request/audio seconds, retry tạm thời bounded/Retry-After và timeout tổng. Output phải distinct khỏi raw/fixture, atomic publish có overwrite guard và versioned run artifacts. Tests tất cả chạy offline bằng fake transport.

## P2-07 — QA, language/context và failure handling chưa khớp claim

- `quality.py`/`context.py` chỉ dùng `wave`, handoff/CLI quảng bá WAV/FLAC. Chưa decode FLAC hoặc normalize; 24-bit bị suy thành silence thay vì unsupported. QA chỉ đọc tối đa 10 giây đầu nhưng kết luận cả file; chưa kiểm frame count/truncation, file/memory cap, clipping ratio >2% như ADR.
- `uncertainty.py` chọn EN cho mọi language không chứa vi. Probe language=auto, word sương/confidence=.9 → 0 spans. Cần dùng detected language thật hoặc needs_review, không mặc định EN im lặng.
- `context.py` gọi giới hạn 150 tokens nhưng thực tế split theo khoảng trắng; crop không có max duration và không trả offset metadata. Regex lọc vài chuỗi không chứng minh injection-free; baseline prompt_context đi trực tiếp vào adapter.
- Probe provider word start='bad' → **ValueError thoát runner**, không structured FAILED/DEGRADED. Crop failure và HTTP khác 429 có thể còn pipeline_status=COMPLETED dù decisions cần review. Reconstruct words làm mất baseline punctuation/spacing ngay cả khi không có replacement được phép.

**Anti sửa:** khai báo đúng support matrix hoặc thêm decoder có caps; QA theo phạm vi đo rõ ràng, lỗi decode phân loại đúng. Dùng language policy, tokenizer/budget thực, typed errors/structured status, giữ nguyên baseline khi không apply edits. Test quality warnings, clipped/noisy audio, truncated file, prompt ngoài ASCII, auto-vi và provider malformed/5xx.

## P2-08 — Handoff/ADR và tiêu chí CVD-2 bị thay đổi ngoài assignment

- Handoff nói không interpolate timestamps nhưng code làm; nói strict contracts, protected named entities, shadow flag, provenance đầy đủ nhưng implementation chưa có.
- Capability matrix tự thêm edge acceleration, dynamic vocab, RL/bandit, multi-provider fallback và sub-millisecond alignment; không thuộc kế hoạch đã giao và chưa có bằng chứng.
- Handoff đổi corpus thành 50 pairs en + 50 pairs vi, SNR>=20 dB, accuracy>=85%, tier tối thiểu 30 RPM/30k TPM; lệch protocol free speech 160 đoạn/16 người, split speaker/topic, nhãn heard/intended và gate đã thống nhất. Corpus chỉ tiếng sạch cũng bỏ mất nhóm noisy/ambiguous cần đo.
- Không có căn cứ trong task để buộc user có GDPR/IRB forms cụ thể hoặc mua tier tối thiểu. Giữ consent nghiên cứu/cloud phù hợp và budget manifest; không suy nghĩa vụ pháp lý khi chưa xác định tổ chức/quy định.
- ADR tự ghi Accepted và “high disambiguation accuracy” dù chưa có live corpus. CVD-0 và CVD-1 phải ghi awaiting reviewer approval, accuracy unverified.
- `tests/unit/test_cvd_contracts.py` import jsonschema nhưng không có trong `deploy/requirements.lock` hoặc pyproject hiện đọc. Khai báo test dependency riêng có exact version/venv, không tự đổi production lock. Target Python 3.11 còn cần xác minh.

**Anti sửa:** lập bảng requirement → code → test → evidence; giữ các thay đổi phương án/threshold ở trạng thái proposed nếu muốn đề xuất, không tự thay gate. Sửa toàn bộ claims để khớp actual implementation.

## Evidence và hướng dẫn sửa vòng tiếp theo

- `docs/handoffs/evidence/cvd/astra-review-01-20260915/review.py`: offline reviewer runner/probes, block urllib network.
- `unit_tests.log`: 19 unit PASS trên Python 3.14.5.
- `probes.json`: output thực của các ca no-key, repeated occurrence, substring, fake timing, request count, malformed response, contract, auto-vi và schema failure.
- Lệnh Windows: `python docs/handoffs/evidence/cvd/astra-review-01-20260915/review.py` với UTF-8 output. Chọn thư mục evidence mới khi tái chạy, không ghi đè snapshot reviewer.

Thứ tự giao Anti: (1) mode/shadow/live guard và output preservation; (2) contracts/provenance, candidate alignment/span edits/timing và bỏ fake scores; (3) bounds/errors/language/budget; (4) bổ sung regression tương ứng từng probe, sửa docs/corpus protocol; (5) bàn giao Run 02 với hashes và test dependency manifest. **Không cần audio thật để sửa các lỗi này.**

Sau sửa: chạy offline suites/probes, rồi Python 3.11 khi runtime truy cập được. CVD-2 chỉ mở sau review CVD-0/1 và có dữ liệu/budget hợp lệ. G1.4 giữ quyết định đã duyệt trong scope trước; lượt này không tái kiểm G1.4 hoặc mở G1.5.
