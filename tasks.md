# Email-Driven CRM Onboarding Automation System
# TASKS.md — Implementation Checklist & Work Breakdown

Status legend: `[ ]` = todo · `[~]` = in progress · `[x]` = done

---

## PHASE 1: Project Foundation

### 1.1 Project Scaffold
- [x] `TASK-001` Create project root directory structure per DESIGN.md Section 6
- [x] `TASK-002` Create `pyproject.toml` (project metadata, tool configs)
- [x] `TASK-003` Create `requirements.txt` (production dependencies)
- [x] `TASK-004` Create `requirements-dev.txt` (pytest, factory-boy, httpx, etc.)
- [x] `TASK-005` Create `pytest.ini` (asyncio mode, test paths, coverage config)
- [x] `TASK-006` Create `Makefile` (up, down, migrate, test, shell, lint)
- [x] `TASK-007` Create `.env.example` with all variables from DESIGN.md Section 16
- [x] `TASK-008` Create `.gitignore` (venv, .env, __pycache__, uploads/, *.pyc)

---

### 1.2 Configuration Layer
- [x] `TASK-009` Create `app/config.py`
  - Pydantic `Settings` class with all env vars
  - `@lru_cache` singleton accessor `get_settings()`
  - Nested models: `DatabaseSettings`, `RedisSettings`, `CelerySettings`, `StorageSettings`
  - Validates `STORAGE_ADAPTER` in `{'local', 's3'}`

---

### 1.3 Core Infrastructure
- [x] `TASK-010` Create `app/core/database.py` — async engine, session factory, `get_async_session`, `Base`
- [x] `TASK-011` Create `app/core/redis.py` — Redis pool, `get_redis`, `RedisLock`, `RedisIdempotencyStore`
- [x] `TASK-012` Create `app/core/logging.py` — structlog JSON, `bind_trace`, `get_logger`
- [x] `TASK-013` Create `app/core/exceptions.py` — full hierarchy: `NotFoundError`, `ValidationError`, `RateLimitExceededError`, `InvalidTransitionError`, etc.
- [x] `TASK-014` Create `app/core/error_handlers.py` — `AppException` → JSON, `RequestValidationError` → 422, unhandled → 500
- [x] `TASK-015` Create `app/core/security.py` — `compute_sha256`, `compute_file_hash`, `sanitize_filename`, `validate_mime_type`
- [x] `TASK-016` Create `app/core/idempotency.py` — `IdempotencyGuard`, Redis-first with DB fallback

---

### 1.4 SQLAlchemy Models
- [x] `TASK-017` `app/models/raw_email.py` — `RawEmail` with `message_id`, `in_reply_to`, `references_header`
- [x] `TASK-018` `app/models/ticket.py` — `Ticket` + `TicketStatus` / `TicketPriority` enums
- [x] `TASK-019` `app/models/document.py` — `Document` + `DocumentType` / `ScanStatus` enums; `onupdate=datetime.utcnow` (SQLite-compatible)
- [x] `TASK-020` `app/models/timeline.py` — `TicketTimeline` + full `TimelineEventType` enum (22 event types)
- [x] `TASK-021` `app/models/notification.py` — `Notification` + `NotificationStatus` / `NotificationChannel`
- [x] `TASK-022` `app/models/agent.py` — `Agent`
- [x] `TASK-023` `app/models/__init__.py` — exports all models including `ProcessingMetric`

---

### 1.5 Database Migrations
- [x] `TASK-024` `alembic/env.py` configured for async engine
- [x] `TASK-025` Initial migration `0001_initial_schema.py` created
- [x] `TASK-026` Migration SQL matches DESIGN.md Section 3
- [x] `TASK-027` `docker/entrypoint.sh` runs `alembic upgrade head` on startup

---

### 1.6 Docker Foundation
- [x] `TASK-028` `docker/Dockerfile.api` — Python 3.12-slim, non-root user
- [x] `TASK-029` `docker/Dockerfile.worker` — same base, celery command
- [x] `TASK-030` `docker-compose.yml` — postgres, redis, api, worker, beat, flower
- [x] `TASK-031` Healthchecks on all services
- [x] `TASK-032` `depends_on` with `condition: service_healthy`
- [x] `TASK-033` `docker-compose.test.yml` — isolated test DB + Redis

---

## PHASE 2: Pydantic Schemas

- [x] `TASK-034` `app/schemas/email_inbound.py` — `AttachmentSchema`, `EmailInboundRequest`, `EmailInboundResponse`
- [x] `TASK-035` `app/schemas/ticket.py` — `TicketResponse`, `TicketListResponse`, `TicketStatusUpdateRequest`, `ReprocessRequest`
- [x] `TASK-036` `app/schemas/document.py` — `DocumentResponse` with parsed fields
- [x] `TASK-037` `app/schemas/timeline.py` — `TimelineEventResponse`, `TimelineResponse`
- [x] `TASK-038` `app/schemas/notification.py` — `NotificationResponse`
- [x] `TASK-039` `app/schemas/health.py` — `HealthResponse`, `MetricsResponse`

---

## PHASE 3: Repository Layer

- [x] `TASK-040` `app/repositories/base.py` — `BaseRepository[ModelT]` with `get_by_id`, `create`, `update`, `delete`, `list`
- [x] `TASK-041` `app/repositories/raw_email_repo.py` — `get_by_idempotency_key`, `get_by_message_id`
- [x] `TASK-042` `app/repositories/ticket_repo.py` — `search` (SQLite ilike / PG full-text), `get_by_status`, `get_overdue_tickets`, `lock_ticket`, `unlock_ticket`, `get_by_email`, `get_by_phone`
- [x] `TASK-043` `app/repositories/document_repo.py` — `get_by_hash`, `get_by_ticket_id`, `get_by_doc_number`
- [x] `TASK-044` `app/repositories/timeline_repo.py` — `get_by_ticket_id`, `create_event`, `bulk_create`
- [x] `TASK-045` `app/repositories/notification_repo.py` — `get_pending`, `mark_sent`, `mark_failed` (UTC-aware)

---

## PHASE 4: Adapter Layer

### 4.1 Storage Adapters
- [x] `TASK-046` `app/adapters/storage/base.py` — `StorageAdapter` ABC
- [x] `TASK-047` `app/adapters/storage/local.py` — `LocalStorageAdapter` saving to `{path}/{ticket_id}/{filename}`

### 4.2 Document Parsers
- [x] `TASK-048` `app/adapters/parser/base.py` — `DocumentParser` ABC + `ParsedDocument` dataclass
- [x] `TASK-049` `app/adapters/parser/pdf_parser.py` — `PDFDocumentParser` using pdfplumber, regex for name/DOB/Aadhaar/PAN
- [x] `TASK-050` `app/adapters/parser/image_parser.py` — `ImageDocumentParser` using Pillow

### 4.3 Notifiers
- [x] `TASK-051` `app/adapters/notifier/base.py` — `Notifier` ABC
- [x] `TASK-052` `app/adapters/notifier/email_notifier.py` — `MockEmailNotifier` (structured log)
- [x] `TASK-053` `app/adapters/notifier/webhook_notifier.py` — `MockWebhookNotifier` (structured log)

---

## PHASE 5: Service Layer

- [x] `TASK-054` `app/services/email_service.py` — `compute_idempotency_key`, `validate_attachments`, `extract_body_fields` (name/phone/address/DOB/age), `ingest` with thread detection (FR-07) + duplicate linking (FR-42, FR-43)
- [x] `TASK-055` `app/services/document_service.py` — `store_attachment`, `compute_hash`, `check_duplicate`, `simulate_virus_scan`
- [x] `TASK-056` `app/services/parsing_service.py` — `parse_document` (PDF/image adapter selection)
- [x] `TASK-057` `app/services/duplicate_service.py` — `check_all` by email/phone/doc_number/doc_hash
- [x] `TASK-058` `app/services/validation_service.py` — all 9 rules with correct HARD/SOFT severities per DESIGN.md Section 10
- [x] `TASK-059` `app/services/ticket_service.py` — `create_from_email`, `update_status`, `transition_guard` (11 valid transitions), `reprocess` with None guard + always dispatches Celery task
- [x] `TASK-060` `app/services/priority_service.py` — `compute_priority` (urgent/high/medium/low)
- [x] `TASK-061` `app/services/assignment_service.py` — `assign` with `skip_locked` FOR UPDATE
- [x] `TASK-062` `app/services/notification_service.py` — `queue_notification` with DB persist + Celery dispatch
- [x] `TASK-063` `app/services/sla_service.py` — `set_deadline`, `check_all_breaches`, `mark_breach` (UTC-aware)

---

## PHASE 6: Celery Workers

- [x] `TASK-064` `app/workers/celery_app.py` — 7 queues, task routes, Beat schedule (SLA every 5min, metrics every 1h, DLQ every 15min)
- [x] `TASK-065` `app/workers/email_tasks.py` — `persist_raw_email` + `process_email` chain dispatcher
- [x] `TASK-066` `app/workers/document_tasks.py` — `extract_attachments`, `run_virus_scan`, `parse_documents`, `parse_document`
- [x] `TASK-067` `app/workers/validation_tasks.py` — `extract_fields` (enriches ticket from parsed docs), `detect_duplicates` (sets `parent_ticket_id`), `run_validation` (writes VALIDATION_STARTED/COMPLETED events)
- [x] `TASK-068` `app/workers/ticket_tasks.py` — `create_or_update_ticket`, `write_timeline_event`, `detect_priority`, `assign_ticket`
- [x] `TASK-069` `app/workers/notification_tasks.py` — `send_notification` dispatches `MockEmailNotifier` + `MockWebhookNotifier`, marks sent, writes NOTIFICATION_SENT/FAILED timeline events
- [x] `TASK-070` `app/workers/sla_tasks.py` — `check_sla_breaches`, `aggregate_metrics` (upserts `processing_metrics`), `monitor_dlq`
- [x] `TASK-071` Full pipeline chain wired in `process_email` task

---

## PHASE 7: API Layer

- [x] `TASK-072` `app/main.py` — `create_app()` with CORS, RequestId, RateLimiter middleware, lifespan logging
- [x] `TASK-073` `app/api/middleware/rate_limiter.py` — per-IP per-second bucket; returns HTTP 429 JSON + `Retry-After` header (no exception raised)
- [x] `TASK-074` `app/api/middleware/request_id.py` — `trace_id` UUID, `X-Request-ID` header, structlog bind
- [x] `TASK-075` `app/api/v1/email_inbound.py` — `POST /email/inbound` → 202/200, idempotency, validation
- [x] `TASK-076` `app/api/v1/tickets.py` — all 6 ticket endpoints with `NotFoundError` for missing tickets
- [x] `TASK-077` `app/api/v1/health.py` — `GET /health` (DB+Redis+Celery probe), `GET /metrics` (live DB counters + avg_processing_ms + queue_depths)
- [x] `TASK-078` `app/api/router.py` — aggregates email, tickets, health routers
- [x] `TASK-079` `app/dependencies.py` — DI factories for all 11 services

---

## PHASE 8: Utilities

- [x] `TASK-080` `app/utils/hashing.py` — `sha256_hex`
- [x] `TASK-081` `app/utils/date_utils.py` — `compute_age`, `is_over_18`
- [x] `TASK-082` `app/utils/text_utils.py` — `fuzzy_match` via rapidfuzz

---

## PHASE 9: Tests

- [x] `TASK-083` `tests/conftest.py` — per-test SQLite engine, `app` + `client` fixtures, rate limiter bucket reset
- [x] `TASK-084` `tests/fixtures/` — sample emails (valid/duplicate/missing/reply JSON) + sample PDFs
- [x] `TASK-085` `tests/unit/services/test_validation_service.py` — 14 tests covering all rules + full engine
- [x] `TASK-086` `tests/unit/services/test_duplicate_service.py` — 5 tests (email/phone/hash/number/clean)
- [x] `TASK-087` `tests/unit/services/test_priority_service.py` — missing docs/urgent/VIP/medium/low cases
- [x] `TASK-088` `tests/integration/api/test_email_inbound.py` — 8 tests including 202/200/422/429
- [x] `TASK-089` `tests/integration/api/test_tickets.py` — 11 tests covering all 6 endpoints + search + filter
- [x] `TASK-090` `tests/integration/api/test_health.py` — 7 tests covering health structure + metrics counters
- [x] `TASK-091` `tests/integration/workers/test_email_tasks.py` — idempotency, ticket creation, retry policy
- [x] `TASK-092` `tests/integration/workers/test_validation_tasks.py` — happy path, DLQ routing, all rule scenarios

**Additional test files added beyond spec:**
- [x] `tests/unit/services/test_ticket_service.py` — 11 tests (transition_guard, update_status, create_from_email, reprocess)
- [x] `tests/unit/services/test_document_service.py` — 8 tests (hash, store, virus scan)
- [x] `tests/unit/services/test_sla_service.py` — 6 tests (breach detection, mark_breach, full flow)
- [x] `tests/unit/services/test_notification_service.py` — 4 tests (queue, subject, body, multiple)
- [x] `tests/unit/services/test_assignment_service.py` — 5 tests (assign, no agents, full, inactive, load balancing)
- [x] `tests/integration/workers/test_document_tasks.py` — retry policy + virus scan + extract
- [x] `tests/integration/workers/test_ticket_tasks.py` — priority detection, assignment, missing ticket
- [x] `tests/integration/workers/test_notification_tasks.py` — notification created, sent, multi-event
- [x] `tests/integration/workers/test_sla_tasks.py` — overdue detection, already breached, approved exclusion

---

## PHASE 10: Documentation & Delivery

- [x] `TASK-093` `README.md` — system overview, quick start, test instructions, extension guides
- [x] `TASK-094` `docs/sample_requests.http` — all 8 endpoints with payloads
- [x] `TASK-095` Docker smoke test — `docker-compose up` brings API on :8000, Flower on :5555

---

## Progress Tracking

| Phase | Tasks | Done | Status |
|---|---|---|---|
| Phase 1: Foundation | TASK-001 to TASK-033 | 33/33 | ✅ Complete |
| Phase 2: Schemas | TASK-034 to TASK-039 | 6/6 | ✅ Complete |
| Phase 3: Repositories | TASK-040 to TASK-045 | 6/6 | ✅ Complete |
| Phase 4: Adapters | TASK-046 to TASK-053 | 8/8 | ✅ Complete |
| Phase 5: Services | TASK-054 to TASK-063 | 10/10 | ✅ Complete |
| Phase 6: Workers | TASK-064 to TASK-071 | 8/8 | ✅ Complete |
| Phase 7: API Layer | TASK-072 to TASK-079 | 8/8 | ✅ Complete |
| Phase 8: Utils | TASK-080 to TASK-082 | 3/3 | ✅ Complete |
| Phase 9: Tests | TASK-083 to TASK-092 | 10/10 + 9 bonus | ✅ Complete |
| Phase 10: Docs | TASK-093 to TASK-095 | 3/3 | ✅ Complete |
| **TOTAL** | **95 + 9 bonus** | **104/95** | ✅ **All Complete** |

---

## Gap Fixes Applied (post-spec audit)

| # | Gap | Fix Applied |
|---|---|---|
| G-01 | Rate limiter raised exception → middleware crash, wrong status | Returns `JSONResponse(429)` + `Retry-After` header |
| G-02 | `parent_ticket_id` never set on duplicate submissions (FR-42) | `email_service.ingest` calls `DuplicateService` and sets field |
| G-03 | `DUPLICATE_DETECTED` timeline event missing on ingest (FR-43) | Added in `email_service.ingest` |
| G-04 | `GET /tickets/{id}` 404 used `HTTPException` not custom `NotFoundError` | Replaced with `raise NotFoundError(...)` |
| G-05 | `extract_fields` worker was a passthrough stub | Now enriches ticket from parsed document fields (FR-20) |
| G-06 | `send_notification` never called notifier adapters | Now calls `MockEmailNotifier` + `MockWebhookNotifier` |
| G-07 | `sla_service` / `notification_repo` / `ticket_repo` used `datetime.utcnow()` | All replaced with `datetime.now(UTC)` |
| G-08 | `metrics_service` always returned `avg_processing_ms=None` | Now computes from `julianday(updated_at - created_at)` |
| G-09 | `metrics_service` `validation_failures` only counted rejected | Now includes `requires_manual_review` |
| G-10 | `email_service.extract_body_fields` had no DOB extraction (FR-03) | Added DOB/age parsing with multi-format support |
| G-11 | `email_service.ingest` never passed `user_dob`/`user_age` to ticket | Added to `TicketRepository.create` call |
| G-12 | Email thread detection code (FR-07) compiled but `parent_ticket_id_from_thread` unused | Now wired into ticket creation |
| G-13 | `reprocess` in `ticket_service` had no `None` guard on ticket lookup | Added `if ticket is None: raise ValidationError` |
| G-14 | `reprocess` only dispatched Celery when not eager — silently skipped in tests | Now always calls `process_email.delay` |
| G-15 | `main.py` missing CORS middleware (TASK-072) | Added `CORSMiddleware` |
| G-16 | `health.py` celery status was hardcoded `"configured"` | Now probes via `celery_app.control.inspect()` |
| G-17 | `processing_metrics` table never written to | Added `aggregate_metrics` Beat task (hourly upsert) |
| G-18 | `aggregate_metrics` not in Beat schedule | Added to `celery_app.py` beat_schedule |
| G-19 | `Document.updated_at` used `onupdate=text("NOW()")` (SQLite crash) | Changed to `onupdate=datetime.utcnow` |
| G-20 | `tasks.md` showed 0/95 tasks done | Updated to reflect all 95 completed |
