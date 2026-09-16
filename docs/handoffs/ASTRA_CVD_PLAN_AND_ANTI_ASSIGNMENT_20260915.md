# Kế hoạch và giao Anti: Contextual Voice Decision (CVD)

Ngày: 2026-09-15. Astra: thiết kế/review/nghiệm thu. Antigravity: implementer.
Trạng thái: **Kế hoạch triển khai thử nghiệm; chưa có bằng chứng hiệu quả nhận dạng của CVD.**

## 1. Mục tiêu đã thống nhất

Bài nói tự do: tool dùng audio và ngữ cảnh của chính bài nói để chọn từ phù hợp trong các trường hợp dễ nhầm như mine/my, seat/sit, sương/xương. Bước kiểm tra chất lượng nằm trước ASR; quyết định từ nằm trong chuỗi nhận dạng, trước khi xuất transcript dùng cho nghiệp vụ.

Không yêu cầu văn bản mẫu ở runtime. Không đổi bài nói thành bài đọc có đáp án. Quyết định tự động được phép khi đủ bằng chứng và policy đã qua benchmark; trường hợp mơ hồ phải có đường abstain/needs_review. Không thể cam kết khôi phục chính xác ý định trong mọi câu nói.

Tool phục vụ hai mục đích cần giữ riêng:

- **Transcript dễ hiểu theo ngữ cảnh:** phương án máy suy ra, luôn có provenance.
- **Bằng chứng phát âm:** audio gốc và đoạn cần nghe lại. Transcript được sửa không chứng minh người học đã phát âm đúng. MVP không tự chấm điểm âm vị hoặc kết luận lỗi vùng miền.

## 2. Công nghệ đang dùng và điểm hạn chế — xác minh trên disk

| Thành phần | Hiện tại | Hệ quả cho CVD |
|---|---|---|
| `demo_app/app.py:31` | urllib multipart gọi Groq `/openai/v1/audio/transcriptions`, `whisper-large-v3-turbo` | Tái sử dụng provider trước; không đưa model nặng vào API process |
| Cấu hình demo | language=`vi`, response=`verbose_json`; chưa gửi timestamp granularities hoặc prompt | Adapter mới phải có language policy; không gửi bài tiếng Anh với cờ vi |
| Output demo | text, segments, raw_json, thời gian provider | Chưa có candidate decisions, calibrated confidence hoặc phoneme likelihood |
| `src/seap/domain/entities.py` | WordSpan bất biến, transcript revision, bounds, confidence nullable 0..1 | Không nhét avg_logprob âm vào confidence; không giả timing cho từ sửa |
| G1.4 | Đã được Astra duyệt native Linux, 130 unit và 16 integration PASS | Giữ invariant auth/tenant; CVD không thay quyết định gate này |
| G1.5–G1.8 và G2 | Các mục pipeline chính còn chưa hoàn tất | Thử nghiệm CVD độc lập trước; integration bền vững chờ các dependency |
| `audio_testbed/audios/` | Chỉ có `.gitkeep` lúc lập kế hoạch | Chưa có corpus kiểm chứng free speech; không báo WER/độ chính xác giả |

README testbed cũ là các bài đọc mẫu và có đường dẫn cũ; không lấy số từ hoặc “ground truth” trong kịch bản làm nhãn cho một bản ghi chưa nghe. Bộ CVD có manifest riêng, không ghi đè dữ liệu S01–S05.

## 3. Khả năng provider và quyết định kiến trúc

Theo [Groq Speech to Text](https://console.groq.com/docs/speech-to-text), kiểm ngày 2026-09-15: có `whisper-large-v3-turbo` và `whisper-large-v3`; hỗ trợ `verbose_json`, word/segment timestamps, prompt ngữ cảnh tối đa 224 tokens. Word output chỉ mô tả word/start/end; metadata như avg_logprob ở cấp segment. Prompt ASR hướng dẫn ngữ cảnh/phong cách, không phải lệnh chat. Không thấy cam kết N-best, lattice hoặc điểm âm vị từng ứng viên trong tài liệu đã đọc; Anti phải capability-probe thay vì giả lập các trường này.

### Lựa chọn

| Phương án | Lợi ích | Đổi lại | Quyết định |
|---|---|---|---|
| A: Nhận dạng lại có chọn lọc bằng Groq, cùng audio + ngữ cảnh | Tận dụng cloud hiện có, không cần GPU laptop; ASR vẫn nhận audio khi chọn từ | Thêm lượt gọi; không có điểm âm vị; hai lượt Whisper không độc lập | **Chọn cho MVP** |
| B: Local decoder/phonetic scorer + bộ xếp hạng ngữ cảnh | Có thể kiểm soát candidate scoring sâu hơn nếu model hỗ trợ | Cần model phù hợp en/vi, bộ nhãn và benchmark tài nguyên; thêm dependencies | Chỉ đề xuất sau khi A không đạt; chưa tự cài model lớn |

Baseline mặc định `whisper-large-v3-turbo`. Challenger thử `whisper-large-v3` cùng provider; nếu model không khả dụng, đánh dấu unavailable, giữ baseline. Không tự thay provider. So sánh ablation cùng model không prompt/có prompt để đo phần đóng góp của ngữ cảnh, không quy hết cải thiện do đổi model thành hiệu quả của tool.

**MVP chưa thêm text-only LLM.** Ngữ cảnh được đưa vào lần ASR kiểm tra lại; policy chọn giữa output baseline/challenger. Nếu ngữ cảnh vẫn không giúp đạt tiêu chí, Anti trình ADR có exact model/provider/cost/input/output cho phương án B hoặc reranker mới, Astra review trước khi mở rộng. Một LLM đọc transcript đơn thuần không được báo là đã nghe và phân tích nguyên âm/phụ âm.

## 4. Macro — Vị trí trong hệ thống

```mermaid
flowchart LR
    A[Audio gốc + hash/revision] --> Q[Decode và Audio QA]
    Q --> B[Baseline ASR]
    B --> U[Đánh dấu span cần kiểm tra]
    A --> R[ASR kiểm tra lại trên audio crop]
    U --> R
    B --> C[Ngữ cảnh cùng bài nói]
    C --> R
    B --> D[Policy chọn từ hoặc abstain]
    R --> D
    D --> O[Transcript suy ra + decision manifest]
    A --> E[Bằng chứng audio cho người chấm]
    O --> E
```

Không tạo microservice mới. Prototype dạng thư viện + CLI trong repo, feature flag mặc định off/shadow. UI hiện tại và pipeline chấm điểm chưa nhận transcript CVD mặc định. Khi nối G2, chạy trong worker, payload broker chỉ chứa reference/ID.

**Thứ tự:** CVD-0 contracts → CVD-1 offline prototype → CVD-2 live pilot/benchmark → Astra review. Nhánh thử nghiệm này ưu tiên trước công việc G1.5 theo trao đổi hiện tại; không coi nó là đã hoàn thành G1.5. Sau quyết định CVD-2, tiếp tục nền tảng G1.5–G1.8 rồi tích hợp CVD-3 với G2.4–G2.6 và G3.4. Không nối trực tiếp prototype vào hệ thống để bỏ qua idempotency/outbox/fencing.

## 5. Meso — Các module và nhiệm vụ

### Audio QA

- Verify asset hash, format thực/codec, duration, sample rate, channels; decode có timeout và memory/size limits. Phân biệt file hỏng với lời nói phát âm chưa rõ.
- Đo peak/clipping ratio, RMS/near-silence và duration. SNR nếu có chỉ là estimate với phương pháp/version cụ thể; không coi là SNR thật khi không có noise reference.
- Audio raw bất biến. Bản ASR có thể resample 16kHz mono, ghi transform chain; không tự denoise/noise-gate/time-stretch hoặc cắt bỏ im lặng trong MVP. Chọn channel/downmix có policy, tránh mất tiếng do hai kênh triệt nhau.
- CORRUPT/UNDECODABLE → reject với lý do, không gọi ASR. Chất lượng kém → warning/needs_review theo policy. Ngưỡng QA được cấu hình và kiểm chứng trên dev set.

### Baseline và uncertainty detection

- `language_mode = en | vi | auto`; ngôn ngữ do người dùng khai báo hoặc metadata đáng tin cậy, không suy từ tên file. Code-switching là nhóm riêng; nếu chưa được benchmark thì needs_review, không gán độ tin cậy ngang en/vi.
- Lưu nguyên response baseline dưới quyền truy cập của asset. Yêu cầu word+segment timing nếu API thực hỗ trợ; thiếu word timing thì giữ span segment và reason `TIMING_UNAVAILABLE`.
- Candidate span từ tổ hợp: metadata segment bất thường, quality warning, từ thuộc confusion set có version, hoặc bất đồng giữa lượt ASR. Không chỉ dựa low confidence: model có thể tự tin nhưng sai.
- `mine/my`, `seat/sit`, `sương/xương` là seed confusion sets, không phải regex replace toàn cục. Không kỳ vọng danh sách ngắn bao phủ toàn bộ lỗi.

### Ngữ cảnh và nhận dạng lại

- Context MVP chỉ từ baseline cùng asset/revision: câu trước/sau và topic/vocabulary do người dùng khai báo. Không dùng transcript học sinh khác, đáp án, điểm rubric, gold labels hay dữ liệu test để làm prompt.
- Che token/span đang tranh chấp khỏi context; không đưa “từ đúng mong muốn” từ nhãn vào prompt. Chặn vòng lặp lấy transcript đã sửa để tự củng cố quyết định.
- Crop bao quanh span theo câu, có padding và offset mapping; không gửi audio chỉ có một âm nếu mất ngữ cảnh. Cấu hình ban đầu để thử: padding 1 giây mỗi phía, tối đa 20 giây/crop; overflow/edge → merge hoặc needs_review, không cắt giữa từ một cách im lặng.
- Challenger nghe crop và nhận prompt ngữ cảnh ngắn có budget token thực; prompt là dữ liệu, không cho thực thi instruction phát ra trong bài nói. Không dùng prompt để yêu cầu viết lại câu cho “chuẩn”.
- Giới hạn các lượt kiểm tra, merge crop chồng lấn; disagreement được lưu, không biến sự đồng ý của hai Whisper thành hai bằng chứng độc lập.

### Decision policy

Ba quyết định theo span: `KEEP_BASELINE`, `SELECT_ALTERNATIVE`, `NEEDS_REVIEW`.

1. Không có candidate/time bounds hợp lệ hoặc provider lỗi → giữ baseline và ghi needs_review/degraded phù hợp.
2. Chỉ chọn alternative có nguồn từ ASR đã xử lý đúng audio crop, có mapping về span gốc, không chọn từ do rule/context tự bịa ra mà chưa được audio-conditioned ASR đề xuất.
3. Features gồm source/model, disagreement, QA flags, metadata cấp segment, ngôn ngữ và loại edit; không gọi các features này là phonetic confidence.
4. Ban đầu shadow: mọi replacement chỉ là proposal. Sau benchmark mới bật policy auto-select cho từng ngôn ngữ đạt gate. Policy cụ thể và ngưỡng phải được freeze trước held-out test.
5. Cấm tự sửa phủ định, con số, tên riêng, đơn vị, thuật ngữ ngoài glossary trong MVP: needs_review. Không xóa từ đệm, lặp, ngập ngừng để làm bài nói “tốt” hơn.
6. Ambiguous thật → abstain. Baseline=challenger không chứng minh phát âm đúng. Không gán điểm phát âm nếu chưa có acoustic scorer được nghiệm thu riêng.

## 6. Micro — Hợp đồng dữ liệu v1

Anti tạo dataclass/schema có validate rõ ràng; không sửa WordSpan đang dùng để chứa trường suy đoán.

| Object | Các trường bắt buộc |
|---|---|
| CVDInput | schema_version, tenant_id, submission_id, asset_id, asset_version, raw_sha256, duration_ms, language_mode, config_revision |
| ASRRun | run_id, provider, exact_model_id, request/config digest, asset/derived hash, timestamp, language, response_ref, simulation flag, latency_ms |
| Candidate | candidate_id, text, source_run_id, source_kind, crop_id, segment_ref, start_ms/end_ms hoặc timing_unavailable, acoustic_score=null nếu không có |
| Decision | decision_id, source_transcript_revision, source_span_ids, baseline_text, candidate_ids, selected_candidate_id nullable, action, reason_codes, context_ref/hash, policy_revision, timing_status |
| CVDResult | baseline_transcript_ref, contextual_transcript_ref, decisions_ref, quality_report_ref, provenance_manifest, stage_status, warnings |

`baseline_transcript` là bản ASR gốc, **không gọi là ground truth phát âm**. `contextual_transcript` là bản máy suy ra riêng. Chưa có calibration thì `calibrated_confidence=null`; không dùng số tự tin LLM hoặc exp(avg_logprob) làm xác suất đúng từng từ.

Candidate nhiều-từ/một-từ hoặc đổi tokenizer: tạo revision và span mapping mới. Timing kế thừa chỉ là interval segment/crop có nhãn; không tạo word timestamps giả từ phép chia đều. Khi thiếu alignment, nối trạng thái `NEEDS_MANUAL_ALIGNMENT` theo contract hiện có ở G2; không ép candidate không timing vào WordSpan.

Mọi edit phải truy được: audio/hash → crop offset → ASR run → baseline revision → context → candidate → policy → result revision. Review accept/reject/override tạo revision khác, không overwrite baseline. Điểm/annotation phụ thuộc transcript cũ phải invalidated khi tích hợp G3.4.

## 7. Nano — Invariants và failure handling

- Tenant/resource authorization lấy từ G1.4 ở application boundary; không tin tenant_id client. Context/candidate của asset hoặc tenant khác bị từ chối.
- Fingerprint prototype: tenant + asset version/hash + baseline digest + language + context/config/model/policy revisions. Cùng input/config có thể reuse artifact đã hoàn tất; không hứa provider determinism. Tích hợp distributed idempotency theo G1.5 sau.
- Response cũ về sau khi đổi audio/revision bị loại; partial result không publish thành complete. Worker retry không overwrite evidence của attempt trước.
- Prototype state riêng: PENDING → RUNNING → COMPLETED | DEGRADED | FAILED. Không thêm trạng thái submission toàn hệ thống ở vòng này.
- Baseline lỗi → FAILED. Challenger timeout/429/5xx/schema invalid → DEGRADED và baseline còn nguyên; không mock fallback. Nếu thiếu key, live NOT RUN; replay fixture gắn `simulation=true`.
- Gọi provider cần consent hợp lệ của từng audio và budget trong manifest. Default live off. Cấu hình pilot tối đa 2 request đang chạy (mặc định concurrency=1), 1 baseline + tối đa 3 challenger crops/bài; tối đa 1 retry cho lỗi tạm thời, tôn trọng Retry-After và wall-time cap. Cap là tham số thử nghiệm, không SLA.
- Session budget số request/audio seconds bắt buộc trước live; ước tính chi phí theo tariff kiểm lại lúc chạy. Không tự mua dịch vụ hay đổi provider. Không gọi cloud trên audio chưa có consent/manifest.
- Telemetry chỉ IDs/hash/status/timing/request counts; raw audio, transcript, context prompt không vào general log. Artifact content có access/retention theo asset; tmp crops được dọn đúng run-owned path, không xóa raw.
- Không thêm diarization, Redis, CMS, neural denoiser hoặc phoneme model chỉ vì skill có đề cập. CVD v1 ưu tiên một người nói; overlapping speakers là warning/needs_review.

## 8. Corpus và phép thử — không có văn bản mẫu ở runtime

### Hai loại nhãn, không nhập nhằng

1. **Heard/verbatim:** hai người nghe độc lập chép những gì nghe được, giữ từ đệm/lặp; bất đồng được adjudicate hoặc gắn ambiguous.
2. **Intended meaning:** hỏi người nói xác nhận sau thu khi có thể; lưu riêng, không sửa nhãn heard. Nếu không xác nhận được, unknown. Người đánh giá không nhìn output CVD trước khi gán nhãn.

Các câu có context mạnh nhưng audio thể hiện từ khác là nhóm bắt buộc: kiểm tool có ép lời nói theo nghĩa “hợp lý” không. Với sương/xương, ghi nhận accent/dialect và ambiguity, không tự quy thành phát âm sai.

### Quy mô pilot đề xuất, chưa có dữ liệu

- 160 đoạn, 16 người nói, 80 en + 80 vi; đoạn 10–30 giây từ trả lời câu hỏi mở, không đọc đáp án. Mỗi ngôn ngữ có 8 người, chia 4 dev / 4 held-out, không trùng người giữa hai split. Split cả prompt topic/template để tránh lộ câu.
- Mỗi ngôn ngữ có clean, noisy, confusion-pair, ambiguity, negative control (đã nói đúng), rare term/numbers/negation. Nhãn nhóm có thể giao nhau; báo exact counts.
- Có thể làm feasibility 12–20 đoạn trước nhưng không dùng để tuyên bố gate auto-select PASS. TTS/âm biến đổi dùng test plumbing/stress riêng, không thay cho bản ghi thật.
- Lưu ở `audio_testbed/cvd/` với consent refs, speaker pseudonyms, split, language/accent self-report, audio hash, annotations version và annotator IDs. Giữ nhãn held-out tách khỏi runtime prompt/context builder.

### Baselines và metrics

- B0: baseline Turbo một pass. B1: challenger cùng crop không context. B2: cùng model/crop có context. B3: CVD chọn lọc. Cùng corpus, language config và preprocessing; lưu actual API counts để so cost công bằng.
- Heard WER/CER và filler retention tính trên heard labels; chuẩn token hóa versioned, tiếng Việt báo CER và whitespace-token WER với định nghĩa rõ. Không trộn điểm en/vi thành một con số che regression.
- Intended-choice accuracy chỉ tính các span có nhãn intended xác nhận; trường hợp unknown báo riêng. Không dùng intended transcript làm ground truth WER heard.
- Replacement precision, harmful replacement count, confusion-span recall, abstention rate/coverage, missing-candidate rate. Báo mẫu số kể cả failed/degraded, không loại ca khó để làm đẹp số.
- Đo p50/p95 latency (decode, ASR, challenger, total), số request, billed duration nếu có, RAM/CPU/RTF trên laptop/WSL. Không lấy speed factor hãng công bố làm số đo của máy.

## 9. PASS/FAIL cho từng vòng

Các ngưỡng số dưới đây là **mục tiêu nghiệm thu pilot do Astra đề xuất**, không phải kết quả đạt sẵn hoặc bảo đảm sản phẩm.

| Gate | PASS |
|---|---|
| CVD-0 contracts | Schema/ADR, capability matrix, sample outputs hợp lệ cho keep/select/review, corpus protocol; không có fake phoneme/probability |
| CVD-1 kỹ thuật | Unit/contract/replay PASS; bad audio, wrong tenant/asset, stale response, timestamps, retry cap, prompt injection, no-key, provider malformed/timeout, no overwrite đều có tests; simulation rõ |
| CVD-2 live plumbing | Bản ghi có consent chạy thật tới result/decision/crop; model provenance đủ, âm nghe lại đúng; required live checks 0 skip |
| CVD-2 auto-select từng ngôn ngữ | >=30 automatic replacement decisions trên held-out; replacement precision >=95%; 0 automatic edit nhóm protected; heard WER không tăng so B0 và intended-choice accuracy trên nhãn xác nhận cải thiện; báo CI 95% và abstention/coverage |
| CVD-3 integration sau dependencies | Flag off tương đương baseline; flag on đúng ownership/revision/idempotency; retry/fencing/stale result đã test PG/broker thật 0 skip; G1.4 regression vẫn PASS |

Replacement được tính đúng khi không làm sai nhãn heard rõ ràng và đáp ứng nhãn intended nếu có; ambiguous chỉ chấp nhận trong tập phương án annotators cho phép. Mâu thuẫn heard/intended phải review, không tính context thắng là cải thiện nghe đúng.

Không đủ 30 replacements/language hoặc CI quá rộng: kết luận insufficient evidence, giữ shadow/needs_review; không ép sửa thêm để đủ mẫu. Nếu WER giảm nhưng harmful edits tăng hoặc tool chỉ abstain toàn bộ: chưa đạt auto-select. Cỡ mẫu pilot chỉ cho kết luận pilot; không suy thành độ chính xác toàn dân số.

## 10. Giao việc cụ thể cho Antigravity

Anti là implementer, không tự sửa kết luận APPROVED của G1.4. Giữ mọi thay đổi người khác trên disk.

| Task | Ownership đề xuất | Deliverable |
|---|---|---|
| CVD-0 | `docs/cvd/`, `docs/handoffs/CVD.md` | ADR phương án A/B, JSON contracts/examples, capability matrix có nguồn, data/budget protocol |
| CVD-1a | `src/seap/voice/contracts.py`, `quality.py`, `policy.py`, `context.py` | Logic thuần, invariants, decisions và transform provenance |
| CVD-1b | `src/seap/voice/groq_adapter.py`, `runner.py`, `tools/cvd/` | Adapter/CLI độc lập, flag shadow, input/output manifest; chưa nối demo route |
| CVD-1c | `tests/unit/test_cvd_*.py`, `tests/integration/test_cvd_*.py` | Offline contract tests + live opt-in thực; không sửa/xóa env, không gọi cloud trong unit |
| CVD-2 | `audio_testbed/cvd/`, `docs/handoffs/evidence/cvd/<run-id>/` | Corpus manifest, annotation agreement, ablations, metrics JSON/CSV, nghe lại crops, latency/cost/RAM |
| CVD-3, chưa mở | application port/worker G2, G3 revisions | Plan integration sau khi dependencies và CVD benchmark được duyệt |

Tên file là đích đề xuất, Anti điều chỉnh nhỏ theo conventions nhưng phải báo mapping. Không sửa `deploy/requirements.lock` hoặc thêm dependency nặng mà chưa ghi exact version, lý do, footprint; venv nghiên cứu riêng nếu cần thử. Không đổi enum/state/migration G1 chỉ để prototype chạy.

### Lệnh giao việc có thể chuyển nguyên văn

> Anti đọc `AGENTS.md`, review G1.4 Run 05 và kế hoạch này. Thực hiện CVD-0 rồi CVD-1: prototype chọn từ theo audio + ngữ cảnh cho free speech en/vi, ưu tiên Groq hiện có, mode shadow, baseline bất biến. Bàn giao ADR, contracts, code, tests và manifest evidence mới vào `docs/handoffs/CVD.md`. Nếu đã có audio consent + budget manifest, chạy feasibility CVD-2 theo caps; nếu chưa có thì hoàn tất offline và liệt kê chính xác dữ liệu còn thiếu, không báo live PASS. Không mở G1.5 hoặc CVD-3 trong assignment này, không sửa scoring, không mock kết quả thật, không ghi đè evidence cũ, không commit/push. Astra review trước auto-select hoặc tích hợp chính.

## 11. Trạng thái sau khi lập kế hoạch

- Đã kiểm source/provider docs và tạo handoff; chưa viết tool, chưa cài model, chưa gọi ASR cloud, chưa thu audio hoặc chạy benchmark CVD.
- Không cần chặn công việc contracts/offline vì chưa có corpus. Anti chuẩn bị manifest và hướng dẫn thu để người dùng có thể bổ sung sau.
- Handoff giữ các quyết định của hai skill: timestamps/provenance, audio QA, confidence không đồng nghĩa accuracy; module nhỏ, so trade-off, dependency direction. Không áp các target WER/latency chung của skill làm kết quả SEAP.

Nguồn repo: `demo_app/app.py`, `src/seap/domain/entities.py`, `docs/SEAP_Antigravity_Execution_Plan.md` (G2/G3/G4), `ai/memory-bank/tasks/seap-tasklist.md`, `docs/handoffs/ASTRA_G14_RUN05_REVIEW_20260915.md`.
