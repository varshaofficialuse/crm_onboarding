"""Integration tests for /health and /metrics endpoints."""
import pytest


@pytest.mark.asyncio
async def test_health_returns_200(client):
    r = await client.get("/api/v1/health")
    assert r.status_code == 200


@pytest.mark.asyncio
async def test_health_response_structure(client):
    """Health response must contain all required fields."""
    r = await client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    for field in ("status", "database", "redis", "celery", "timestamp"):
        assert field in body, f"Missing field: {field}"


@pytest.mark.asyncio
async def test_health_database_connected(client):
    """Database must report connected in test environment."""
    r = await client.get("/api/v1/health")
    assert r.json()["database"] == "connected"


@pytest.mark.asyncio
async def test_metrics_returns_200(client):
    r = await client.get("/api/v1/metrics")
    assert r.status_code == 200


@pytest.mark.asyncio
async def test_metrics_response_structure(client):
    """Metrics response must contain all required counter fields."""
    r = await client.get("/api/v1/metrics")
    assert r.status_code == 200
    body = r.json()
    for field in (
        "emails_received_today",
        "tickets_created_today",
        "tickets_approved_today",
        "tickets_rejected_today",
        "validation_failures_today",
        "duplicates_detected_today",
        "sla_breaches_today",
        "queue_depths",
    ):
        assert field in body, f"Missing metrics field: {field}"


@pytest.mark.asyncio
async def test_metrics_zero_on_empty_db(client):
    """Fresh test DB should return 0 for all counters."""
    r = await client.get("/api/v1/metrics")
    body = r.json()
    assert body["tickets_created_today"] == 0
    assert body["tickets_approved_today"] == 0
    assert body["duplicates_detected_today"] == 0
    assert body["sla_breaches_today"] == 0


@pytest.mark.asyncio
async def test_metrics_increments_after_ingest(client):
    """After ingesting an email, emails_received_today should be >= 1."""
    await client.post("/api/v1/email/inbound", data={
        "sender_email": "metrics@example.com",
        "sender_name": "Metrics User",
        "subject": "Metrics Test",
        "body_text": "Name: Metrics User\nPhone: 9000000099",
    })
    r = await client.get("/api/v1/metrics")
    assert r.json()["emails_received_today"] >= 1
