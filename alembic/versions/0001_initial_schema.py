"""initial_schema
Revision ID: 0001
Revises:
Create Date: 2026-05-31
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA_SQL = r"""
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TYPE ticket_status AS ENUM ('received', 'processing', 'awaiting_validation', 'approved', 'rejected', 'failed', 'requires_manual_review');
CREATE TYPE ticket_priority AS ENUM ('low', 'medium', 'high', 'urgent');
CREATE TYPE document_type AS ENUM ('aadhaar', 'pan', 'passport', 'other');
CREATE TYPE scan_status AS ENUM ('pending', 'scanning', 'safe', 'quarantined');
CREATE TYPE timeline_event_type AS ENUM ('EMAIL_RECEIVED', 'TICKET_CREATED', 'TICKET_UPDATED', 'DOCUMENT_UPLOADED', 'DOCUMENT_PARSED', 'DOCUMENT_QUARANTINED', 'VALIDATION_STARTED', 'VALIDATION_COMPLETED', 'VALIDATION_FAILED', 'DUPLICATE_DETECTED', 'STATUS_UPDATED', 'PRIORITY_UPDATED', 'TICKET_ASSIGNED', 'NOTIFICATION_QUEUED', 'NOTIFICATION_SENT', 'NOTIFICATION_FAILED', 'REPROCESS_TRIGGERED', 'SLA_BREACHED', 'TASK_FAILED', 'TASK_RETRIED', 'LOCK_ACQUIRED', 'LOCK_RELEASED');
CREATE TYPE notification_status AS ENUM ('queued', 'sent', 'failed');
CREATE TYPE notification_channel AS ENUM ('email', 'webhook');

CREATE TABLE raw_emails (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    idempotency_key VARCHAR(64) UNIQUE NOT NULL,
    sender_email VARCHAR(255) NOT NULL,
    sender_name VARCHAR(255),
    subject TEXT,
    body_text TEXT,
    body_html TEXT,
    raw_payload JSONB NOT NULL,
    received_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    message_id VARCHAR(500),
    in_reply_to VARCHAR(500),
    references_header TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_raw_emails_idempotency ON raw_emails(idempotency_key);
CREATE INDEX idx_raw_emails_sender ON raw_emails(sender_email);
CREATE INDEX idx_raw_emails_message_id ON raw_emails(message_id);
CREATE INDEX idx_raw_emails_in_reply_to ON raw_emails(in_reply_to);

CREATE TABLE agents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(255) NOT NULL,
    email VARCHAR(255) UNIQUE NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    current_load INTEGER NOT NULL DEFAULT 0,
    max_load INTEGER NOT NULL DEFAULT 20,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE tickets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    raw_email_id UUID NOT NULL REFERENCES raw_emails(id),
    status ticket_status NOT NULL DEFAULT 'received',
    priority ticket_priority NOT NULL DEFAULT 'medium',
    user_name VARCHAR(255),
    user_email VARCHAR(255),
    user_phone VARCHAR(50),
    user_address TEXT,
    user_dob DATE,
    user_age INTEGER,
    assigned_agent_id UUID REFERENCES agents(id),
    sla_deadline TIMESTAMPTZ,
    sla_breached BOOLEAN NOT NULL DEFAULT FALSE,
    parent_ticket_id UUID REFERENCES tickets(id),
    is_duplicate BOOLEAN NOT NULL DEFAULT FALSE,
    locked_by VARCHAR(255),
    locked_at TIMESTAMPTZ,
    processing_attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    extra_metadata JSONB DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_tickets_status ON tickets(status);
CREATE INDEX idx_tickets_user_email ON tickets(user_email);
CREATE INDEX idx_tickets_user_phone ON tickets(user_phone);
CREATE INDEX idx_tickets_created_at ON tickets(created_at DESC);
CREATE INDEX idx_tickets_sla ON tickets(sla_deadline) WHERE sla_breached = FALSE;
CREATE INDEX idx_tickets_parent ON tickets(parent_ticket_id);
CREATE INDEX idx_tickets_search ON tickets USING GIN(to_tsvector('english', coalesce(user_name,'') || ' ' || coalesce(user_email,'') || ' ' || coalesce(user_phone,'')));

CREATE TABLE documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ticket_id UUID NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    file_name VARCHAR(500) NOT NULL,
    file_path VARCHAR(1000) NOT NULL,
    file_hash VARCHAR(64) NOT NULL,
    file_size BIGINT NOT NULL,
    mime_type VARCHAR(100) NOT NULL,
    document_type document_type NOT NULL DEFAULT 'other',
    scan_status scan_status NOT NULL DEFAULT 'pending',
    parsed_name VARCHAR(255),
    parsed_dob DATE,
    parsed_address TEXT,
    parsed_doc_number VARCHAR(100),
    parsed_data JSONB DEFAULT '{}',
    is_duplicate BOOLEAN NOT NULL DEFAULT FALSE,
    duplicate_of UUID REFERENCES documents(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE UNIQUE INDEX idx_documents_hash ON documents(file_hash);
CREATE INDEX idx_documents_ticket ON documents(ticket_id);
CREATE INDEX idx_documents_doc_number ON documents(parsed_doc_number);
CREATE INDEX idx_documents_scan_status ON documents(scan_status);

CREATE TABLE ticket_timeline (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ticket_id UUID NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    event_type timeline_event_type NOT NULL,
    actor VARCHAR(255),
    metadata JSONB DEFAULT '{}',
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_timeline_ticket ON ticket_timeline(ticket_id, occurred_at DESC);
CREATE INDEX idx_timeline_event_type ON ticket_timeline(event_type);

CREATE TABLE notifications (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ticket_id UUID NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    channel notification_channel NOT NULL,
    recipient VARCHAR(500) NOT NULL,
    subject VARCHAR(500),
    body TEXT,
    status notification_status NOT NULL DEFAULT 'queued',
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    sent_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_notifications_ticket ON notifications(ticket_id);
CREATE INDEX idx_notifications_status ON notifications(status);

CREATE TABLE processing_metrics (
    id SERIAL PRIMARY KEY,
    metric_date DATE NOT NULL DEFAULT CURRENT_DATE,
    emails_received INTEGER NOT NULL DEFAULT 0,
    tickets_created INTEGER NOT NULL DEFAULT 0,
    tickets_approved INTEGER NOT NULL DEFAULT 0,
    tickets_rejected INTEGER NOT NULL DEFAULT 0,
    validation_failures INTEGER NOT NULL DEFAULT 0,
    duplicates_detected INTEGER NOT NULL DEFAULT 0,
    avg_processing_ms FLOAT,
    sla_breaches INTEGER NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(metric_date)
);
"""


def _execute_sql_script(sql: str) -> None:
    statements = [statement.strip() for statement in sql.split(";") if statement.strip()]

    for statement in statements:
        op.execute(statement)


def upgrade():
    _execute_sql_script(SCHEMA_SQL)


def downgrade():
    op.execute(
        "DROP TABLE IF EXISTS processing_metrics, notifications, ticket_timeline, documents, tickets, agents, raw_emails CASCADE"
    )

    op.execute("DROP TYPE IF EXISTS notification_channel CASCADE")
    op.execute("DROP TYPE IF EXISTS notification_status CASCADE")
    op.execute("DROP TYPE IF EXISTS timeline_event_type CASCADE")
    op.execute("DROP TYPE IF EXISTS scan_status CASCADE")
    op.execute("DROP TYPE IF EXISTS document_type CASCADE")
    op.execute("DROP TYPE IF EXISTS ticket_priority CASCADE")
    op.execute("DROP TYPE IF EXISTS ticket_status CASCADE")