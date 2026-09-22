# Speech Evidence Assessment Platform (SEAP)

## Current Status & Audit Log — 2026-09-22

- **[Latest Audit Remediation Batch 01](docs/handoffs/ANTI_SEAP_AUDIT_REMEDIATION_BATCH01_20260922.md)** (2026-09-22): Anti packages comprehensive fixes for Astra's independent audit findings (F01–F08): static path traversal hardening, atomic append-only exclusive persistence, strict provenance schema & trusted store isolation, raw transcript preservation & Vietnamese reduplication accuracy, and HTTP ingress bounds.
- **[Astra Independent Project Audit](docs/handoffs/ASTRA_PROJECT_AUDIT_20260921.md)** (2026-09-21): Independent audit of HEAD `fe30433` (F01–F08).
- **[Pronunciation V0B RUN-003B](docs/handoffs/ANTI_SEAP_PRONUNCIATION_V0B_RUN003B_20260921.md)** (2026-09-21): Local acoustic evaluation with wav2vec2-xlsr-53-espeak-cv-ft.
- **[G1.4 Approval (Native Linux Scope)](docs/handoffs/ASTRA_G14_RUN05_REVIEW_20260915.md)** (2026-09-15): Debian 12 WSL2 PostgreSQL + RabbitMQ integration baseline approved. Full containerized E2E remains future scope.

---

## 1. Capability Matrix (Designed vs. Implemented vs. Local Runtime)

To prevent conflation between architectural targets and currently verified runtime capabilities, SEAP classifies subsystems across four explicit states:

| Subsystem / Layer | Architectural State | Current Implementation | Verified Runtime Environment | Limitations & Caveats |
|---|---|---|---|---|
| **Core Domain Invariants (G1.1–G1.3)** | Production Design | Pure Python domain models, state machines, monotonic fencing tokens | Unit tests (`tests/unit/test_g1_*.py`) | Pure domain; requires DB/broker for persistence |
| **Multi-Tenant Persistence (G1.4)** | Production Design | Alembic migrations, PostgreSQL RLS, composite foreign keys | Debian 12 WSL2 (Native Linux scope approved) | Scope limited to native Linux; not full Compose E2E |
| **Messaging & Workers (G1.4)** | Target Architecture | Celery task definitions, RabbitMQ lease claim recovery | Approved baseline broker tests | `src/seap/adapters` not yet wired into production containers |
| **Production Docker Containers** | Target Architecture (`app` profile) | `deploy/Dockerfile.api`, `deploy/Dockerfile.worker` | Architecture defined; `app` profile not yet active | Compose baseline currently runs `postgres` and `rabbitmq` only |
| **Audio Canonicalization & QA** | Implemented & Verified | 16kHz mono PCM conversion, clipping/SNR/silence checks | Python 3.11 (`src/seap/audio/`, `src/seap/voice/`) | Fallback to WAV container parser if ffmpeg absent |
| **Pronunciation Assessment (V0B)** | Implemented & Verified | G2P phoneme mapping, forced alignment, wav2vec2 CTC acoustic scorer | Local CPU inference (`.venv_isolated_py311`) | Research threshold (-0.75); tones preserved, not scored |
| **Student UI & Correction Engine** | Implemented & Verified | Speech-preserving corrector, timing mapper, single-page student interface | Local web server (`demo_app/app.py` on loopback) | Read-aloud & free-speech modes; non-destructive raw view |
| **Local Interactive Demo** | Working Local Runtime | Single-process `ThreadingHTTPServer` bound to `127.0.0.1:8000` | Loopback only (`demo_app/app.py`) | Uses filesystem evidence store (`demo_app/evidence_store`) |

---

## 2. Scientific Integrity & Research Boundaries (F06)

SEAP is designed with strict transparency regarding its scientific and acoustic boundaries:

1. **Uncalibrated Threshold Profile (`UNCALIBRATED_RESEARCH_THRESHOLD`)**:
   - The acoustic scoring threshold `-0.75` for flagging `PRONUNCIATION_CANDIDATE` is an exploratory research calibration. It has **not** been tuned against a held-out clinical or pedagogical Vietnamese speech corpus.
   - High unit test pass rates and alignment coverage verify software correctness and mathematical bounds, **not** clinical diagnosis or pedagogical effectiveness.
2. **Vietnamese Tone Handling (`PRESERVED_NOT_SCORED`)**:
   - Vietnamese lexical tones (ngang, huyền, sắc, hỏi, ngã, nặng) are preserved as discrete contract attributes but are **not** assigned acoustic likelihood scores by the current phone-level acoustic model (`wav2vec2-xlsr-53-espeak-cv-ft`).
3. **Free Speech Policy (`UNCERTAIN`)**:
   - In `FREE_SPEECH` mode, because unconstrained student utterances lack a ground-truth phonetic reference, all word-level decisions fail closed to `UNCERTAIN` and acoustic scores are suppressed (`word_score_raw = None`) to prevent false-positive error feedback.
4. **Speech-Preserving Corrections**:
   - Text corrections operate conservatively (lexical/regional normalization and verifiable stutter removal). Natural Vietnamese reduplications (*từ láy* such as "vui vui", "nho nhỏ") are explicitly preserved.

---

## 3. Getting Started

### Prerequisites
- Python 3.11 (`>=3.11,<3.12`)
- Git

### Running the Local Demo (Working Runtime)

The interactive student evaluation interface runs locally via `demo_app/app.py`:

```bash
# 1. Activate isolated Python 3.11 environment
& "G:\NCKH_SEAP\.venv_isolated_py311\Scripts\Activate.ps1"

# 2. Launch demo server (loopback-only on 127.0.0.1:8000)
python demo_app/app.py
```

Navigate to:
- Student Recording & Assessment: `http://127.0.0.1:8000/student`
- Audio Quality & Verification Dashboard: `http://127.0.0.1:8000/`

### Running Baseline Infrastructure (Gate 1 Baseline)

To start the approved Gate 1 multi-tenant persistence and broker infrastructure:
```bash
docker compose up -d postgres rabbitmq
alembic upgrade head
```

---

## 4. Test Suites & Verification

### Running Audit Remediation Regression Tests (Batch 01)
```bash
python -m unittest -v tests/unit/test_audit_batch01_remediation.py
```

### Running Pronunciation V0B Subsystem Tests
```bash
python -m unittest -v tests/unit/test_pronunciation_v0b.py
```

### Running Student UI & Correction Tests
```bash
python -m unittest -v tests/unit/test_student_ui.py
```

### Running Gate 1 Invariant Tests
```bash
python -m unittest discover -s tests/unit -p "test_g1_*.py" -v
```
