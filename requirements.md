# Email-Driven CRM Onboarding Automation System
# REQUIREMENTS.md — Functional & Non-Functional Requirements

---

## 1. Project Overview

**System Name:** Email-Driven CRM Onboarding Automation System
**Purpose:** Accept inbound emails, extract user identity data, parse attached documents, validate consistency, and create structured CRM onboarding tickets with full lifecycle management.

---

## 2. Functional Requirements

### 2.1 Email Ingestion

| ID | Requirement | Priority |
|---|---|---|
| FR-01 | System MUST accept inbound emails via `POST /email/inbound` | P0 |
| FR-02 | Each email payload MAY contain text body, HTML body, and file attachments | P0 |
| FR-03 | System MUST extract: name, email, phone, address from email body | P0 |
| FR-04 | System MUST support concurrent email ingestion without data corruption | P0 |
| FR-05 | System MUST process email ingestion as non-blocking (async via Celery) | P0 |
| FR-06 | System MUST handle unstructured email body formats | P1 |
| FR-07 | System MUST detect email thread replies and link to original ticket | P1 |
| FR-08 | System MUST persist the full raw email payload for auditability | P0 |

### 2.2 Attachment & Document Handling

| ID | Requirement | Priority |
|---|---|---|
| FR-09 | System MUST accept attachments: PDF, JPG, PNG only | P0 |
| FR-10 | System MUST enforce maximum attachment size (default: 10 MB per file) | P0 |
| FR-11 | System MUST store attachments in local storage with path recorded in DB | P0 |
| FR-12 | Storage layer MUST be abstracted to support future S3 migration | P1 |
| FR-13 | System MUST compute SHA-256 hash of each file for deduplication | P0 |
| FR-14 | System MUST reject duplicate documents (same hash) across all tickets | P0 |
| FR-15 | System MUST run a simulated virus scan on each attachment | P1 |
| FR-16 | Quarantined files MUST be flagged and ticket moved to `failed` | P1 |

### 2.3 Document Parsing (OCR / Field Extraction)

| ID | Requirement | Priority |
|---|---|---|
| FR-17 | System MUST extract: name, DOB, address, document_number from PDFs | P0 |
| FR-18 | System MUST extract fields from Aadhaar and PAN card documents | P0 |
| FR-19 | Extracted fields MUST be stored against the document record | P0 |
| FR-20 | System MUST compare extracted fields against email-provided data | P0 |
| FR-21 | Low-confidence parsed results MUST move ticket to `requires_manual_review` | P1 |

### 2.4 Ticket Management

| ID | Requirement | Priority |
|---|---|---|
| FR-22 | Each unique email MUST create exactly one onboarding ticket | P0 |
| FR-23 | Ticket MUST support states: `received`, `processing`, `awaiting_validation`, `approved`, `rejected`, `failed`, `requires_manual_review` | P0 |
| FR-24 | Only valid state transitions MUST be allowed (see state machine in DESIGN.md) | P0 |
| FR-25 | Ticket MUST record: user_name, user_email, user_phone, user_address, user_dob, user_age | P0 |
| FR-26 | Admin MUST be able to manually update ticket status | P1 |
| FR-27 | Admin MUST be able to trigger reprocessing of any non-approved ticket | P1 |

### 2.5 Validation Workflow

| ID | Requirement | Priority |
|---|---|---|
| FR-28 | System MUST validate: required document presence | P0 |
| FR-29 | System MUST validate: document format (PDF/JPG/PNG) | P0 |
| FR-30 | System MUST detect: duplicate user (same email OR phone already approved) | P0 |
| FR-31 | System MUST detect: duplicate document (same file hash) | P0 |
| FR-32 | System MUST validate: name match between email and parsed document (fuzzy ≥ 80%) | P0 |
| FR-33 | System MUST validate: DOB consistency (email vs document) | P0 |
| FR-34 | System MUST validate: age ≥ 18 (computed from DOB) | P0 |
| FR-35 | System SHOULD validate: address consistency (email vs Aadhaar) | P2 |
| FR-36 | Hard validation failures MUST move ticket to `rejected` | P0 |
| FR-37 | Soft validation failures MUST move ticket to `requires_manual_review` | P0 |

### 2.6 Duplicate Detection

| ID | Requirement | Priority |
|---|---|---|
| FR-38 | System MUST detect duplicates by: email address | P0 |
| FR-39 | System MUST detect duplicates by: phone number | P0 |
| FR-40 | System MUST detect duplicates by: document number | P0 |
| FR-41 | System MUST detect duplicates by: document file hash | P0 |
| FR-42 | Duplicate submissions MUST be linked to the original ticket (parent_ticket_id) | P0 |
| FR-43 | Duplicate detection MUST add a timeline event `DUPLICATE_DETECTED` | P0 |

### 2.7 Idempotency

| ID | Requirement | Priority |
|---|---|---|
| FR-44 | Repeated submission of same email MUST NOT create multiple tickets | P0 |
| FR-45 | Idempotency key MUST be computed as SHA-256(sender + subject + body + attachment_hashes) | P0 |
| FR-46 | Repeated submission MUST return `200 OK` with existing ticket_id | P0 |
| FR-47 | Idempotency state MUST be stored in Redis (TTL: 24h) AND in DB | P0 |

### 2.8 Ticket Timeline / Event Log

| ID | Requirement | Priority |
|---|---|---|
| FR-48 | Every significant system action MUST create a timeline event | P0 |
| FR-49 | Required events: EMAIL_RECEIVED, TICKET_CREATED, DOCUMENT_UPLOADED, DOCUMENT_PARSED, VALIDATION_STARTED, VALIDATION_COMPLETED, NOTIFICATION_SENT, STATUS_UPDATED | P0 |
| FR-50 | Timeline events MUST be immutable (append-only) | P0 |
| FR-51 | Each event MUST record: event_type, actor, metadata (JSON), occurred_at | P0 |

### 2.9 Notification System

| ID | Requirement | Priority |
|---|---|---|
| FR-52 | Notifications MUST be sent for: ticket received, documents processed, validation passed/failed, documents missing, ticket rejected/approved | P0 |
| FR-53 | Notification dispatch MUST be asynchronous (Celery queue) | P0 |
| FR-54 | System MUST support email channel (mock SMTP in dev) | P0 |
| FR-55 | System MUST support webhook channel (mock HTTP in dev) | P1 |
| FR-56 | Failed notifications MUST be retried up to 3 times | P0 |

### 2.10 Admin APIs

| ID | Requirement | Priority |
|---|---|---|
| FR-57 | `GET /tickets` — paginated list with filters by status, priority, search | P0 |
| FR-58 | `GET /tickets/{id}` — full ticket detail | P0 |
| FR-59 | `PATCH /tickets/{id}/status` — manual status override | P0 |
| FR-60 | `GET /tickets/{id}/timeline` — ordered event log | P0 |
| FR-61 | `GET /tickets/{id}/documents` — document list with parsed fields | P0 |
| FR-62 | `POST /tickets/{id}/reprocess` — trigger pipeline rerun | P0 |
| FR-63 | `GET /health` — system health check | P0 |
| FR-64 | `GET /metrics` — processing statistics | P1 |

### 2.11 Search

| ID | Requirement | Priority |
|---|---|---|
| FR-65 | System MUST support searching tickets by: name, email, phone, document_number, status | P1 |
| FR-66 | Search MUST use PostgreSQL full-text search (GIN index) | P1 |

### 2.12 SLA Monitoring

| ID | Requirement | Priority |
|---|---|---|
| FR-67 | Each ticket MUST have a configurable SLA deadline (default: 24h from receipt) | P1 |
| FR-68 | System MUST detect and flag SLA breaches via a periodic Celery Beat job | P1 |
| FR-69 | SLA breach MUST create a `SLA_BREACHED` timeline event | P1 |
| FR-70 | Breached tickets MUST have `sla_breached = true` in DB | P1 |

### 2.13 Ticket Priority & Assignment

| ID | Requirement | Priority |
|---|---|---|
| FR-71 | System MUST auto-assign priority: low/medium/high/urgent | P1 |
| FR-72 | Priority MUST consider: missing documents, VIP email domains, repeat submissions | P1 |
| FR-73 | System MUST auto-assign ticket to an available agent by load balancing | P2 |
| FR-74 | Assignment MUST consider: current agent load vs max_load | P2 |

### 2.14 Ticket Locking

| ID | Requirement | Priority |
|---|---|---|
| FR-75 | A ticket being processed by a worker MUST be locked via Redis | P0 |
| FR-76 | Lock TTL MUST be 300 seconds (configurable) | P0 |
| FR-77 | Another worker MUST NOT process a locked ticket | P0 |

### 2.15 Reprocessing Engine

| ID | Requirement | Priority |
|---|---|---|
| FR-78 | Admin MUST be able to trigger reprocessing via `POST /tickets/{id}/reprocess` | P0 |
| FR-79 | Reprocessing MUST reset ticket to `received` and re-enqueue full pipeline | P0 |
| FR-80 | Reprocessing MUST create a `REPROCESS_TRIGGERED` timeline event | P0 |

---

## 3. Non-Functional Requirements

### 3.1 Performance

| ID | Requirement | Target |
|---|---|---|
| NFR-01 | Email ingestion endpoint response time | < 200ms (p99) |
| NFR-02 | End-to-end ticket processing time (no virus/OCR delay) | < 30 seconds |
| NFR-03 | Sustained email volume | 10,000 emails/day (~7/min average) |
| NFR-04 | Burst handling | 100 emails/minute without data loss |
| NFR-05 | Admin API response time | < 500ms (p99) |

### 3.2 Reliability

| ID | Requirement | Target |
|---|---|---|
| NFR-06 | No email lost on worker crash (Celery task acknowledgement) | 100% |
| NFR-07 | Failed tasks retried before DLQ routing | 3 attempts |
| NFR-08 | Idempotent processing — no duplicate tickets on replay | 100% |
| NFR-09 | Database transactions are ACID-compliant | 100% |
| NFR-10 | System recovers from Redis restart without data loss | Yes (DB fallback) |

### 3.3 Scalability

| ID | Requirement |
|---|---|
| NFR-11 | Celery workers MUST be horizontally scalable (add replicas) |
| NFR-12 | API instances MUST be horizontally scalable (stateless) |
| NFR-13 | Queue depth MUST be monitorable via Flower + /metrics |
| NFR-14 | Database connection pool MUST be configurable |

### 3.4 Security

| ID | Requirement |
|---|---|
| NFR-15 | File uploads sanitized — only allowed MIME types accepted |
| NFR-16 | File size limits enforced at API layer |
| NFR-17 | All secrets loaded from environment variables, never hardcoded |
| NFR-18 | Docker containers run as non-root user |
| NFR-19 | Simulated virus scan on every attachment |
| NFR-20 | Rate limiting on `/email/inbound` to prevent abuse |

### 3.5 Maintainability

| ID | Requirement |
|---|---|
| NFR-21 | All code MUST have type hints |
| NFR-22 | All public methods MUST have docstrings |
| NFR-23 | Business logic MUST be in service layer, not in API handlers or tasks |
| NFR-24 | All logs MUST be structured JSON |
| NFR-25 | Repository layer MUST be the only layer that touches the DB |
| NFR-26 | Storage, parser, and notifier adapters MUST be swappable without business logic changes |

### 3.6 Observability

| ID | Requirement |
|---|---|
| NFR-27 | `GET /health` MUST verify DB, Redis, and Celery connectivity |
| NFR-28 | `GET /metrics` MUST expose processing counters and avg times |
| NFR-29 | Celery Flower MUST be accessible for queue monitoring |
| NFR-30 | All log entries MUST include: timestamp, level, logger, event, trace_id |

### 3.7 Testability

| ID | Requirement |
|---|---|
| NFR-31 | Minimum 70% test coverage on service and repository layers |
| NFR-32 | All Celery tasks MUST be testable in eager mode |
| NFR-33 | Integration tests MUST use a dedicated test database (not production) |
| NFR-34 | All fixtures MUST be isolated per test (no shared state) |

---

## 4. Tech Stack Requirements (Mandatory)

| Component | Technology | Version |
|---|---|---|
| Language | Python | 3.12 |
| API Framework | FastAPI | latest stable |
| ORM | SQLAlchemy | 2.0+ |
| Migrations | Alembic | latest |
| Validation | Pydantic | v2 |
| Task Queue | Celery | latest |
| Message Broker | Redis | 7.x |
| Database | PostgreSQL | 16.x |
| Containerisation | Docker + Docker Compose | latest |
| Testing | Pytest | latest |
| PDF Parsing | pdfplumber | latest |
| Image Processing | Pillow | latest |
| Fuzzy Matching | rapidfuzz | latest |
| Structured Logging | structlog | latest |

---

## 5. Constraints

- All storage must be local filesystem by default (S3 must be swappable via config)
- No external email provider required — email ingestion via API only
- No real virus scanning required — simulation is sufficient
- No real OCR model required — pattern-matching on structured test PDFs is acceptable
- System must run fully offline via `docker-compose up`
- All sensitive data (keys, passwords) must be in `.env` file only

---

## 6. Out of Scope (for this assignment)

- Authentication / JWT / OAuth on admin APIs
- Real SMTP email sending
- Real S3 storage
- Real virus scanning (ClamAV etc.)
- Frontend / UI
- Multi-tenancy
- Full NLP-based document parsing (regex/pattern-matching is sufficient)
- SMS notifications
