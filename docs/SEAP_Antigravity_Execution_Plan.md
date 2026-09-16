# SEAP — Kế hoạch giao việc cho Antigravity

Ngày 2026-09-08. Leader: Astra; implementer: Antigravity; quyết định nghiệp vụ cuối: chủ đề tài và giảng viên. Trạng thái: kế hoạch giao việc, chưa triển khai và chưa được nghiệm thu.

## Yêu cầu đã trau chuốt

Đóng vai technical lead của SEAP. Dựa trên kiến trúc đã có và mã demo thực tế, xác định khoảng cách tới một demo nghiệp vụ có thể kiểm chứng. Nghiên cứu tài liệu chính thức để chọn bộ công nghệ tối thiểu, đánh giá điều kiện máy hiện tại, và lập kế hoạch triển khai từng đợt cho Antigravity. Mỗi đợt phải nêu phạm vi, dependency, contracts/state machine, lỗi cần xử lý, bằng chứng nghiệm thu và điều kiện chuyển đợt. Chuẩn bị prompt thực thi dùng ngay; không đánh đồng mock với inference thật hoặc tài liệu với tính năng đã chạy.

## 1. Macro — Kết quả cần đạt

Một giảng viên mở bài nói thật, nghe đúng đoạn, chọn minh chứng cho hai tiêu chí, xác nhận/sửa nhận xét, lưu đánh giá, mở lại và xuất báo cáo có revision/provenance. Sinh viên xem đúng bài của mình. Dữ liệu không biến mất khi refresh; job lỗi có trạng thái và khả năng phục hồi xác định.

Hai tiêu chí demo đề xuất: độ trôi chảy và cấu trúc bài nói. Descriptor/thang điểm cần giảng viên xác nhận trước nghiên cứu chính thức. Bản demo dùng rubric thử nghiệm có nhãn, không tuyên bố đã chuẩn hóa. Thời lượng audio thử khởi đầu 1–5 phút; giới hạn upload phải cấu hình rõ.

```mermaid
flowchart LR
  S[Sinh viên] --> I[Ingestion: JWT và upload session]
  S --> O[(Object storage private)]
  I --> P[(PostgreSQL: run + outbox)]
  P --> Q[Dispatcher và RabbitMQ]
  Q --> W[CPU worker và ASR worker độc lập]
  O --> W
  W --> E[Transcript revision và evidence]
  E --> T[Giảng viên: nghe, duyệt, sửa]
  T --> R[Báo cáo versioned]
  R --> S
  P --> L[Retention và hold coordinator]
  L --> O
```

Giữ một repository, các process tách biệt. Không cần hàng chục microservice. CPU worker có thể gọi ASR cloud hoặc GPU worker local theo profile được chọn; không đưa model vào API process.

## 2. Meso — Công nghệ và phân hệ

### Quyết định công nghệ

| Thành phần | Quyết định cho vòng đầu | Mục đích và giới hạn |
|---|---|---|
| Frontend | Giữ HTML/CSS/JS, tách ES modules khi sửa workflow | Tái sử dụng audio/transcript; chưa chuyển React/Next |
| API | FastAPI + Pydantic | Metadata endpoints, validation, OpenAPI; không inference trong BackgroundTasks |
| Persistence | PostgreSQL + SQLAlchemy + Alembic | Transactions, tenant constraints, revisions, outbox, leases; không dùng SQLite thay integration DB |
| Jobs | Celery + RabbitMQ | Worker/process riêng; JSON serializer; DB là nguồn trạng thái, chưa cần Celery result backend |
| Storage | S3-compatible adapter; chọn implementation qua capability test | Pre-sign, multipart/resume, checksum, versioning, CORS, encryption; không mặc định mọi S3-compatible tương đương AWS |
| Audio | FFmpeg/ffprobe + VAD trong worker | Decode chuẩn, duration, timeline; giới hạn tài nguyên decoder |
| ASR | Một adapter chạy thật trước: faster-whisper local hoặc provider cloud hiện có | Chọn sau kiểm tra GPU/credential/data policy; không triển khai cả hai để mở màn |
| Authentication | JWT verifier tương thích issuer của tổ chức | Local fixture issuer chỉ development; không bypass authorization; chưa xây IAM đầy đủ |
| Logging | Structured JSON/structlog và correlation IDs | Run/stage/attempt/error; không log audio, API key, signed URL |
| Tests | pytest, integration trên DB/broker/storage thật; Playwright cho workflow | Mock dùng unit test, không chứng minh độ bền distributed |
| Packaging | Linux containers + Docker Compose hoặc Linux host sẵn có | Dev profile single-node không chứng minh HA; lock dependency/image revisions |
| Reporting | HTML report immutable có revision và trang in | Chưa cần thêm dịch vụ PDF để chứng minh nghiệp vụ |

Python version phải được resolve/lock theo dependency compatibility trên Linux. Không ép worker dùng Python 3.14 của máy chủ chỉ vì đang có sẵn. Không dùng image tag latest để tái lập benchmark.

Không thêm ở giai đoạn này: Redis, Kafka, Kubernetes, service mesh, gRPC, vector database, fine-tune, Moonshine edge, diarization nhiều người, dashboard BI. Chỉ mở lại quyết định khi có workload/metric chứng minh cần thiết. Circuit state ban đầu có thể lưu trong PostgreSQL với cập nhật nguyên tử; không cần Redis chỉ cho chức năng đó.

### Kiểm tra môi trường thực tế ngày lập kế hoạch

- Git command có sẵn nhưng G:/NCKH_SEAP chưa là Git repository.
- Có wsl.exe; chưa xác minh distro, WSL2 hay Linux runtime hoạt động.
- Không tìm thấy docker/nvidia-smi trong PATH; chưa đủ căn cứ nói Docker/GPU không tồn tại.
- Python command trỏ vào pythoncore-3.14; Node có sẵn.
- Chưa xác minh audio thật/credential phù hợp, GPU memory, disk budget hoặc quyền cài phần mềm.

Antigravity kiểm tra read-only trước. Được tạo Git local trong project sau kiểm tra secrets/ignore; không tự tạo remote/push. Cài Docker/WSL, thay thiết lập OS, tải model lớn, mua cloud hay gửi audio thật ra ngoài cần quyền phù hợp; nếu chưa có thì ghi blocker và tiếp tục việc độc lập. Không đọc/đưa secret values vào báo cáo.

### Contracts giữa năm phân hệ

| Phân hệ | Input → Output | Giao thức | Mục tiêu kiểm chứng |
|---|---|---|---|
| Ingestion/normalization | Upload session + object ref → verified asset/QA | REST metadata, event | API trả job, audio không đi qua app API |
| ASR/alignment | Verified asset → transcript + words/source timing | Event + storage | Transcript thuộc đúng audio revision |
| Features/acoustics | Original timeline + words → candidates | Event | Pause >3 s và filler chỉ là gợi ý cần xác minh |
| Rubric/semantic | Rubric snapshot + evidence → proposals/abstention | Event | Không đủ evidence thì không đề xuất điểm chắc chắn |
| Review/reporting | Reviewer decision → revision + report | REST + event | Reload còn dữ liệu, sửa tạo version mới |

Latency API metadata p95 ≤500 ms là mục tiêu đề xuất, đo cùng concurrency và DB/network conditions. Queue wait/compute/end-to-end tách riêng. Ngân sách ASR trong kiến trúc gốc chưa phải SLA và có thể không đạt ở CPU; không sửa số đo cho khớp mục tiêu. Từ đầu ghi size/duration, runtime, warm/cold và engine vào benchmark.

## 3. Micro — Các đợt và cổng nghiệm thu

Mỗi đợt chia task đủ nhỏ để review; timebox 30–60 phút cho một task chỉ là mục tiêu phân rã, không cam kết hoàn thành integration trong một giờ. Task khó tách thành schema/use case/adapter/test. Không giao Antigravity xây toàn bộ platform trong một prompt rồi chỉ kiểm cuối.

### G0 — Khảo sát và demo trung thực

- Read-only inventory; xác minh Git, Linux runtime, dependency/hardware, assets và test availability.
- Sửa mock/live: fixture audio khớp transcript, nhãn simulation rõ, không số liệu giả dưới tên engine thật.
- Snapshot selected file tại thời điểm submit; chặn thay file/record gây lệch kết quả.
- Escape transcript table; dùng đúng MediaRecorder MIME; bỏ credential lưu localStorage, chỉ dùng backend config; xóa riêng key seap_groq_api_key khi migration, không xóa storage khác.
- Thay Engine Ready tĩnh bằng trạng thái có căn cứ; đổi nhãn latency thành provider round-trip khi đúng cách đo; bỏ tuyên bố tuân thủ chưa chứng minh.
- Gate: test audio A/B không ghép sai, transcript markup không thành HTML, simulation có fixture rõ. Báo cáo phần chưa kiểm trên browser; không gọi refactor API hiện tại là kiến trúc cuối.

### G1 — Domain và processing bền vững

- Domain enums/transitions, DTO strict, database migrations và FK theo tenant.
- UploadSession, AudioAsset, PipelineRun, StageExecution, Outbox, Inbox; atomic idempotency với request fingerprint.
- JWT signature/issuer/audience/expiry/algorithm và quyền ownership/reviewer; app DB role không bypass tenant RLS.
- Dispatcher publisher confirm, consumer dedup, lease heartbeat/fencing, retry budget/circuit, DLQ record + replay audit.
- Gate: DB/broker thật chứng minh duplicate event không tạo duplicate result; broker down sau commit không mất job; worker token cũ không commit được.

### G2 — Upload thật và một ASR adapter

- Pre-signed multipart, resume theo parts storage xác nhận; complete tạo VERIFYING trước khi kiểm checksum nặng.
- Worker xác minh object version/checksum, decode/QA rồi normalization; failed upload không chuyển ASR.
- Adapter ASR được chọn có word timestamps hoặc alignment/NEEDS_MANUAL_ALIGNMENT rõ ràng; lưu timeline offsets và model provenance.
- Không silent fallback cloud hoặc mock. Model unavailable là failure/abstain theo policy. Checkpoint ban đầu theo stage: ASR chết thì chạy lại stage; chunk resume chỉ nhận là có khi manifest/checkpoint đã test.
- Gate: một audio thật có consent đi hết luồng, reload thấy job; lỗi upload/decoder/ASR hiển thị rõ; không audio bytes trong app request/broker.

### G3 — Vòng nghiệp vụ SEAP hoàn chỉnh

- Rubric thử nghiệm có hai tiêu chí và revision; reviewer chọn word range/audio span, thêm observation và criterion.
- Accept/reject/override có lý do; evidence/các quyết định lưu DB. Transcript correction tạo revision và invalidates dependencies.
- Finalize chỉ khi đủ criterion, evidence hợp lệ và không stale; optimistic concurrency trả conflict khi hai reviewer sửa cùng version.
- HTML report có immutable snapshot + checksum/provenance. Correction tạo decision/report mới, old report không overwrite. Con trỏ latest đổi sau artifact mới sẵn sàng.
- Gate: reviewer hoàn thành một bài, đóng/mở trang vẫn còn quyết định, report v1/v2 truy xuất độc lập. Đây là mốc demo nghiệp vụ; chưa phải full AI scoring.

### G4 — Gợi ý AI và đo lợi ích

- Acoustic candidates: pause trên waveform, filler ngữ cảnh, tokenizer/rate có tên đơn vị đúng; không ánh xạ metric thẳng thành điểm.
- Semantic adapter output schema-bound có evidence IDs; provider/prompt version; không evidence → abstain. Hai engine cùng transcript không phải hai phép kiểm độc lập.
- Dataset S01–S05 là smoke test; bổ sung gold word/evidence labels; benchmark không tính metric trên mock/failed runs.
- So sánh gold transcript vs ASR transcript để đo error propagation; kiểm F1 event matching một-một và terminology occurrences.
- Pilot gợi ý 3–5 reviewer, 6–10 bài có consent để phát hiện usability; chưa đủ suy rộng chất lượng. Counterbalance thứ tự thủ công/demo; đo thời gian tìm evidence, độ đúng và số lần sửa.
- Gate: có dữ liệu thô, protocol và limitations; không tuyên bố tiết kiệm X% khi chưa đo.

### G5 — Lifecycle và tiêu chuẩn pilot tổ chức

- Hold scope theo artifact/dependency; purge intent/authorization, serialized race hold-vs-purge; ghi partial nếu không thể bảo toàn.
- Lifecycle bao phủ raw, normalized, chunks, transcript, reports, caches và backup policy; không storage lifecycle bypass hold.
- Audit app role chỉ INSERT, revision history; privileged tamper detection dùng checkpoint ngoài DB khi triển khai; không nhận hash chain là chống mọi DBA.
- Encryption/TLS từng hop và key management phải được verify trước dữ liệu tổ chức; local dev thiếu control phải gắn nhãn, chỉ fixture/synthetic phù hợp.
- Gate: hoàn tất 8 fault scenarios dưới đây, restore rehearsal và hướng dẫn vận hành; chưa tuyên bố HA từ Compose một máy.

### State machine được thi công

```mermaid
stateDiagram-v2
  [*] --> UPLOADING
  UPLOADING --> VERIFYING: complete requested
  VERIFYING --> UPLOAD_INVALID: checksum hoặc parts sai
  VERIFYING --> VERIFIED: object version verified
  VERIFIED --> PROCESSING: run và outbox committed
  PROCESSING --> FAILED: hết retry hoặc lỗi permanent
  PROCESSING --> NEEDS_MANUAL_ALIGNMENT: thiếu timing
  PROCESSING --> READY_FOR_REVIEW: transcript hợp lệ
  NEEDS_MANUAL_ALIGNMENT --> READY_FOR_REVIEW: manual timing revision verified
  READY_FOR_REVIEW --> IN_REVIEW
  IN_REVIEW --> FINALIZED: đủ quyết định không stale
  FINALIZED --> IN_REVIEW: correction revision
  FINALIZED --> ARCHIVED
  ARCHIVED --> HOLD_ACTIVE: hold trước purge
  ARCHIVED --> PURGE_PENDING: retention đến hạn
  PURGE_PENDING --> HOLD_ACTIVE: hold được chấp nhận
  PURGE_PENDING --> PURGING: authorize dưới lifecycle lock
  PURGING --> PURGED: đối soát phạm vi xóa
```

Diagram trên là happy/failure overview. Transition table phải bổ sung expiration, retries, hold release, partial purge và quyền actor. Hold là aggregate độc lập có thể áp trước ARCHIVED; không giới hạn legal hold chỉ theo vị trí vẽ. Báo cáo cũ có lifecycle riêng, không bị state submission mới ghi đè.

Stage states: PENDING/RUNNING/RETRY_WAIT/SUCCEEDED/DEAD_LETTERED. Claim có lease_until/fencing_token. Completion atomically kiểm token + input revision, ghi artifact reference + status + outbox. Nếu DB commit rồi ACK mất: replay no-op. Artifact ghi xong nhưng DB chưa commit: orphan, không evidence. Deadline/retry đếm trên DB để worker crash không reset budget.

## 4. Nano — Cấu trúc, hợp đồng và kiểm thử

```text
src/seap/
  domain/                 # state machine, invariants; không framework
  application/ports/      # storage, ASR, repository/UoW, clock, logger
  application/use_cases/  # upload, execute stage, review, publish report
  contracts/              # Pydantic HTTP/events có schema version
  adapters/http/
  adapters/persistence/
  adapters/messaging/
  adapters/storage/
  adapters/asr/
  adapters/acoustic/
  adapters/semantic/
  bootstrap/              # API/worker/dispatcher DI composition
migrations/
tests/unit/
tests/integration/
tests/fault_injection/
tests/e2e/
deploy/
docs/handoffs/
```

Tái sử dụng static UI từ demo, chưa tự di chuyển mọi tài liệu. Không tạo hàng loạt class rỗng. Cấu trúc xuất hiện theo use case thực. Baseline giữ để đối chiếu; chuyển API bằng workflow rõ, không hai backend khác nhau cùng được gọi là production.

Contracts tối thiểu:

- EventEnvelope: event_id, schema_version, tenant_id, run_id, stage, input_revision, artifact_id, trace_id. Không signed URL/secret/audio.
- WordSpan: word_id, transcript_revision, start_ms, end_ms, text, timing_source, confidence nullable; bounds theo asset duration.
- Evidence: source/audio revision, criterion revision, word IDs hoặc audio interval, observation, status, author. Thiếu nội dung dùng coverage, không bịa word.
- ReviewDecision: expected_revision, evidence IDs, action, reason, final_value, actor lấy principal.
- ReportManifest: report/decision/rubric/transcript revisions, model/checkpoint/runtime/config digest, asset checksum/version.

SQL invariant mẫu phải được adapter/test thực thi:

```sql
UNIQUE (tenant_id, run_id, stage_name, input_revision)
```

```sql
UPDATE stage_execution
SET status = 'SUCCEEDED', output_artifact_id = :artifact_id
WHERE id = :stage_id AND tenant_id = :tenant_id
  AND status = 'RUNNING' AND fencing_token = :token
  AND lease_until > CURRENT_TIMESTAMP
RETURNING id;
```

Zero updated rows là mất claim, không success. Cùng transaction với output/outbox. Type hints, explicit domain exceptions, injected adapters, structured logging, timeout theo dependency và redaction bắt buộc. Mẫu use case DI đầy đủ trong SEAP_Production_Architecture.md; không sao chép stub rồi nhận đã triển khai.

### Tám bằng chứng bắt buộc trước pilot tổ chức

| ID | Tình huống | Bằng chứng |
|---|---|---|
| F1 | Complete upload thiếu part/checksum sai | Không có ASR execution, state/reason/resume đúng |
| F2 | Event lặp và key lặp khác payload | Một canonical result; conflict khác payload |
| F3 | Kill worker trước/sau commit, stale worker trở lại | Checkpoint đúng; stale token rejected; không duplicate |
| F4 | Đổi model | Report cũ giữ nguyên manifest/hash, run mới tách biệt |
| F5 | Transcript sai/sửa | Proposal stale/abstain, finalize bị chặn, recompute có version |
| F6 | Tenant A đoán ID tenant B | Deny API/export/storage; RLS và cache key được kiểm |
| F7 | Hold đến khi purge chuẩn bị/chạy | Hold honored hoặc partial được báo trung thực; không false PURGED |
| F8 | Sửa điểm sau phát hành; render v2 lỗi | v1 nguyên vẹn; latest chỉ đổi sau publish v2 thành công |

Evidence format: command, environment/dependency versions, exit code, log/assertion và artifact path. Không có môi trường chạy thì ghi NOT RUN, không PASS. Screenshot chỉ chứng minh UI; DB/broker failure cần integration evidence.

## 5. Điều phối và tối ưu

Astra quyết định scope/acceptance, review diff và bằng chứng. Antigravity triển khai task, test, ghi handoff. User/giảng viên xác nhận rubric và pilot data. Không tự động chuyển gate khi thiếu tiêu chí; có thể tiếp tục task độc lập nhưng không che blockers.

Thứ tự: G0 → G1 → G2 → G3 → G4 → G5. Reviewer UI có thể chuẩn bị song song G2 sau khi contracts chốt, nhưng fixture phải gắn nhãn. Sau G3 đã có demo nghiệp vụ; G4/G5 quyết định độ tin cậy AI và khả năng pilot. Re-estimate effort sau G0/G1; không cam kết ngày giao bằng số agent hoặc số file.

Tối ưu ưu tiên: đo latency/queue/VRAM → load model một lần/process → concurrency theo resource → checkpoint stage → tăng batch nếu đo cho phép. Cache phải gắn tenant + audio hash + model/config revision và retention; chưa thêm cache trước đo. Backend async không đồng nghĩa inference nhanh hơn, mà giữ API phản hồi và job bền vững.

Không có công cụ điều khiển Antigravity trong phiên này. Bộ hồ sơ/prompt được chuẩn bị để người dùng đưa vào Antigravity; không tuyên bố agent kia đã nhận việc hoặc đã chạy.

## Nguồn chính thức kiểm tra ngày 2026-09-08

- [FastAPI Background Tasks](https://fastapi.tiangolo.com/tutorial/background-tasks/): phân biệt tác vụ trong process và heavy computation phù hợp worker ngoài; cơ sở để không dùng BackgroundTasks cho ASR.
- [Celery FAQ](https://docs.celeryq.dev/en/stable/faq.html): Windows không được hỗ trợ chính thức; worker cần Linux profile đã kiểm chứng.
- [RabbitMQ Quorum Queues](https://www.rabbitmq.com/docs/quorum-queues): dead-letter reliability phụ thuộc cấu hình; queue một node không là HA.
- [S3 presigned uploads](https://docs.aws.amazon.com/AmazonS3/latest/userguide/PresignedUrlUploadObject.html): URL upload có thể thay object cùng key; chốt version/checksum là yêu cầu thiết kế.
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper): tham chiếu runtime/GPU dependencies và word timestamps. Đọc requirements đúng revision khi lock; không suy VRAM/tốc độ máy này từ benchmark upstream.

Các lựa chọn stack, gate, quy mô pilot và chỉ tiêu latency là đề xuất của Astra cho SEAP; không phải chứng nhận của các nguồn trên.
