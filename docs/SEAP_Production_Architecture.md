# SEAP — Kiến trúc triển khai và kế hoạch kiểm chứng

Ngày: 2026-09-07. Trạng thái: đề xuất kỹ thuật để triển khai; chưa phải hệ thống đã vận hành hay SLA cam kết.

## 0. Căn cứ và quyết định phạm vi

Đối chiếu `demo_app/app.py`, `demo_app/static/app.js`, `audio_testbed/run_benchmark.py` và hồ sơ dự án. Bước tiếp theo là xây lát cắt upload → job bền vững → worker → trạng thái kết quả, trước khi mở rộng chấm rubric.

| Hiện trạng đã kiểm tra | Hệ quả | Yêu cầu đích |
|---|---|---|
| Python ThreadingHTTPServer gọi ASR đồng bộ trong request thread | Request bị giữ tới khi provider trả về; chưa có worker độc lập | API chỉ nhận metadata; inference trong process worker |
| Audio multipart đi qua API; toàn bộ body được đọc vào RAM | Tăng RAM theo kích thước và số request | Upload thẳng object storage, kiểm tra và chốt object version |
| API key được lưu localStorage; API nhận key từ client | Secret dài hạn nằm trong browser | Credential provider thuộc backend secret store |
| Local benchmark yêu cầu word timestamps nhưng chỉ lưu segment | Mất căn cứ định vị từ | Lưu words và ánh xạ về timeline audio gốc |
| Không có engine thì trả MOCK_AWAITING_ENGINE rồi vẫn tính metrics | Kết quả thực nghiệm không hợp lệ | Engine unavailable là trạng thái lỗi, loại khỏi metrics |
| calculate_f1 tồn tại nhưng pipeline chưa dùng; expected_terms chưa được đo | Chưa có F1-fillers/pauses và accuracy thuật ngữ như tài liệu mô tả | Event matching với gold labels, xuất metrics có denominator |
| Regex nhận tất cả “thì”, “là”, “dạ” là filler | Dương tính giả và đếm chồng cụm từ | Annotation theo ngữ cảnh, matching không chồng |
| Đường dẫn testbed cố định trên ổ C | Không portable trong workspace G | Config đường dẫn tương đối hoặc injected settings |

Đính chính: các đoạn tiếng Việt trong backend và frontend đọc bằng UTF-8 hợp lệ. Không có căn cứ để sửa hàng loạt encoding. PDF Moonshine chưa đọc được lớp chữ; không coi tài liệu đó đã được phân tích đầy đủ.

ADR-001 — đề xuất: một repository với domain/application dùng chung, API, dispatcher, CPU worker và GPU worker là các deployment/process độc lập. Domain không import HTTP, Celery, ORM hoặc SDK ASR.

ADR-002 — so sánh broker:

| Phương án | Lợi ích | Chi phí/ràng buộc |
|---|---|---|
| Celery + RabbitMQ, PostgreSQL outbox | Queue cho tác vụ; tách workload; cấu hình dead-letter rõ | Vận hành RabbitMQ; cần xác minh confirm, persistence và topology |
| Celery + Redis, PostgreSQL outbox | Ít thành phần nếu đã dùng Redis | Phải thiết kế DLQ ứng dụng và visibility/redelivery cẩn thận |

Chọn hướng RabbitMQ cho bản thiết kế; Redis tùy chọn cho cache/circuit state, không làm nguồn sự thật trạng thái job. Kafka chỉ xem xét khi có nhu cầu event replay/stream thực tế. Không mặc định chạy tất cả công nghệ cùng lúc.

## 1. MACRO — Actor và vòng đời dữ liệu

```mermaid
flowchart LR
  SV[Sinh viên] -->|JWT + metadata| API[Ingestion API]
  API -->|URL upload có thời hạn| SV
  SV -->|Multipart upload trực tiếp| OBJ[(Kho audio private)]
  SV -->|Complete upload| API
  API -->|Transaction: submission + outbox| DB[(PostgreSQL)]
  DB --> DISP[Outbox dispatcher]
  DISP --> Q[Message broker]
  Q --> CPU[CPU worker: QA và normalization]
  CPU -->|Event + artifact reference| Q
  Q --> GPU[Cluster GPU worker: ASR và alignment]
  OBJ --> CPU
  OBJ --> GPU
  GPU --> EV[Feature và semantic workers]
  EV -->|Evidence + proposals| DB
  GV[Giảng viên] --> REVIEW[Reviewer API và workspace]
  DB --> REVIEW
  REVIEW -->|Decision + append-only audit| DB
  DB --> REPORT[Báo cáo có phiên bản]
  REPORT --> SV
  REPORT --> GV
  DB --> RET[Retention worker]
  RET -->|Xóa theo policy và legal hold| OBJ
```

REST cho metadata và human workflow; event cho công việc dài. Event chỉ chứa ID, version, correlation và artifact reference, không chứa audio, transcript đầy đủ, secret hay pre-signed URL. Worker nhận quyền storage bằng workload identity. gRPC chưa cần cho lát cắt đầu tiên; chỉ thêm khi tách model server có nhu cầu đo được.

Boundary: tenant lấy từ principal đã xác thực, đối chiếu quyền trên mọi resource. JWT phải kiểm tra chữ ký, algorithm allowlist, issuer, audience, expiration và trạng thái quyền hiện hành. Không tin tenant_id do client gửi. Signed URL là bearer credential: hạn ngắn, đúng object/method; không ghi URL vào log.

AES-256 at rest với quản lý/luân chuyển key cho storage, database, backup; TLS 1.3 là yêu cầu triển khai cần kiểm tra từng hop, gồm broker và kết nối dịch vụ. Pre-signed URL tự nó không chứng minh đáp ứng các yêu cầu này.

## 2. MESO — Năm phân hệ

Các con số sau là ngân sách SLO đề xuất, chưa đo. Điều kiện thử: audio 5 phút, worker warm, một job/GPU, không tính thời gian upload của người dùng. GPU SKU, precision, batch, network và phiên bản model phải được ghi khi benchmark. Không công bố SLA trước capacity test.
 
| Phân hệ | Input → Output | Giao tiếp | Ngân sách p95 đề xuất |
|---|---|---|---|
| Ingestion & normalization | Metadata/object version → verified normalized asset + QA | REST rồi event | API metadata ≤500 ms; CPU ≤30 s |
| ASR & alignment | Normalized asset → transcript revision + word spans | Event + storage | ≤90 s xử lý; queue wait đo riêng |
| Features & acoustics | Audio + words → filler/pause/rate evidence | Event | ≤15 s |
| Dual-engine rubric | Evidence + outline + rubric version → proposals/abstention | Event | ≤30 s |
| Human review, audit, reporting | Decisions → final revision + report | REST + event | Read/write metadata ≤500 ms; report ≤10 s |

Ngân sách queue toàn pipeline đề xuất ≤30 s; đường critical path phải đo trực tiếp, không cộng các p95 rồi gọi đó là p95 end-to-end. Tách cold-start, provider timeout và lỗi khỏi latency thành công; báo cáo success rate cùng latency.

## 3. MICRO — Bước xử lý, state machine và contracts

### 3.1 Ingestion và chuẩn hóa

1. Kiểm tra principal, quyền nộp bài, consent version, quota và rubric snapshot.
2. Tạo upload session với object key do server sinh, expected bytes và checksum. Idempotency unique theo tenant + operation + key; cùng key khác payload trả conflict.
3. Client upload multipart trực tiếp; API lưu upload_id và danh sách part đã được storage xác nhận để resume. Refresh URL chỉ cho session còn hiệu lực và thuộc principal.
4. Complete: xác minh parts, kích thước, checksum thực, object version và ownership. ETag không được mặc định là SHA-256. Ràng buộc object đã chốt với version bất biến, vì URL upload còn hạn có thể được dùng lại.
5. Transaction ghi verified asset, submission và outbox event; trả 202 + job_id + status_url. Dispatcher publish rồi đánh dấu delivered sau broker confirm. Crash giữa hai bước có thể tạo duplicate, consumer phải chịu được.
6. CPU worker decode trong sandbox giới hạn CPU/RAM/thời gian; kiểm tra container thực, duration, clipping, silence ratio. Ước lượng SNR phải ghi phương pháp và uncertainty.
7. Tạo WAV mono 16 kHz cho ASR; giữ bản gốc và đặc trưng âm học trước xử lý. Không khử nhiễu/cắt silence làm mất căn cứ pause. Artifact có checksum, transform version và source mapping.

### 3.2 ASR và alignment

1. Claim stage bằng lease và fencing token; tải đúng asset version; kiểm tra checksum.
2. Chọn model qua capability contract: language, word timing, precision, revision và runtime. Whisper Turbo là ứng viên baseline; Moonshine chưa được chọn làm fallback tiếng Việt trước kiểm chứng khả năng.
3. Model load một lần mỗi worker process. Admission theo VRAM; không nhân bản GPU model theo số HTTP request.
4. VAD tạo speech intervals trên timeline gốc. Chunk manifest lưu offset và overlap; inference giữ disfluency theo cấu hình đã version.
5. Thu words; nếu provider chỉ có segments thì alignment là stage bắt buộc hoặc gắn NEEDS_MANUAL_ALIGNMENT. Không nội suy timing rồi coi là đo thực.
6. Hợp nhất overlap, trả timestamp về audio gốc, kiểm tra monotonicity trong từng speaker track và giới hạn duration. Forced alignment không chứng minh transcript đúng.
7. Ghi transcript revision; không ghi đè revision cũ khi đổi engine hoặc giảng viên sửa text.

### 3.3 Feature extraction

1. Pauses lấy từ waveform/VAD nguyên timeline; lọc silence đầu/cuối theo policy. Ngưỡng khởi đầu >3.0 s, strict greater-than, ghi version. Không suy ra toàn bộ pause từ khe giữa ASR segments.
2. Filler candidates bằng lexicon longest-match; classifier/ngữ cảnh phân biệt filler với từ có chức năng cú pháp. Lưu start/end, word IDs, label và uncertainty; cho phép abstain.
3. WPM = lexical token count / elapsed minutes; ghi tokenizer revision. Báo riêng articulation rate chia speech time. Đếm whitespace tiếng Việt phải gắn nhãn syllable-like units/min, không trộn vào WPM lexical.
4. Khoảng khởi đầu 120–150, cảnh báo >180 hoặc <90 chỉ áp cho định nghĩa token đã chọn và cần hiệu chỉnh với chuyên gia.
5. Terminology: exact/alias matching rồi semantic candidate retrieval; embedding similarity không đủ kết luận phát âm/thuật ngữ đúng. Lưu expected term, observed span và decision.

### 3.4 Dual-engine rubric

1. Engine định lượng nhận acoustic/lexical features; engine semantic nhận transcript, outline và rubric snapshot.
2. Outline, transcript và tài liệu tham chiếu là dữ liệu không tin cậy; không cho văn bản bên trong đổi system rules hay gọi tool. Output semantic phải qua schema validation.
3. Mỗi proposal liên kết criterion, evidence IDs, transcript/model/prompt/rubric revisions; kiểm tra evidence thuộc đúng submission/tenant và thời gian có thật.
4. Evidence âm học neo audio interval; evidence ngôn ngữ neo word IDs. Tiêu chí thiếu nội dung cần coverage evidence và phạm vi đã kiểm tra; không bịa word span cho thứ không xuất hiện.
5. Đối chiếu hai engine; thiếu căn cứ, độ tin cậy thấp hoặc bất đồng lớn → abstention + manual review. Confidence ASR không coi là confidence điểm số.
6. Kiểm tra thang điểm, trọng số và policy thiếu tiêu chí. Không tự gán điểm 0 khi worker lỗi; chưa có đủ quyết định thì chưa finalize.

### 3.5 Review, audit và reporting

1. Reviewer đọc revision cố định, nghe audio qua signed GET URL sau authorization.
2. Accept/override/reject cần evidence reference và lý do; sửa text tạo transcript revision mới, đánh dấu proposals phụ thuộc đã stale.
3. Optimistic concurrency bằng expected_revision: xung đột hai reviewer trả 409, không last-write-wins im lặng.
4. Transaction ghi decision revision + audit + outbox. Actor lấy từ token, không từ request body.
5. Finalize khi đủ criterion và mọi evidence dependency còn hợp lệ. Report tham chiếu final revision; phúc khảo tạo revision mới và giữ lịch sử.
6. Audit writer chỉ INSERT; reader riêng; cấm UPDATE/DELETE đối với app role. Hash chain với checkpoint ký bên ngoài hỗ trợ phát hiện chỉnh sửa đặc quyền; append-only bằng quyền DB không bảo đảm chống DBA.
7. Retention xử lý cả raw/normalized audio, chunks, transcript, cache, replicas và backup theo policy. Audit giảm dữ liệu cá nhân, lưu references thay vì toàn bộ transcript. Legal hold chặn purge; chỉ đánh dấu PURGED khi đối soát xong phạm vi policy.

### 3.6 State machines

```mermaid
stateDiagram-v2
  [*] --> DRAFT
  DRAFT --> UPLOADING: tạo upload session
  UPLOADING --> UPLOAD_EXPIRED: hết hạn
  UPLOADING --> VERIFIED: complete và checksum hợp lệ
  VERIFIED --> PROCESSING: transaction tạo run
  PROCESSING --> QA_REJECTED: audio không hợp lệ
  PROCESSING --> NEEDS_MANUAL_REVIEW: alignment hoặc evidence không đủ
  PROCESSING --> FAILED: lỗi vĩnh viễn hoặc hết retry
  PROCESSING --> READY_FOR_REVIEW: mọi stage cần thiết thành công
  NEEDS_MANUAL_REVIEW --> IN_REVIEW: reviewer nhận xử lý
  READY_FOR_REVIEW --> IN_REVIEW: reviewer claim
  IN_REVIEW --> FINALIZED: đủ quyết định và version hợp lệ
  FINALIZED --> APPEAL_SUBMITTED: yêu cầu phúc khảo hợp lệ
  APPEAL_SUBMITTED --> IN_REVIEW: phân công lại và tạo revision
  FINALIZED --> ARCHIVED: kết thúc kỳ phúc khảo
  ARCHIVED --> PURGE_PENDING: retention đến hạn và không hold
  PURGE_PENDING --> PURGED: xác nhận xử lý đủ artifacts
```

Stage state riêng: `PENDING → RUNNING → SUCCEEDED`; `RUNNING → RETRY_WAIT → RUNNING`; lỗi permanent/hết budget → `DEAD_LETTERED`. Stage gồm VERIFY, NORMALIZE, ASR, ALIGN, FEATURES, SEMANTIC, PROPOSALS, REPORT. DAG cho acoustic và ASR chạy song song sau normalization; PROPOSALS chỉ chạy khi dependencies thành công. REPORT sau FINALIZED.

Transient network/429/5xx: exponential backoff + jitter, tối đa 3 lần retry và tổng deadline theo stage. Tôn trọng Retry-After. Invalid codec/schema/quyền: không retry tự động. GPU OOM: một lần giảm batch trong profile cho phép; lỗi tiếp theo chuyển failure. Circuit breaker theo provider/model, đề xuất mở sau 5 lỗi transient liên tiếp, cooldown 30 s rồi một half-open probe; không giữ worker ngủ chờ. Các số này là cấu hình khởi đầu.

DLQ ứng dụng lưu event reference, stage, error code, attempt history, không secret/audio. Retry cạn ghi failure + DLQ outbox trong transaction; queue dead-letter của broker là lớp bổ sung, không giả định Celery tự đưa mọi task exception vào DLQ. Replay cần quyền operator, lý do, run revision mới và audit.

Lease heartbeat ngắn hơn lease TTL; watchdog reclaim lease hết hạn với fencing token tăng. Completion chỉ commit khi token và input revisions còn đúng. ACK sau commit. Crash sau commit trước ACK được redeliver nhưng không tạo kết quả thứ hai. Artifact ghi trước DB dùng key theo attempt; object mồ côi được garbage collector dọn theo grace period.

### 3.7 Data contracts và invariants

Mọi table nghiệp vụ có tenant_id, ID và created_at; FK dùng tenant cùng resource ID để chống liên kết chéo tenant. Thời gian UTC; span audio dùng integer milliseconds. Schema event version độc lập model version.

| Contract/table | Trường bắt buộc ngoài tenant/id | Invariant |
|---|---|---|
| UploadSession | submission_id, upload_id, object_key, expected_bytes, expires_at | Key server sinh; completed version cố định |
| AudioAsset | object_key, object_version, sha256, byte_size, duration_ms, transform_revision, source_asset_id | Verified trước khi worker dùng |
| PipelineRun | submission_id, input_revision, config_hash, rubric_revision, status | Snapshot không thay đổi giữa run |
| StageExecution | run_id, stage, idempotency_key, status, attempts, lease_until, fencing_token | Unique tenant/run/stage/key |
| EventEnvelope | event_id, event_type, schema_version, occurred_at, run_id, trace_id, input_artifact_id | Không audio hoặc credentials |
| TranscriptRevision | asset_id, model_revision, runtime_revision, language, tokenizer_revision, words | Không sửa tại chỗ |
| WordSpan | transcript_revision, word_id, speaker_id, text, start_ms, end_ms, timing_source, confidence | 0 ≤ start < end ≤ asset duration; confidence nullable |
| Evidence | run_id, criterion_id, source_revision, word_ids, audio_span, method_revision, status | Word/audio neo vào đúng nguồn; thiếu nội dung dùng coverage |
| ScoreProposal | criterion_id, rubric_revision, evidence_ids, value, rationale, model_revision | Thang điểm hợp lệ; abstain có value null |
| ReviewDecision | proposal_id, reviewer_id, expected_revision, action, reason, final_value | Override có lý do và evidence |
| AuditEvent | actor_id, resource_id, action, previous_revision, new_revision, trace_id, chain_hash | Append-only; actor từ principal |
| Outbox/Inbox | event_id, payload_version, published_at / consumed_at | Inbox unique consumer + event_id; commit cùng effect |

## 4. NANO — Cấu trúc thi công, code boundary và nghiệm thu

```text
seap/
  pyproject.toml
  src/seap/
    domain/                 # entities, policies, state transitions; Python thuần
    application/
      ports/                # storage, unit of work, ASR, clock, logger
      use_cases/            # initiate/complete upload, execute stage, review
    contracts/              # HTTP DTO và event schemas có version
    adapters/
      http/                 # JWT/RBAC, DTO translation, metadata endpoints
      persistence/          # repositories, outbox, lease/fencing, RLS
      messaging/            # Celery delivery, dispatcher, DLQ publisher
      storage/              # pre-sign, multipart, object verification
      asr/                  # Whisper, alignment, capability registry
      acoustic/             # VAD, fillers, rate, terminology
      semantic/             # schema-bound assessment
    bootstrap/              # dependency injection riêng API/CPU/GPU/dispatcher
  migrations/
  deploy/                   # image builds, TLS, broker policy, worker resource limits
  tests/{unit,contract,integration,fault_injection}/
  benchmarks/               # fixtures có consent và manifest đã version
```

Đây là cấu trúc đích, chưa tạo các service rỗng để coi là triển khai. Ví dụ dưới là boundary typed của use case complete upload; adapter DB/storage thực và integration tests vẫn bắt buộc trước production. `complete_once` phải làm transaction idempotency + asset + job + outbox; không được triển khai bằng check-then-insert ngoài transaction.

```python
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID


class UploadNotReady(Exception):
    pass


class ObjectVerificationFailed(Exception):
    pass


class IdempotencyConflict(Exception):
    pass


@dataclass(frozen=True)
class CompleteUpload:
    tenant_id: UUID  # Injected từ principal đã được authorize.
    upload_session_id: UUID
    idempotency_key: str


@dataclass(frozen=True)
class VerifiedObject:
    asset_id: UUID
    object_version: str
    sha256: str


class StorageVerifier(Protocol):
    async def verify_completed_session(
        self, tenant_id: UUID, session_id: UUID
    ) -> VerifiedObject: ...


class SubmissionCommitter(Protocol):
    async def complete_once(
        self, command: CompleteUpload, asset: VerifiedObject
    ) -> UUID:
        """Recheck session/version; atomically commit asset/job/outbox.

        Same key + same verified session returns existing job ID.
        Same key + changed input raises IdempotencyConflict.
        """
        ...


class EventLogger(Protocol):
    def info(self, event: str, **fields: str) -> None: ...
    def warning(self, event: str, **fields: str) -> None: ...


@dataclass
class CompleteUploadHandler:
    storage: StorageVerifier
    committer: SubmissionCommitter
    log: EventLogger  # Adapter JSON/structlog, redaction trong bootstrap.

    async def execute(self, command: CompleteUpload) -> UUID:
        try:
            asset = await self.storage.verify_completed_session(
                command.tenant_id, command.upload_session_id
            )
            job_id = await self.committer.complete_once(command, asset)
        except (UploadNotReady, ObjectVerificationFailed, IdempotencyConflict) as exc:
            self.log.warning("upload_completion_rejected", code=type(exc).__name__)
            raise
        self.log.info("upload_completion_committed", job_id=str(job_id))
        return job_id
```

HTTP adapter map lỗi domain sang 409/422 theo contract; lỗi hạ tầng map 503 có trace_id, không trả exception text/secret. Timeout storage/DB nằm trong adapter; không nuốt exception rồi chuyển sang mock. Logging không được làm rollback một commit đã thành công; logging adapter phải fail-safe. Idempotency key cần validation độ dài/format tại DTO boundary, conflict fingerprint lấy từ nội dung canonical đã xác minh.

### Gotchas và kiểm chứng bắt buộc

| Ca lỗi | Hành vi mong đợi và cách chứng minh |
|---|---|
| Complete upload gửi lặp đồng thời 20 lần | Một job, một logical event; cùng job_id; unique constraint có hiệu lực |
| Broker chết sau commit API | Outbox còn pending; dispatcher publish khi phục hồi |
| Worker chết sau artifact write/trước DB commit | Lease hết hạn được reclaim; artifact mồ côi không thành evidence |
| Worker cũ hoàn thành sau worker mới | Fencing token cũ bị từ chối, không ghi đè |
| DB commit xong nhưng ACK mất | Redelivery no-op, không nhân đôi evidence/audit decision |
| Upload bị ghi đè sau complete | Worker chỉ đọc verified version và kiểm checksum |
| Tenant khác biết job_id/object_id | 403/404 nhất quán, không signed URL và không rò metadata |
| Audio toàn silence, clipping, codec giả | QA reason code; không sinh điểm hoặc benchmark giả |
| Whisper lặp text ở silence | Quality flag + đối chiếu VAD; review, không tự xóa căn cứ |
| Provider 429/timeout hoặc GPU OOM | Retry hữu hạn, circuit mở, failure/DLQ có trace |
| Transcript đổi sau proposal | Proposal stale, finalize bị chặn tới khi cập nhật |
| Hai giáo viên override cùng revision | Một commit; request còn lại conflict; lịch sử không mất |
| Prompt injection trong bài nói | Không đổi rubric/tool policy; evidence output được validate |

### Gói công việc theo dependency

1. Foundation: config, contracts, migrations, tenant boundary, outbox/inbox, lease/fencing và structured logs. Đạt khi idempotency/concurrency được kiểm bằng PostgreSQL thật.
2. Ingestion slice: pre-signed multipart, resume, verify version/checksum, 202/status, CPU QA worker. Đạt khi restart API/broker/worker không mất job và không cần upload audio qua API.
3. ASR slice: GPU worker adapter, word alignment, timeline mapping, artifact registry. Đạt khi có kết quả thật trên S01–S05 và không có mock trong benchmark.
4. Evidence + dual engine: gold annotation, matching policy, feature/rubric contracts, abstention. Đạt khi precision/recall/F1 và lỗi mapping tái lập được.
5. Review/report: concurrency, audit chain/checkpoint, appeal, retention. Đạt khi có demo end-to-end với evidence và fault injection.

### Thiết kế thực nghiệm

S01–S05 là smoke test, chưa đủ đại diện để kết luận chất lượng tiếng Việt. Chia train/dev/test theo người nói và bài nói để tránh leakage; stratify giọng vùng miền, thiết bị, mức nhiễu và code-switching khi có consent. Không suy diễn nhân khẩu từ giọng nói. Công bố sai số và cỡ mẫu từng nhóm.

Gold labels gồm transcript verbatim, word spans, filler spans theo ngữ cảnh, pause intervals, term occurrences, criterion evidence và ít nhất hai lượt chấm độc lập có adjudication. Filler F1 matching một-một theo nhãn và khoảng thời gian; pause matching một-một theo tolerance/IoU đã chốt trước test. Threshold hiệu chỉnh trên dev, không trên test. WER lexical và whitespace phải báo riêng; reference rỗng/hypothesis có chữ phải ghi insertion/undefined ratio theo policy, không trả 0 như không có lỗi.

Benchmark lưu model/checkpoint hash, runtime, precision, hardware, warm/cold, queue wait, compute time, end-to-end, peak VRAM, success/failure và seed khi áp dụng. Chưa có số liệu thì ghi unmeasured. Đo độ đồng thuận và thời gian chấm bằng thiết kế paired/counterbalanced; báo khoảng tin cậy theo đơn vị người nói/bài nói. Fine-tune chỉ sau khi baseline và phân tích lỗi chứng minh nhu cầu.

## Nguồn kỹ thuật đã đối chiếu

- [Celery tasks](https://docs.celeryq.dev/en/stable/userguide/tasks.html): late acknowledgement yêu cầu task idempotent; retry và worker-loss cần xử lý riêng. Đây là cơ sở cho commit trước ACK và xử lý duplicate trong thiết kế.
- [S3 pre-signed uploads](https://docs.aws.amazon.com/AmazonS3/latest/userguide/PresignedUrlUploadObject.html): upload cùng key có thể thay object hiện hữu; thiết kế vì thế cố định verified version thay vì chỉ tin key.
- [Whisper Turbo model card](https://huggingface.co/openai/whisper-large-v3-turbo): nguồn để xác minh model configuration khi chọn checkpoint. VRAM và tốc độ triển khai SEAP vẫn phải đo trên hardware thực.

Các quyết định kiến trúc, ngân sách SLO và ngưỡng retry trong tài liệu là đề xuất cho SEAP, không phải các nguồn trên bảo đảm. Chưa triển khai deployment, chưa gọi inference và chưa tải audio tới bên thứ ba trong bước soạn tài liệu này.
