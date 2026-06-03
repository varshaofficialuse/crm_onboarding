# Email-Driven CRM Onboarding Automation System

A production-style **FastAPI + Celery + PostgreSQL + Redis** backend that ingests inbound emails, parses identity documents, validates user data, detects duplicates, manages onboarding tickets, and sends notifications asynchronously.

The system is designed to handle high-volume email onboarding workflows using an event-driven architecture and background workers.

---

# Assignment Objective

Build a backend system that automatically processes inbound emails and converts them into structured CRM onboarding tickets, including:

- Email ingestion
- Document handling
- Validation workflows
- Duplicate detection
- Ticket management
- SLA monitoring
- Notifications
- Reprocessing support

---

# Tech Stack

| Component        | Technology  |
| ---------------- | ----------- |
| API Layer        | FastAPI     |
| Database         | PostgreSQL  |
| Cache            | Redis       |
| Queue            | Celery      |
| Scheduler        | Celery Beat |
| Monitoring       | Flower      |
| ORM              | SQLAlchemy  |
| Validation       | Pydantic    |
| Containerization | Docker      |

---

# High-Level Architecture

```text
                    ┌──────────────┐
                    │ Inbound Email│
                    └──────┬───────┘
                           │
                           ▼
                    FastAPI API
                           │
                           ▼
                     PostgreSQL
                           │
                           ▼
                        Redis
                           │
                           ▼
                    Celery Queue
                           │
          ┌────────────────┼────────────────┐
          ▼                ▼                ▼
   Document Parse    Validation      Notifications
          │                │                │
          └────────────────┴────────────────┘
                           │
                           ▼
                     CRM Ticket
```

---

# Processing Pipeline

```text
POST /email/inbound
      │
      ▼
Store Raw Email
      │
      ▼
Extract Attachments
      │
      ▼
Virus Scan
      │
      ▼
Document Parsing
      │
      ▼
Field Extraction
      │
      ▼
Duplicate Detection
      │
      ▼
Validation Engine
      │
      ▼
Priority Detection
      │
      ▼
Agent Assignment
      │
      ▼
Notification
```

---

# Features

## Email Ingestion

- Inbound email API
- Concurrent request support
- Thread detection
- Idempotent processing

## Ticket Management

States:

```text
received
processing
awaiting_validation
approved
rejected
failed
requires_manual_review
```

## Document Handling

Supported formats:

- PDF
- JPG
- PNG

Features:

- File validation
- Size validation
- Metadata tracking
- SHA-256 deduplication
- Virus scan simulation

## Validation Engine

Hard Rules:

- Required document
- Valid file format
- Age validation
- Duplicate document
- Virus scan

Soft Rules:

- Duplicate user
- Name mismatch
- DOB mismatch
- Address mismatch

Results:

```text
Hard Failure -> rejected
Soft Failure -> requires_manual_review
```

## Duplicate Detection

Checks:

- Email
- Phone
- Document Number
- File Hash

## Notifications

Asynchronous notification pipeline:

- Onboarding received
- Validation succeeded
- Validation failed
- Missing documents
- Ticket approved
- Ticket rejected

## SLA Monitoring

Default SLA:

```text
24 Hours
```

Beat scheduler monitors breaches every 5 minutes.

## Reprocessing

Admins can trigger:

```http
POST /tickets/{id}/reprocess
```

---

# Project Structure

```text
app/
├── api/
│   └── v1/
├── services/
├── repositories/
├── workers/
├── adapters/
├── models/
├── schemas/
├── core/
└── utils/

tests/
├── unit/
└── integration/

alembic/
docker/
docs/
```

---

# Prerequisites

Install:

- Docker Desktop
- Python 3.11+
- Git

Verify:

```bash
docker --version
docker compose version
python3 --version
```

---

# First Time Setup

Clone:

```bash
git clone <repository-url>
cd crm_onboarding_backend
```

Create environment file:

```bash
 .env
```

Start containers:

```bash
docker compose up -d --build
```

Run migrations:

```bash
docker compose exec api alembic upgrade head
```

Verify services:

```bash
docker compose ps
```

---

# Environment Variables

Create `.env`

```env
# ==========================================================
# APPLICATION SETTINGS
# ==========================================================

# Application name shown in logs and metadata
APP_NAME=crm-onboarding

# Runtime environment
# local | dev | qa | staging | prod
ENVIRONMENT=local

# Enable verbose debugging and detailed error messages
# true for local development
# false for production
DEBUG=true

# Base prefix for all API routes
# Example: /api/v1/health
API_PREFIX=/api/v1


# ==========================================================
# POSTGRES DATABASE SETTINGS
# ==========================================================

# PostgreSQL username
POSTGRES_USER=crm

# PostgreSQL password
POSTGRES_PASSWORD=crm

# PostgreSQL database name
POSTGRES_DB=crm

# Main application database connection string
DATABASE_URL=postgresql+asyncpg://crm:crm@postgres:5432/crm

# Test database used by pytest
TEST_DATABASE_URL=sqlite+aiosqlite:///:memory:

# Number of permanent DB connections
DATABASE_POOL_SIZE=10

# Extra DB connections allowed during traffic spikes
DATABASE_MAX_OVERFLOW=20


# ==========================================================
# REDIS SETTINGS
# ==========================================================

# Redis used for:
# - Idempotency cache
# - Distributed locking
# - Fast lookups
REDIS_URL=redis://redis:6379/0

# Time (seconds) a processing lock remains active
# Prevents multiple workers processing same ticket
LOCK_TTL_SECONDS=300

# How long idempotency keys are stored
# Prevents duplicate email processing
IDEMPOTENCY_TTL_SECONDS=86400


# ==========================================================
# CELERY SETTINGS
# ==========================================================

# Queue broker used by Celery workers
CELERY_BROKER_URL=redis://redis:6379/1

# Where Celery stores task results
CELERY_RESULT_BACKEND=redis://redis:6379/2

# Run tasks immediately instead of queueing
# true => useful for unit tests
# false => production behavior
CELERY_TASK_ALWAYS_EAGER=false


# ==========================================================
# STORAGE SETTINGS
# ==========================================================

# Storage implementation
# local | s3
STORAGE_ADAPTER=local

# Folder where uploaded documents are stored
STORAGE_LOCAL_PATH=/app/uploads

# Maximum allowed attachment size (MB)
MAX_ATTACHMENT_SIZE_MB=10

# Allowed MIME types for uploaded documents
ALLOWED_MIME_TYPES=application/pdf,image/jpeg,image/png


# ==========================================================
# API PROTECTION / RATE LIMITING
# ==========================================================

# Maximum requests per second from a client IP
# Protects against abuse/spam
RATE_LIMIT_RPS=10


# ==========================================================
# BUSINESS RULES
# ==========================================================

# SLA deadline for onboarding tickets
# Example:
# Ticket received at 10 AM
# Must be processed before 10 AM next day
SLA_HOURS=24

# Domains treated as VIP customers
# Tickets from these domains can receive higher priority
VIP_DOMAINS=vip.example.com,enterprise.example.com


# ==========================================================
# NOTIFICATIONS
# ==========================================================

# Mock webhook endpoint used for testing notifications
# Replace with real notification service in production
WEBHOOK_URL=http://localhost/mock-webhook


# ==========================================================
# ADMIN SECURITY
# ==========================================================

# API key used to protect admin-only endpoints
# Generate:
# python3 -c "import secrets; print(secrets.token_urlsafe(32))"
ADMIN_API_KEY=change-this-admin-key


# ==========================================================
# LOGGING
# ==========================================================

# Logging level
# DEBUG | INFO | WARNING | ERROR
LOG_LEVEL=INFO
```

---

# Service URLs

| Service    | URL                                 |
| ---------- | ----------------------------------- |
| API Health | http://localhost:8000/api/v1/health |
| Swagger    | http://localhost:8000/docs          |
| ReDoc      | http://localhost:8000/redoc         |
| Flower     | http://localhost:5555               |

---

# API Endpoints

| Method | Endpoint                         | Description   |
| ------ | -------------------------------- | ------------- |
| POST   | `/api/v1/email/inbound`          | Ingest email  |
| GET    | `/api/v1/tickets`                | List tickets  |
| GET    | `/api/v1/tickets/{id}`           | Get ticket    |
| PATCH  | `/api/v1/tickets/{id}/status`    | Update status |
| GET    | `/api/v1/tickets/{id}/timeline`  | Timeline      |
| GET    | `/api/v1/tickets/{id}/documents` | Documents     |
| POST   | `/api/v1/tickets/{id}/reprocess` | Reprocess     |
| GET    | `/api/v1/health`                 | Health        |
| GET    | `/api/v1/metrics`                | Metrics       |

---

# End-to-End Test

Open Swagger:

```text
http://localhost:8000/docs
```

Test via Swagger UI:

The `/api/v1/email/inbound` endpoint shows a file upload widget automatically.
Fill in the form fields and attach PDF/JPG/PNG files directly from the browser.

Test via curl (multipart/form-data):

```bash
curl -X POST http://localhost:8000/api/v1/email/inbound \
  -F "sender_email=john@example.com" \
  -F "sender_name=John Doe" \
  -F "subject=Onboarding Application" \
  -F "body_text=Name: John Doe\nPhone: 9876543210\nAddress: Mumbai\nDOB: 01/01/1990" \
  -F "message_id=msg-001" \
  -F "files=@aadhaar.pdf"
```

Without attachments:

```bash
curl -X POST http://localhost:8000/api/v1/email/inbound \
  -F "sender_email=john@example.com" \
  -F "sender_name=John Doe" \
  -F "subject=Onboarding Application" \
  -F "body_text=Name: John Doe\nPhone: 9876543210\nAddress: Mumbai\nDOB: 01/01/1990" \
  -F "message_id=msg-001"
```

Expected:

```json
{
  "status": "accepted",
  "ticket_id": "<uuid>",
  "idempotency_key": "<sha256>",
  "message": "Email queued for processing"
}
```

---

# Running Tests

Create virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Install dependencies:

```bash
pip install -r requirements.txt
pip install -r requirements-dev.txt
```

Run:

```bash
pytest
```

Expected:

```text
All tests passing
```

---

# Logs

API:

```bash
docker compose logs -f api
```

Worker:

```bash
docker compose logs -f worker
```

Beat:

```bash
docker compose logs -f beat
```

Redis:

```bash
docker compose logs -f redis
```

Postgres:

```bash
docker compose logs -f postgres
```

---

# Troubleshooting

## Redis Not Connecting

```bash
docker compose logs redis
```

## Worker Not Processing

```bash
docker compose logs worker
```

## Beat Not Running

```bash
docker compose logs beat
```

## Reset Entire Environment

```bash
docker compose down -v
docker compose build --no-cache
docker compose up -d
```

## Re-run Migrations

```bash
docker compose exec api alembic upgrade head
```

---

# Key Design Decisions

## Why FastAPI?

- Async support
- High throughput
- Automatic Swagger docs

## Why Celery?

Heavy tasks should not block requests:

- Parsing
- Validation
- Notifications

## Why Redis?

- Celery Broker
- Idempotency cache
- Distributed locking

## Why PostgreSQL?

- ACID transactions
- JSONB support
- Indexing
- Full-text search

## Why Docker?

Consistent environment across:

- Development
- Testing
- Production

---

# Scalability

Designed for:

```text
10,000+ emails/day
```

Supports:

- Concurrent ingestion
- Queue backpressure
- Worker scaling
- Fault tolerance
- Retry policies
- Dead Letter Queue

---

# Assignment Coverage Checklist

✓ Email Ingestion

✓ Email Processing Pipeline

✓ Ticket Management

✓ Document Handling

✓ Document Parsing

✓ Validation Workflow

✓ Notification System

✓ Duplicate Detection

✓ Idempotent Processing

✓ High Volume Handling

✓ Failure Handling

✓ Ticket Timeline

✓ Email Thread Detection

✓ Rate Limiting

✓ Admin APIs

✓ SLA Monitoring

✓ Virus Scan Simulation

✓ Ticket Assignment Engine

✓ Priority Detection

✓ Reprocessing Engine

✓ Event Logging

✓ Search APIs

✓ Ticket Locking

✓ Processing Metrics

---

# Future Improvements

- Kubernetes Deployment
- Redis Sentinel
- S3 Storage
- Prometheus Metrics
- Grafana Dashboards
- OpenTelemetry Tracing
- OCR Integration
- Real Email Provider Integration

---

# Author Notes

This project demonstrates a complete asynchronous CRM onboarding workflow:

```text
Email
   ↓
Ingestion
   ↓
Document Processing
   ↓
Validation
   ↓
Ticket Creation
   ↓
Notification
```

and showcases FastAPI, Celery, Redis, PostgreSQL, Docker, validation engines, duplicate detection, idempotency, event-driven architecture, and scalable backend design.
