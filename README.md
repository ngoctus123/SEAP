# Speech Evidence Assessment Platform (SEAP)

## Current review and document archive — 2026-09-16

- [Latest CVD review: REQUEST CHANGES](docs/handoffs/ASTRA_CVD_RUN04_REVIEW_20260916.md): Run 04 unit/previous probes pass, eight guard generalization probes fail; next Anti assignment included.
- [G1.4 approval, native Linux scope](docs/handoffs/ASTRA_G14_RUN05_REVIEW_20260915.md).
- Eight superseded/background Markdown documents were temporarily removed after SHA-256-verified backup to `G:/SEAP_MD_Archive/20260916-cvd-review/`. Historical references to removed files resolve via the [archive manifest](docs/handoffs/evidence/cvd/astra-review-02-20260916/markdown_archive_manifest.json). Core plans, checkpoints and runtime evidence remain in this project.

Production architecture for multi-tenant, auditable, evidence-grounded speech assessment.

## Architecture Overview

SEAP operates on a strictly segregated, asynchronous pipeline architecture:
- **Core Domain & Invariants**: Pure Python business logic with fail-closed lease boundaries, monotonic fencing tokens, and zero external dependency state machines.
- **Multi-Tenant Persistence**: PostgreSQL with composite foreign keys enforcing strict tenant boundary isolation, outbox pattern, and append-only immutable audit logs.
- **Asynchronous Execution Engine**: Celery + RabbitMQ with lease claims and distributed watchdog recovery to prevent zombie workers from corrupting evaluation revisions.
- **API & Worker Adapters**: AsyncPG for FastAPI HTTP ingestion; psycopg2-binary for Celery task workers and Alembic migrations.

## Getting Started

### Prerequisites
- Python 3.11 (`>=3.11,<3.12`)
- Docker & Docker Compose (v2)

### Running Infrastructure (Gate 1 Baseline)
Start the foundational persistence and messaging layers:
```bash
docker compose up -d postgres rabbitmq
```

Verify service health:
```bash
docker compose ps
```

### Database Migrations
Apply Alembic migrations to initialize the core schema:
```bash
alembic upgrade head
```

### Running Tests
Execute unit tests for domain invariants and schema definitions:
```bash
python -m unittest discover -s tests/unit -p "test_g1_*.py" -v
```

Execute integration tests against a running test database (`seap_test`):
```bash
python -m unittest tests/integration/test_g1_pg_broker_integration.py -v
```
