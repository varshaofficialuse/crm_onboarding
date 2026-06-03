# Email-Driven CRM Onboarding Automation System
# DESIGN.md — Architecture & Technical Design

---

## SECTION 1: High-Level Architecture

```mermaid
flowchart TD
    subgraph INGESTION["📥 Ingestion Layer"]
        A[Client / Email Provider] -->|POST /email/inbound| B[FastAPI Gateway]
        B --> C{Rate Limiter\nRedis Token Bucket}
        C -->|Idempotency Check| D[Idempotency Guard\nRedis]
        D -->|New Request| E[RawEmail Persisted\nPostgreSQL]
        E --> F[Celery Task: process_email]
    end

    subgraph PIPELINE["⚙️ Async Processing Pipeline (Celery)"]
        F --> G[Extract Attachments]
        G --> H[Store Files\nLocal/S3 Adapter]
        H --> I[Virus Scan Simulation]
        I --> J[OCR / Document Parser\npdfplumber / Pillow]
        J --> K[Field Extractor\nRegex + NLP]
        K --> L[Duplicate Detector\nRedis + DB Hash]
        L --> M[Validation Engine]
        M --> N[Ticket Creator / Updater]
        N --> O[Timeline Event Writer]
        O --> P[Priority Engine]
        P --> Q[Assignment Engine]
        Q --> R[Notification Dispatcher]
    end

    subgraph STORAGE["🗄️ Storage Layer"]
        E --> DB[(PostgreSQL\nPrimary Store)]
        H --> FS[File System\nLocal Adapter]
        D --> REDIS[(Redis\nIdempotency +\nLocking + Cache)]
    end

    subgraph ADMIN["🛠️ Admin Layer"]
        S[Admin API\nFastAPI Router] --> DB
        S --> REDIS
    end

    subgraph NOTIFY["🔔 Notification Layer"]
        R --> NQ[Notification Queue\nCelery]
        NQ --> NE[Email Mock\nNotifier]
        NQ --> NW[Webhook Mock\nNotifier]
    end

    subgraph OBS["📊 Observability"]
        T[GET /health] --> DB
        T --> REDIS
        U[GET /metrics] --> REDIS
    end
```

---

## SECTION 2: System Design Explanation

### 2.1 Architecture Philosophy

The system is built on a **hexagonal / ports-and-adapters** model with clear separation between:

| Layer | Responsibility |
|---|---|
| **API Layer** | Accepts HTTP requests, validates input, enqueues tasks |
| **Service Layer** | Orchestrates business logic |
| **Repository Layer** | Pure DB access, no business logic |
| **Worker Layer** | Async Celery pipeline execution |
| **Adapter Layer** | Storage, notification, OCR — swappable implementations |

### 2.2 Key Design Decisions

**Idempotency via SHA-256 Hash**
Every inbound email is fingerprinted using `SHA-256(sender + subject + body + attachment_hashes)`. This hash is stored in Redis with a TTL and in the DB. Duplicate submissions short-circuit at the API layer — no DB write, no task enqueue.

**Ticket Locking via Redis**
When a Celery worker picks up a ticket for processing, it acquires a Redis lock (`ticket:lock:{ticket_id}`, TTL 300s). This prevents concurrent workers from racing on the same ticket.

**Storage Adapter Abstraction**
`StorageAdapter` is an abstract base class. `LocalStorageAdapter` is the concrete implementation. Swapping to `S3StorageAdapter` requires zero changes to business logic — only the DI binding changes.

**Pipeline as Chained Celery Tasks**
Each pipeline step is an independent Celery task. They are chained (`task_a.si() | task_b.si() | ...`). Failure at any step marks the ticket as `failed` and writes a timeline event. The step can be retried independently.

**Dead Letter Queue**
Failed tasks after max retries are routed to `crm.dlq` queue. A separate Celery beat job monitors and alerts on DLQ depth.

### 2.3 Scalability Design

- **Horizontal scaling**: Celery workers scale independently per queue
- **Queue segregation**: `email.inbound`, `document.processing`, `notifications`, `crm.dlq`
- **Rate limiting**: Redis token bucket on `/email/inbound` (configurable RPS)
- **Backpressure**: Queue depth monitored; workers auto-scale via container replicas
- **10,000 emails/day** = ~7 emails/minute average; burst handled by queue buffering

### 2.4 SLA Monitoring

A Celery Beat periodic task (`check_sla_breaches`) runs every 5 minutes. It queries tickets where `created_at < now() - SLA_HOURS` and status not in `{approved, rejected}`. Breached tickets get a `SLA_BREACHED` timeline event and optional notification.

---

## SECTION 3: Database Schema

```sql
-- ============================================================
-- RAW EMAILS
-- ============================================================
CREATE TABLE raw_emails (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    idempotency_key VARCHAR(64) UNIQUE NOT NULL,     -- SHA-256 hash
    sender_email    VARCHAR(255) NOT NULL,
    sender_name     VARCHAR(255),
    subject         TEXT,
    body_text       TEXT,
    body_html       TEXT,
    raw_payload     JSONB NOT NULL,                  -- full original payload
    received_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    message_id      VARCHAR(500),                    -- email Message-ID header
    in_reply_to     VARCHAR(500),                    -- for thread detection
    references_header TEXT,                          -- email References header
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_raw_emails_idempotency ON raw_emails(idempotency_key);
CREATE INDEX idx_raw_emails_sender ON raw_emails(sender_email);
CREATE INDEX idx_raw_emails_message_id ON raw_emails(message_id);
CREATE INDEX idx_raw_emails_in_reply_to ON raw_emails(in_reply_to);

-- ============================================================
-- TICKETS
-- ============================================================
CREATE TYPE ticket_status AS ENUM (
    'received', 'processing', 'awaiting_validation',
    'approved', 'rejected', 'failed', 'requires_manual_review'
);

CREATE TYPE ticket_priority AS ENUM ('low', 'medium', 'high', 'urgent');

CREATE TABLE tickets (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    raw_email_id        UUID NOT NULL REFERENCES raw_emails(id),
    status              ticket_status NOT NULL DEFAULT 'received',
    priority            ticket_priority NOT NULL DEFAULT 'medium',

    -- Extracted user data
    user_name           VARCHAR(255),
    user_email          VARCHAR(255),
    user_phone          VARCHAR(50),
    user_address        TEXT,
    user_dob            DATE,
    user_age            INTEGER,

    -- Assignment
    assigned_agent_id   UUID,

    -- SLA
    sla_deadline        TIMESTAMPTZ,
    sla_breached        BOOLEAN NOT NULL DEFAULT FALSE,

    -- Duplicate linkage
    parent_ticket_id    UUID REFERENCES tickets(id),
    is_duplicate        BOOLEAN NOT NULL DEFAULT FALSE,

    -- Locking
    locked_by           VARCHAR(255),               -- worker ID
    locked_at           TIMESTAMPTZ,

    -- Metadata
    processing_attempts INTEGER NOT NULL DEFAULT 0,
    last_error          TEXT,
    extra_metadata      JSONB DEFAULT '{}',

    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_tickets_status ON tickets(status);
CREATE INDEX idx_tickets_user_email ON tickets(user_email);
CREATE INDEX idx_tickets_user_phone ON tickets(user_phone);
CREATE INDEX idx_tickets_created_at ON tickets(created_at DESC);
CREATE INDEX idx_tickets_sla ON tickets(sla_deadline) WHERE sla_breached = FALSE;
CREATE INDEX idx_tickets_parent ON tickets(parent_ticket_id);

-- Full-text search
CREATE INDEX idx_tickets_search ON tickets
    USING GIN(to_tsvector('english', coalesce(user_name,'') || ' ' || coalesce(user_email,'') || ' ' || coalesce(user_phone,'')));

-- ============================================================
-- DOCUMENTS
-- ============================================================
CREATE TYPE document_type AS ENUM ('aadhaar', 'pan', 'passport', 'other');
CREATE TYPE scan_status AS ENUM ('pending', 'scanning', 'safe', 'quarantined');

CREATE TABLE documents (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ticket_id       UUID NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    file_name       VARCHAR(500) NOT NULL,
    file_path       VARCHAR(1000) NOT NULL,
    file_hash       VARCHAR(64) NOT NULL,            -- SHA-256
    file_size       BIGINT NOT NULL,
    mime_type       VARCHAR(100) NOT NULL,
    document_type   document_type NOT NULL DEFAULT 'other',
    scan_status     scan_status NOT NULL DEFAULT 'pending',

    -- Parsed fields from OCR
    parsed_name         VARCHAR(255),
    parsed_dob          DATE,
    parsed_address      TEXT,
    parsed_doc_number   VARCHAR(100),
    parsed_data         JSONB DEFAULT '{}',

    -- Validation
    is_duplicate        BOOLEAN NOT NULL DEFAULT FALSE,
    duplicate_of        UUID REFERENCES documents(id),

    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE UNIQUE INDEX idx_documents_hash ON documents(file_hash);  -- global dedup
CREATE INDEX idx_documents_ticket ON documents(ticket_id);
CREATE INDEX idx_documents_doc_number ON documents(parsed_doc_number);
CREATE INDEX idx_documents_scan_status ON documents(scan_status);

-- ============================================================
-- TICKET TIMELINE / EVENT LOG
-- ============================================================
CREATE TYPE timeline_event_type AS ENUM (
    'EMAIL_RECEIVED', 'TICKET_CREATED', 'TICKET_UPDATED',
    'DOCUMENT_UPLOADED', 'DOCUMENT_PARSED', 'DOCUMENT_QUARANTINED',
    'VALIDATION_STARTED', 'VALIDATION_COMPLETED', 'VALIDATION_FAILED',
    'DUPLICATE_DETECTED', 'STATUS_UPDATED', 'PRIORITY_UPDATED',
    'TICKET_ASSIGNED', 'NOTIFICATION_QUEUED', 'NOTIFICATION_SENT',
    'NOTIFICATION_FAILED', 'REPROCESS_TRIGGERED', 'SLA_BREACHED',
    'TASK_FAILED', 'TASK_RETRIED', 'LOCK_ACQUIRED', 'LOCK_RELEASED'
);

CREATE TABLE ticket_timeline (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ticket_id   UUID NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    event_type  timeline_event_type NOT NULL,
    actor       VARCHAR(255),                        -- 'system', agent_id, or worker_id
    metadata    JSONB DEFAULT '{}',
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_timeline_ticket ON ticket_timeline(ticket_id, occurred_at DESC);
CREATE INDEX idx_timeline_event_type ON ticket_timeline(event_type);

-- ============================================================
-- NOTIFICATIONS
-- ============================================================
CREATE TYPE notification_status AS ENUM ('queued', 'sent', 'failed');
CREATE TYPE notification_channel AS ENUM ('email', 'webhook');

CREATE TABLE notifications (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ticket_id       UUID NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    channel         notification_channel NOT NULL,
    recipient       VARCHAR(500) NOT NULL,
    subject         VARCHAR(500),
    body            TEXT,
    status          notification_status NOT NULL DEFAULT 'queued',
    attempts        INTEGER NOT NULL DEFAULT 0,
    last_error      TEXT,
    sent_at         TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_notifications_ticket ON notifications(ticket_id);
CREATE INDEX idx_notifications_status ON notifications(status);

-- ============================================================
-- AGENTS (for assignment engine)
-- ============================================================
CREATE TABLE agents (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name            VARCHAR(255) NOT NULL,
    email           VARCHAR(255) UNIQUE NOT NULL,
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    current_load    INTEGER NOT NULL DEFAULT 0,
    max_load        INTEGER NOT NULL DEFAULT 20,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================
-- PROCESSING METRICS (for /metrics endpoint)
-- ============================================================
CREATE TABLE processing_metrics (
    id                  SERIAL PRIMARY KEY,
    metric_date         DATE NOT NULL DEFAULT CURRENT_DATE,
    emails_received     INTEGER NOT NULL DEFAULT 0,
    tickets_created     INTEGER NOT NULL DEFAULT 0,
    tickets_approved    INTEGER NOT NULL DEFAULT 0,
    tickets_rejected    INTEGER NOT NULL DEFAULT 0,
    validation_failures INTEGER NOT NULL DEFAULT 0,
    duplicates_detected INTEGER NOT NULL DEFAULT 0,
    avg_processing_ms   FLOAT,
    sla_breaches        INTEGER NOT NULL DEFAULT 0,
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(metric_date)
);
```

---

## SECTION 4: Ticket Lifecycle State Machine

```mermaid
stateDiagram-v2
    [*] --> received : Email ingested
    received --> processing : Worker picks up task
    processing --> awaiting_validation : Fields extracted successfully
    processing --> failed : Unrecoverable error
    processing --> requires_manual_review : Parsing confidence low
    awaiting_validation --> approved : All validations pass
    awaiting_validation --> rejected : Hard validation failure
    awaiting_validation --> requires_manual_review : Soft validation failure / mismatch
    failed --> processing : Admin triggers reprocess
    requires_manual_review --> processing : Admin triggers reprocess
    rejected --> processing : Admin triggers reprocess
    approved --> [*]
    rejected --> [*]
```

**Transition Rules:**

| From | To | Trigger | Who |
|---|---|---|---|
| `received` | `processing` | Worker dequeues task | System |
| `processing` | `awaiting_validation` | Parsing complete | System |
| `processing` | `failed` | Max retries exceeded | System |
| `processing` | `requires_manual_review` | OCR confidence < threshold | System |
| `awaiting_validation` | `approved` | All checks pass | System |
| `awaiting_validation` | `rejected` | Name/DOB mismatch, duplicate doc | System |
| `awaiting_validation` | `requires_manual_review` | Soft mismatch | System |
| `failed/rejected/manual_review` | `processing` | Admin reprocess trigger | Admin |

---

## SECTION 5: Celery Queue Design

```
Queues:
┌─────────────────────┬───────────────────────────────────────────────────┐
│ Queue Name          │ Purpose                                           │
├─────────────────────┼───────────────────────────────────────────────────┤
│ crm.inbound         │ Initial email processing dispatch                 │
│ crm.documents       │ Attachment extraction, storage, virus scan, OCR   │
│ crm.validation      │ Field extraction, duplicate detection, validation │
│ crm.tickets         │ Ticket CRUD, timeline, priority, assignment       │
│ crm.notifications   │ Notification dispatch (email + webhook)           │
│ crm.sla             │ Celery Beat: periodic SLA breach checker          │
│ crm.dlq             │ Dead letter queue for all failed tasks            │
└─────────────────────┴───────────────────────────────────────────────────┘

Task Chain per email:
persist_raw_email          → crm.inbound
  └─ extract_attachments   → crm.documents
       └─ store_files      → crm.documents
            └─ virus_scan  → crm.documents
                 └─ parse_documents    → crm.documents
                      └─ extract_fields → crm.validation
                           └─ detect_duplicates → crm.validation
                                └─ run_validation → crm.validation
                                     └─ create_or_update_ticket → crm.tickets
                                          └─ write_timeline_event → crm.tickets
                                               └─ detect_priority → crm.tickets
                                                    └─ assign_ticket → crm.tickets
                                                         └─ dispatch_notification → crm.notifications

Retry Policy (default):
  max_retries: 3
  countdown: exponential backoff (60s, 180s, 540s)
  on_failure: route to crm.dlq + write TASK_FAILED timeline event

Dead Letter Strategy:
  - DLQ entries are monitored by Celery Beat every 15 minutes
  - Alert if DLQ depth > 10
  - Admin can inspect via GET /admin/dlq (future)
  - Admin can reprocess via POST /tickets/{id}/reprocess
```

---

## SECTION 6: Folder Structure

```
crm_onboarding/
├── alembic/
│   ├── env.py
│   ├── versions/
│   └── alembic.ini
├── app/
│   ├── __init__.py
│   ├── main.py                     # FastAPI app factory
│   ├── config.py                   # Settings via pydantic-settings
│   ├── dependencies.py             # FastAPI DI (DB session, services)
│   │
│   ├── api/
│   │   ├── __init__.py
│   │   ├── router.py               # Aggregates all routers
│   │   ├── v1/
│   │   │   ├── email_inbound.py    # POST /email/inbound
│   │   │   ├── tickets.py          # GET/PATCH /tickets/**
│   │   │   └── health.py           # GET /health, GET /metrics
│   │   └── middleware/
│   │       ├── rate_limiter.py
│   │       └── request_id.py
│   │
│   ├── models/                     # SQLAlchemy ORM models
│   │   ├── __init__.py
│   │   ├── raw_email.py
│   │   ├── ticket.py
│   │   ├── document.py
│   │   ├── timeline.py
│   │   ├── notification.py
│   │   └── agent.py
│   │
│   ├── schemas/                    # Pydantic v2 schemas
│   │   ├── __init__.py
│   │   ├── email_inbound.py
│   │   ├── ticket.py
│   │   ├── document.py
│   │   ├── timeline.py
│   │   └── notification.py
│   │
│   ├── repositories/               # Repository pattern — pure DB access
│   │   ├── __init__.py
│   │   ├── base.py
│   │   ├── raw_email_repo.py
│   │   ├── ticket_repo.py
│   │   ├── document_repo.py
│   │   ├── timeline_repo.py
│   │   └── notification_repo.py
│   │
│   ├── services/                   # Business logic layer
│   │   ├── __init__.py
│   │   ├── email_service.py
│   │   ├── ticket_service.py
│   │   ├── document_service.py
│   │   ├── validation_service.py
│   │   ├── duplicate_service.py
│   │   ├── notification_service.py
│   │   ├── assignment_service.py
│   │   ├── priority_service.py
│   │   └── sla_service.py
│   │
│   ├── workers/                    # Celery tasks
│   │   ├── __init__.py
│   │   ├── celery_app.py           # Celery factory + config
│   │   ├── email_tasks.py
│   │   ├── document_tasks.py
│   │   ├── validation_tasks.py
│   │   ├── ticket_tasks.py
│   │   ├── notification_tasks.py
│   │   └── sla_tasks.py            # Celery Beat tasks
│   │
│   ├── adapters/                   # Swappable external integrations
│   │   ├── __init__.py
│   │   ├── storage/
│   │   │   ├── base.py             # StorageAdapter ABC
│   │   │   └── local.py            # LocalStorageAdapter
│   │   ├── parser/
│   │   │   ├── base.py             # DocumentParser ABC
│   │   │   └── pdf_parser.py       # pdfplumber-based
│   │   └── notifier/
│   │       ├── base.py             # Notifier ABC
│   │       ├── email_notifier.py   # Mock SMTP
│   │       └── webhook_notifier.py # Mock HTTP webhook
│   │
│   ├── core/
│   │   ├── __init__.py
│   │   ├── database.py             # SQLAlchemy engine + session
│   │   ├── redis.py                # Redis connection pool
│   │   ├── exceptions.py           # Custom exception classes
│   │   ├── error_handlers.py       # FastAPI exception handlers
│   │   ├── idempotency.py          # Idempotency key guard
│   │   ├── logging.py              # Structured JSON logger
│   │   └── security.py             # File hash utils, sanitization
│   │
│   └── utils/
│       ├── __init__.py
│       ├── hashing.py
│       ├── date_utils.py
│       └── text_utils.py
│
├── tests/
│   ├── conftest.py
│   ├── unit/
│   │   ├── services/
│   │   ├── repositories/
│   │   └── utils/
│   ├── integration/
│   │   ├── api/
│   │   └── workers/
│   └── fixtures/
│       ├── sample_emails/
│       └── sample_documents/
│
├── docker/
│   ├── Dockerfile.api
│   ├── Dockerfile.worker
│   └── nginx.conf
├── docker-compose.yml
├── docker-compose.test.yml
├── .env.example
├── requirements.txt
├── requirements-dev.txt
├── pytest.ini
├── Makefile
└── README.md
```

---

## SECTION 7: API Specification

### Base URL: `/api/v1`

---

#### `POST /email/inbound`
**Purpose:** Ingest a new inbound email for processing

**Headers:**
```
Content-Type: application/json
X-Idempotency-Key: <optional client-provided key, else auto-generated from payload hash>
```

**Request Body:**
```json
{
  "sender_email": "john.doe@example.com",
  "sender_name": "John Doe",
  "subject": "Onboarding Application",
  "body_text": "Name: John Doe\nPhone: 9876543210\nAddress: 123 Main St",
  "body_html": "<p>Name: John Doe...</p>",
  "message_id": "<msg-uuid@mail.example.com>",
  "in_reply_to": null,
  "attachments": [
    {
      "filename": "aadhaar.pdf",
      "content_type": "application/pdf",
      "content_base64": "<base64-encoded-bytes>",
      "size": 204800
    }
  ]
}
```

**Responses:**
- `202 Accepted` — email accepted, task enqueued
- `200 OK` — duplicate detected, returns existing ticket_id
- `422 Unprocessable Entity` — validation error
- `429 Too Many Requests` — rate limit exceeded

**Response (202):**
```json
{
  "status": "accepted",
  "ticket_id": "uuid",
  "idempotency_key": "sha256-hash",
  "message": "Email queued for processing"
}
```

---

#### `GET /tickets`
**Query Params:** `status`, `priority`, `search` (name/email/phone/doc_number), `page`, `page_size`

**Response (200):**
```json
{
  "items": [ { ...ticket_object } ],
  "total": 100,
  "page": 1,
  "page_size": 20
}
```

---

#### `GET /tickets/{id}`
**Response (200):** Full ticket object with latest status.

---

#### `PATCH /tickets/{id}/status`
**Body:**
```json
{ "status": "approved", "note": "Manually approved after review" }
```
**Response (200):** Updated ticket object.

---

#### `GET /tickets/{id}/timeline`
**Response (200):**
```json
{
  "ticket_id": "uuid",
  "events": [
    {
      "id": "uuid",
      "event_type": "EMAIL_RECEIVED",
      "actor": "system",
      "metadata": {},
      "occurred_at": "2024-01-01T10:00:00Z"
    }
  ]
}
```

---

#### `GET /tickets/{id}/documents`
**Response (200):** List of documents with metadata and parsed fields.

---

#### `POST /tickets/{id}/reprocess`
**Body:** (optional)
```json
{ "reason": "Validation rules updated" }
```
**Response (202):**
```json
{ "status": "reprocessing", "ticket_id": "uuid" }
```

---

#### `GET /health`
**Response (200):**
```json
{
  "status": "healthy",
  "database": "connected",
  "redis": "connected",
  "celery": "running",
  "timestamp": "2024-01-01T10:00:00Z"
}
```

---

#### `GET /metrics`
**Response (200):**
```json
{
  "emails_received_today": 142,
  "tickets_created_today": 140,
  "tickets_approved_today": 95,
  "tickets_rejected_today": 20,
  "validation_failures_today": 30,
  "duplicates_detected_today": 5,
  "avg_processing_ms": 2340,
  "sla_breaches_today": 2,
  "queue_depths": {
    "crm.inbound": 3,
    "crm.documents": 7,
    "crm.validation": 2,
    "crm.dlq": 0
  }
}
```

---

## SECTION 8: Core Services

| Service | Responsibility |
|---|---|
| `EmailService` | Parse inbound payload, compute idempotency key, persist raw email |
| `TicketService` | Create/update tickets, enforce state transitions, reprocess logic |
| `DocumentService` | Store files, compute hash, detect duplicates, trigger OCR |
| `ParsingService` | Extract structured fields from documents (Aadhaar, PAN, etc.) |
| `ValidationService` | Run all validation rules, produce pass/fail/review result |
| `DuplicateService` | Check email/phone/doc_number/doc_hash for existing records |
| `NotificationService` | Build notification payloads, persist to DB, enqueue delivery |
| `AssignmentService` | Load-balance ticket assignment across active agents |
| `PriorityService` | Score and assign priority based on business rules |
| `SLAService` | Monitor deadlines, mark breaches, emit timeline events |
| `MetricsService` | Aggregate counters from Redis + DB for `/metrics` endpoint |

---

## SECTION 9: Repository Layer Design

Each repository follows a **generic base** pattern:

```python
class BaseRepository(Generic[ModelT]):
    def __init__(self, session: AsyncSession): ...
    async def get_by_id(self, id: UUID) -> ModelT | None: ...
    async def create(self, obj_in: dict) -> ModelT: ...
    async def update(self, id: UUID, obj_in: dict) -> ModelT: ...
    async def delete(self, id: UUID) -> None: ...
    async def list(self, filters: dict, page: int, size: int) -> tuple[list[ModelT], int]: ...
```

**Specialized methods per repo:**

- `RawEmailRepository`: `get_by_idempotency_key(key)`
- `TicketRepository`: `search(query)`, `get_by_status(status)`, `get_sla_breached()`, `lock_ticket(id, worker_id)`
- `DocumentRepository`: `get_by_hash(hash)`, `get_by_ticket(ticket_id)`, `get_by_doc_number(number)`
- `TimelineRepository`: `get_by_ticket(ticket_id)`, `bulk_create(events)`
- `NotificationRepository`: `get_pending()`, `mark_sent(id)`, `mark_failed(id, error)`

---

## SECTION 10: Validation Engine Design

The validation engine uses a **rule pipeline** — an ordered list of `ValidationRule` objects. Each rule returns a `ValidationResult(passed, severity, message)`.

**Severity levels:**
- `HARD` — failure → ticket moves to `rejected`
- `SOFT` — failure → ticket moves to `requires_manual_review`
- `WARN` — failure → logged, ticket continues

**Built-in Rules:**

| Rule | Severity | Logic |
|---|---|---|
| `RequiredDocumentRule` | HARD | Ticket must have at least 1 document |
| `DocumentFormatRule` | HARD | Mime type must be pdf/jpg/png |
| `DuplicateUserRule` | SOFT | Same email or phone already has approved ticket |
| `DuplicateDocumentRule` | HARD | Document hash already exists |
| `NameMatchRule` | SOFT | Email name vs parsed document name (fuzzy ≥ 80%) |
| `DOBConsistencyRule` | SOFT | Parsed DOB matches stated DOB |
| `AgeValidationRule` | HARD | Age >= 18 (derived from DOB) |
| `AddressConsistencyRule` | WARN | Email address vs Aadhaar address (fuzzy) |
| `VirusScanRule` | HARD | Document scan_status must be 'safe' |

**Engine Flow:**
```
ValidationEngine.run(ticket_id)
  → load ticket + documents
  → for rule in ordered_rules:
       result = rule.validate(ticket, documents)
       if result.severity == HARD and not result.passed:
           → reject ticket, stop pipeline
       if result.severity == SOFT and not result.passed:
           → flag for manual review, continue
  → write VALIDATION_COMPLETED timeline event
  → return final ValidationReport
```

---

## SECTION 11: Notification System Design

**Events that trigger notifications:**

| Event | Template | Channel |
|---|---|---|
| Ticket received | `onboarding_received` | email |
| Documents processed | `docs_processed` | email |
| Validation passed | `validation_success` | email |
| Validation failed | `validation_failed` | email + webhook |
| Documents missing | `docs_missing` | email |
| Ticket rejected | `ticket_rejected` | email + webhook |
| Ticket approved | `ticket_approved` | email + webhook |

**Architecture:**
1. `NotificationService.queue(ticket_id, event_type)` → writes to `notifications` table (status=queued) + enqueues Celery task
2. `NotificationTask` → calls `Notifier.send(notification)`
3. `EmailNotifier` → mock SMTP (logs to stdout in dev, real SMTP via config)
4. `WebhookNotifier` → mock HTTP POST (logs payload in dev)
5. On failure → retry up to 3 times with backoff → mark `failed` + write timeline event

---

## SECTION 12: Logging Strategy

All logs use **structured JSON** via `structlog`. Every log entry includes:

```json
{
  "timestamp": "2024-01-01T10:00:00.123Z",
  "level": "info",
  "logger": "app.services.ticket_service",
  "event": "ticket_created",
  "ticket_id": "uuid",
  "raw_email_id": "uuid",
  "worker_id": "celery@worker-1",
  "trace_id": "req-uuid",
  "duration_ms": 45
}
```

**Required log events:**

| Event Key | Level | Where |
|---|---|---|
| `email_received` | INFO | EmailService |
| `ticket_created` | INFO | TicketService |
| `document_uploaded` | INFO | DocumentService |
| `document_parsed` | INFO | ParsingService |
| `validation_started` | INFO | ValidationEngine |
| `validation_completed` | INFO | ValidationEngine |
| `duplicate_detected` | WARN | DuplicateService |
| `notification_queued` | INFO | NotificationService |
| `notification_sent` | INFO | Notifier |
| `task_retried` | WARN | Celery task |
| `task_failed` | ERROR | Celery task |
| `sla_breached` | ERROR | SLAService |

---

## SECTION 13: Error Handling Strategy

### Custom Exception Hierarchy

```python
CRMBaseException
├── ValidationError          # 422 — bad input data
├── DuplicateEmailError      # 200 — idempotent response
├── DuplicateDocumentError   # SOFT validation failure
├── AttachmentError
│   ├── UnsupportedFormatError   # 422
│   ├── FileTooLargeError        # 422
│   └── VirusScanError           # moves ticket to quarantine
├── ParsingError             # document OCR failure
├── DatabaseError            # 503
├── RedisUnavailableError    # 503
└── NotificationError        # logged, retried
```

### Recoverable vs Non-Recoverable

| Error | Recoverable? | Strategy |
|---|---|---|
| DB transient failure | Yes | Retry 3x with backoff |
| Redis unavailable | Yes | Retry 3x, fallback to DB idempotency |
| OCR parsing failure | Partial | Move to `requires_manual_review` |
| Virus detected | No | Quarantine doc, reject ticket |
| Invalid attachment format | No | Reject immediately, notify user |
| Celery task failure | Yes | Retry 3x → DLQ |
| Validation failure (HARD) | No | Reject ticket, notify user |
| Notification failure | Yes | Retry 3x → log failure |

---

## SECTION 14: Testing Strategy

### Test Categories

```
tests/
├── unit/                        # Pure logic, no DB/Redis
│   ├── services/
│   │   ├── test_validation_service.py
│   │   ├── test_duplicate_service.py
│   │   ├── test_priority_service.py
│   │   └── test_email_service.py
│   ├── repositories/
│   │   └── test_base_repo.py
│   └── utils/
│       └── test_hashing.py
│
├── integration/                 # Real DB + Redis (testcontainers)
│   ├── api/
│   │   ├── test_email_inbound.py
│   │   ├── test_tickets.py
│   │   └── test_health.py
│   └── workers/
│       ├── test_email_tasks.py
│       ├── test_document_tasks.py
│       └── test_validation_tasks.py
│
└── fixtures/
    ├── conftest.py              # DB session, Redis, app client
    ├── sample_emails/
    │   ├── valid_email.json
    │   ├── duplicate_email.json
    │   └── missing_attachment.json
    └── sample_documents/
        ├── aadhaar_sample.pdf
        └── pan_sample.jpg
```

### Key Test Cases

| Test | Type | Validates |
|---|---|---|
| `test_inbound_creates_ticket` | Integration | Full happy path |
| `test_idempotent_inbound` | Integration | Duplicate key returns 200 |
| `test_rate_limit_exceeded` | Integration | 429 on burst |
| `test_validation_hard_failure_rejects` | Unit | Hard rule → rejected status |
| `test_duplicate_doc_hash` | Unit | DuplicateDocumentRule triggers |
| `test_celery_retry_on_db_failure` | Integration | Task retries + DLQ routing |
| `test_sla_breach_detection` | Unit | SLAService flags overdue tickets |
| `test_notification_queued_on_approval` | Integration | Notification row created |

---

## SECTION 15: Docker Setup Design

```yaml
# Services in docker-compose.yml
services:
  api:          # FastAPI app (Dockerfile.api)
  worker:       # Celery worker (Dockerfile.worker)
  beat:         # Celery Beat scheduler
  flower:       # Celery monitoring UI (port 5555)
  postgres:     # PostgreSQL 16
  redis:        # Redis 7
  pgadmin:      # (optional, dev only)
```

**Multi-stage Dockerfile (api + worker share same image):**
```
Stage 1: builder — install deps into venv
Stage 2: runtime — copy venv, run as non-root user
```

**Healthchecks on all services.** API and worker wait for postgres + redis to be healthy before starting.

---

## SECTION 16: Environment Variables

```bash
# Application
APP_ENV=development              # development | staging | production
APP_SECRET_KEY=changeme
LOG_LEVEL=INFO

# Database
DATABASE_URL=postgresql+asyncpg://crm:crm@postgres:5432/crm_onboarding
DATABASE_POOL_SIZE=10
DATABASE_MAX_OVERFLOW=20

# Redis
REDIS_URL=redis://redis:6379/0
REDIS_LOCK_TTL=300               # seconds

# Celery
CELERY_BROKER_URL=redis://redis:6379/1
CELERY_RESULT_BACKEND=redis://redis:6379/2
CELERY_TASK_MAX_RETRIES=3

# File Storage
STORAGE_ADAPTER=local            # local | s3
STORAGE_LOCAL_PATH=/app/uploads
MAX_ATTACHMENT_SIZE_MB=10
ALLOWED_MIME_TYPES=application/pdf,image/jpeg,image/png

# SLA
SLA_HOURS=24

# Rate Limiting
RATE_LIMIT_PER_MINUTE=100

# Notifications
NOTIFICATION_EMAIL_FROM=noreply@crm.local
SMTP_HOST=localhost
SMTP_PORT=1025
WEBHOOK_URL=http://webhook.local/notify

# S3 (optional)
AWS_ACCESS_KEY_ID=
AWS_SECRET_ACCESS_KEY=
AWS_S3_BUCKET=
AWS_REGION=
```

---

## SECTION 17: Deployment Readiness Checklist

- [ ] All secrets in `.env`, never hardcoded
- [ ] Database migrations via Alembic (`alembic upgrade head`)
- [ ] Healthcheck endpoints responding (`/health`)
- [ ] Celery workers connected and consuming queues
- [ ] Redis connected and lock TTLs configured
- [ ] File storage path writable (or S3 credentials set)
- [ ] Rate limiting active on `/email/inbound`
- [ ] Structured JSON logging to stdout
- [ ] Dead letter queue monitored
- [ ] SLA Beat task scheduled
- [ ] Docker healthchecks on all containers
- [ ] Non-root user in Docker containers
- [ ] CORS configured for API
- [ ] API versioned under `/api/v1`
- [ ] Graceful shutdown: `--graceful-timeout 30` on uvicorn + Celery SIGTERM handling
- [ ] Test suite passing (`pytest` green)
- [ ] README with quick-start instructions

---

## SECTION 18: Step-by-Step Implementation Roadmap

```
Phase 1: Foundation (Day 1-2)
  1.1  Project scaffold + pyproject.toml + requirements.txt
  1.2  config.py (pydantic-settings, all env vars)
  1.3  core/database.py (async SQLAlchemy engine + session factory)
  1.4  core/redis.py (Redis pool)
  1.5  core/logging.py (structlog JSON setup)
  1.6  core/exceptions.py + core/error_handlers.py
  1.7  All SQLAlchemy models
  1.8  Alembic init + initial migration
  1.9  docker-compose.yml (postgres + redis)

Phase 2: API Layer (Day 2-3)
  2.1  main.py (FastAPI factory, middleware, lifespan)
  2.2  All Pydantic schemas
  2.3  POST /email/inbound (no worker yet — just persist)
  2.4  GET /health
  2.5  Rate limiter middleware
  2.6  Idempotency guard (core/idempotency.py)

Phase 3: Repository Layer (Day 3)
  3.1  repositories/base.py
  3.2  RawEmailRepository
  3.3  TicketRepository
  3.4  DocumentRepository
  3.5  TimelineRepository
  3.6  NotificationRepository

Phase 4: Service Layer (Day 4-5)
  4.1  EmailService
  4.2  DocumentService + adapters/storage/local.py
  4.3  ParsingService + adapters/parser/pdf_parser.py
  4.4  DuplicateService
  4.5  ValidationService + all rules
  4.6  TicketService
  4.7  NotificationService + mock notifiers
  4.8  AssignmentService
  4.9  PriorityService

Phase 5: Celery Pipeline (Day 5-6)
  5.1  workers/celery_app.py
  5.2  email_tasks.py
  5.3  document_tasks.py
  5.4  validation_tasks.py
  5.5  ticket_tasks.py
  5.6  notification_tasks.py
  5.7  sla_tasks.py (Beat)
  5.8  Wire POST /email/inbound → enqueue task

Phase 6: Admin APIs + Metrics (Day 7)
  6.1  GET /tickets + search
  6.2  GET /tickets/{id}
  6.3  PATCH /tickets/{id}/status
  6.4  GET /tickets/{id}/timeline
  6.5  GET /tickets/{id}/documents
  6.6  POST /tickets/{id}/reprocess
  6.7  GET /metrics

Phase 7: Docker + DevOps (Day 7-8)
  7.1  Dockerfile.api + Dockerfile.worker
  7.2  docker-compose.yml (full stack)
  7.3  Makefile (dev shortcuts)
  7.4  .env.example

Phase 8: Tests (Day 8-9)
  8.1  conftest.py + fixtures
  8.2  Unit tests (services, utils)
  8.3  Integration tests (API endpoints)
  8.4  Worker task tests
  8.5  README.md

Phase 9: Polish (Day 9-10)
  9.1  Review all docstrings + type hints
  9.2  Optimize DB queries (N+1 checks)
  9.3  Final end-to-end test
  9.4  README finalize + sample curl requests
```

---

## SECTION 19: Cursor AI / Claude Code Prompts per Module

### Prompt 1 — Foundation Setup
```
Create a Python 3.12 FastAPI project with the following:
- pydantic-settings config.py reading from .env
- async SQLAlchemy 2.0 engine in core/database.py with get_async_session() dependency
- Redis connection pool in core/redis.py with get_redis() dependency
- structlog-based JSON logger in core/logging.py with request context binding
- Custom exception hierarchy in core/exceptions.py (see DESIGN.md Section 13)
- FastAPI exception handlers in core/error_handlers.py
Follow the folder structure in DESIGN.md Section 6.
All code must have type hints, docstrings, and structured logging calls.
```

### Prompt 2 — SQLAlchemy Models
```
Create all SQLAlchemy 2.0 ORM models for the CRM system.
Models: RawEmail, Ticket, Document, TicketTimeline, Notification, Agent.
Schema reference: DESIGN.md Section 3.
Use UUID primary keys (server_default=text("gen_random_uuid()")).
Use Mapped[] and mapped_column() (SQLAlchemy 2.0 style).
Include __tablename__, __repr__, all indexes as described in schema.
Use Python Enum classes for status/type fields.
```

### Prompt 3 — Pydantic Schemas
```
Create Pydantic v2 schemas for request/response for:
- EmailInboundRequest (with nested AttachmentSchema)
- TicketResponse, TicketListResponse (paginated)
- TicketStatusUpdateRequest
- TimelineResponse
- DocumentResponse
- HealthResponse, MetricsResponse
Use model_config = ConfigDict(from_attributes=True) for ORM compatibility.
All fields must have proper type hints and Field() validators where needed.
```

### Prompt 4 — Repository Layer
```
Create the repository layer.
Base: BaseRepository[ModelT] with async get_by_id, create, update, delete, list.
Specialized repos: RawEmailRepository, TicketRepository, DocumentRepository,
TimelineRepository, NotificationRepository.
See DESIGN.md Section 9 for specialized methods.
Use AsyncSession, avoid lazy loading (use selectinload/joinedload).
Each method must have a docstring and type hints.
```

### Prompt 5 — Email Ingestion Service + API
```
Create:
1. EmailService in app/services/email_service.py:
   - compute_idempotency_key(payload) → SHA-256 hash
   - ingest(payload) → persist RawEmail, check idempotency, return result
2. core/idempotency.py:
   - IdempotencyGuard using Redis SET NX with 24h TTL
3. POST /email/inbound endpoint in app/api/v1/email_inbound.py:
   - Validate request, check idempotency, persist, enqueue Celery task
   - Return 202 or 200 (duplicate)
4. Rate limiter middleware using Redis token bucket (100 req/min default).
Full type hints, docstrings, structured logging.
```

### Prompt 6 — Document Handling
```
Create the document handling layer:
1. adapters/storage/base.py — StorageAdapter ABC with save(file_bytes, filename) → path
2. adapters/storage/local.py — LocalStorageAdapter implementation
3. adapters/parser/base.py — DocumentParser ABC with parse(file_path) → ParsedDocument
4. adapters/parser/pdf_parser.py — pdfplumber-based PDF parser extracting name/dob/address/doc_number
5. core/security.py — compute_file_hash(bytes) → SHA-256 hex string
6. DocumentService — store attachment, compute hash, detect duplicate, trigger parse
Include virus scan simulation (random safe/quarantined with 5% quarantine rate in dev).
```

### Prompt 7 — Validation Engine
```
Create app/services/validation_service.py:
- ValidationRule ABC with validate(ticket, documents) → ValidationResult
- ValidationResult dataclass: passed: bool, severity: Severity, message: str
- Severity enum: HARD, SOFT, WARN
- Implement all rules from DESIGN.md Section 10
- ValidationEngine.run(ticket_id, session) → ValidationReport
- ValidationReport: overall_passed, results: list[ValidationResult]
- On HARD failure → set ticket status to rejected
- On SOFT failure → set ticket status to requires_manual_review
Use fuzzy string matching (fuzzywuzzy or rapidfuzz) for name/address comparison.
```

### Prompt 8 — Celery Pipeline
```
Create the full Celery pipeline in app/workers/:
1. celery_app.py — Celery factory, queue config, retry policies, Beat schedule
2. email_tasks.py — persist_raw_email task
3. document_tasks.py — extract_attachments, store_files, virus_scan, parse_documents
4. validation_tasks.py — extract_fields, detect_duplicates, run_validation
5. ticket_tasks.py — create_or_update_ticket, write_timeline_event, detect_priority, assign_ticket
6. notification_tasks.py — dispatch_notification
7. sla_tasks.py — check_sla_breaches (Beat, every 5 min)
Chain tasks using Celery canvas (.si() | .si() | ...).
Each task: max_retries=3, exponential backoff, on_failure writes TASK_FAILED timeline event.
Failed-after-retries → route to crm.dlq queue.
```

### Prompt 9 — Admin APIs + Metrics
```
Create admin API routes in app/api/v1/tickets.py:
- GET /tickets — paginated list with filters (status, priority, search query)
- GET /tickets/{id} — full ticket detail
- PATCH /tickets/{id}/status — manual status override with note
- GET /tickets/{id}/timeline — ordered timeline events
- GET /tickets/{id}/documents — documents with parsed fields
- POST /tickets/{id}/reprocess — reset ticket to received, re-enqueue pipeline
And in app/api/v1/health.py:
- GET /health — check DB + Redis + Celery connectivity
- GET /metrics — aggregate from Redis counters + DB query
Full pagination, filtering, error handling, type hints.
```

### Prompt 10 — Tests
```
Create the full test suite in tests/:
1. conftest.py — async DB session (in-memory SQLite), mock Redis, TestClient
2. Unit tests for ValidationService (all rules), DuplicateService, PriorityService
3. Integration tests for POST /email/inbound (happy path, duplicate, rate limit, invalid payload)
4. Integration tests for ticket admin APIs
5. Worker task tests using Celery eager mode
6. Fixtures: sample email JSON, sample PDF bytes, pre-seeded ticket objects
Use pytest-asyncio, factory_boy for fixtures.
Each test has a clear docstring explaining what it validates.
```

### Prompt 11 — Docker Setup
```
Create production-ready Docker setup:
1. docker/Dockerfile.api — multi-stage, Python 3.12-slim, non-root user, uvicorn
2. docker/Dockerfile.worker — same base, runs celery worker
3. docker-compose.yml — api, worker, beat, flower, postgres:16, redis:7
4. All services have healthchecks
5. api + worker depend_on postgres/redis with condition: service_healthy
6. .env.example with all variables from DESIGN.md Section 16
7. Makefile with: make up, make down, make migrate, make test, make shell
8. Volumes for postgres data and local file storage
```
