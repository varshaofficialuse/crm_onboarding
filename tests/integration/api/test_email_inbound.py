"""
Integration tests for POST /api/v1/email/inbound (multipart/form-data).

All requests now use data= (form fields) + files= (UploadFile) instead of json=.
"""
import pytest

# ---------------------------------------------------------------------------
# Base form data (no attachments)
# ---------------------------------------------------------------------------

BASE_DATA = {
    "sender_email": "john@example.com",
    "sender_name": "John Doe",
    "subject": "Onboarding",
    "body_text": "Name: John Doe\nPhone: 9876543210\nAddress: 123 Main St",
}

VALID_PDF_BYTES = b"%PDF-1.4 fake pdf content"


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_valid_inbound_returns_202(client):
    """A fresh valid email submission returns 202 Accepted."""
    r = await client.post("/api/v1/email/inbound", data=BASE_DATA)
    assert r.status_code == 202
    body = r.json()
    assert body["status"] == "accepted"
    assert body["ticket_id"] is not None
    assert body["idempotency_key"] is not None


@pytest.mark.asyncio
async def test_response_contains_required_fields(client):
    """202 response must include status, ticket_id, idempotency_key, message."""
    r = await client.post("/api/v1/email/inbound", data=BASE_DATA)
    assert r.status_code == 202
    body = r.json()
    for field in ("status", "ticket_id", "idempotency_key", "message"):
        assert field in body, f"Missing field: {field}"


@pytest.mark.asyncio
async def test_duplicate_inbound_returns_200_with_existing_ticket(client):
    """Submitting the same payload twice returns 200 on the second call."""
    r1 = await client.post("/api/v1/email/inbound", data=BASE_DATA)
    assert r1.status_code == 202
    ticket_id_first = r1.json()["ticket_id"]

    r2 = await client.post("/api/v1/email/inbound", data=BASE_DATA)
    assert r2.status_code == 200
    assert r2.json()["ticket_id"] == ticket_id_first


@pytest.mark.asyncio
async def test_invalid_mime_type_returns_422(client, tmp_path):
    """Attachment with unsupported MIME type must be rejected with 422."""
    exe_file = tmp_path / "malware.exe"
    exe_file.write_bytes(b"MZ")
    with open(exe_file, "rb") as f:
        r = await client.post(
            "/api/v1/email/inbound",
            data={**BASE_DATA, "subject": "bad mime"},
            files=[("files", ("malware.exe", f, "application/exe"))],
        )
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_oversized_attachment_returns_422(client, tmp_path):
    """Attachment exceeding max size limit must be rejected with 422."""
    big_file = tmp_path / "big.pdf"
    big_file.write_bytes(b"x" * (11 * 1024 * 1024))  # 11 MB > 10 MB limit
    with open(big_file, "rb") as f:
        r = await client.post(
            "/api/v1/email/inbound",
            data={**BASE_DATA, "subject": "oversized"},
            files=[("files", ("big.pdf", f, "application/pdf"))],
        )
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_valid_pdf_attachment_accepted(client, tmp_path):
    """Email with a valid PDF attachment returns 202."""
    pdf_file = tmp_path / "aadhaar.pdf"
    pdf_file.write_bytes(VALID_PDF_BYTES)
    with open(pdf_file, "rb") as f:
        r = await client.post(
            "/api/v1/email/inbound",
            data={
                "sender_email": "attach@example.com",
                "sender_name": "Attach User",
                "subject": "With PDF",
                "body_text": "Name: Attach User\nPhone: 9000000001\nAddress: 1 PDF Lane",
            },
            files=[("files", ("aadhaar.pdf", f, "application/pdf"))],
        )
    assert r.status_code == 202


@pytest.mark.asyncio
async def test_multiple_files_accepted(client, tmp_path):
    """Email with multiple valid file attachments returns 202."""
    pdf1 = tmp_path / "aadhaar.pdf"
    pdf1.write_bytes(b"%PDF-1.4 aadhaar")
    pdf2 = tmp_path / "pan.pdf"
    pdf2.write_bytes(b"%PDF-1.4 pan card")

    with open(pdf1, "rb") as f1, open(pdf2, "rb") as f2:
        r = await client.post(
            "/api/v1/email/inbound",
            data={
                "sender_email": "multi@example.com",
                "sender_name": "Multi User",
                "subject": "Multi Docs",
                "body_text": "Name: Multi User\nPhone: 9100000001",
            },
            files=[
                ("files", ("aadhaar.pdf", f1, "application/pdf")),
                ("files", ("pan.pdf", f2, "application/pdf")),
            ],
        )
    assert r.status_code == 202


@pytest.mark.asyncio
async def test_missing_sender_email_returns_422(client):
    """Request without sender_email must fail form validation."""
    r = await client.post(
        "/api/v1/email/inbound",
        data={k: v for k, v in BASE_DATA.items() if k != "sender_email"},
    )
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_no_files_accepted(client):
    """Email without any attachments returns 202 — files are optional."""
    r = await client.post("/api/v1/email/inbound", data={
        "sender_email": "nofiles@example.com",
        "sender_name": "No Files",
        "subject": "No Attachments",
        "body_text": "Name: No Files\nPhone: 9200000001",
    })
    assert r.status_code == 202


@pytest.mark.asyncio
async def test_rate_limit_exceeded_returns_429(client):
    """Exceeding rate_limit_rps requests per second returns 429 with Retry-After header."""
    responses = []
    for _ in range(15):
        r = await client.post("/api/v1/email/inbound", data={
            **BASE_DATA,
            "sender_email": "ratelimit@example.com",
        })
        responses.append(r.status_code)

    assert 429 in responses, "Expected at least one 429 from rate limiter"

    rate_limited = [r for r in responses if r == 429]
    assert len(rate_limited) >= 1

    final = await client.post("/api/v1/email/inbound", data={
        **BASE_DATA,
        "sender_email": "ratelimit@example.com",
    })
    if final.status_code == 429:
        assert "Retry-After" in final.headers
        assert final.json()["error_code"] == "RATE_LIMIT_EXCEEDED"


@pytest.mark.asyncio
async def test_jpg_attachment_accepted(client, tmp_path):
    """JPG image attachment returns 202."""
    img = tmp_path / "id_photo.jpg"
    img.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 20)  # minimal JPEG header
    with open(img, "rb") as f:
        r = await client.post(
            "/api/v1/email/inbound",
            data={
                "sender_email": "jpg@example.com",
                "subject": "JPG test",
                "body_text": "Name: JPG User",
            },
            files=[("files", ("id_photo.jpg", f, "image/jpeg"))],
        )
    assert r.status_code == 202


@pytest.mark.asyncio
async def test_duplicate_file_still_returns_202(client, tmp_path):
    """Uploading same file content in two separate emails — second is a new ticket (different sender)."""
    pdf = tmp_path / "aadhaar.pdf"
    pdf.write_bytes(b"%PDF-1.4 shared content")

    with open(pdf, "rb") as f:
        r1 = await client.post(
            "/api/v1/email/inbound",
            data={"sender_email": "first@example.com", "subject": "S1"},
            files=[("files", ("aadhaar.pdf", f, "application/pdf"))],
        )
    assert r1.status_code == 202

    with open(pdf, "rb") as f:
        r2 = await client.post(
            "/api/v1/email/inbound",
            data={"sender_email": "second@example.com", "subject": "S2"},
            files=[("files", ("aadhaar.pdf", f, "application/pdf"))],
        )
    # Different sender + subject = different idempotency key → new ticket
    assert r2.status_code == 202
    assert r2.json()["ticket_id"] != r1.json()["ticket_id"]
