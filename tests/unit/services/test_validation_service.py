"""Unit tests for ValidationEngine and individual rules."""
import pytest
from datetime import date
from app.models.document import ScanStatus
from app.models.ticket import TicketStatus
from app.services.validation_service import (
    AgeValidationRule,
    DocumentFormatRule,
    DOBConsistencyRule,
    DuplicateDocumentRule,
    DuplicateUserRule,
    NameMatchRule,
    RequiredDocumentRule,
    ValidationEngine,
    VirusScanRule,
)


# ---------------------------------------------------------------------------
# Minimal stub objects (no DB needed)
# ---------------------------------------------------------------------------

class StubTicket:
    id = "ticket-1"
    user_name = "John Doe"
    user_dob = date(2010, 1, 1)  # underage
    user_address = None
    is_duplicate = False


class StubDocument:
    mime_type = "application/pdf"
    is_duplicate = False
    parsed_name = "Jane Smith"       # name mismatch
    parsed_dob = date(1990, 6, 15)
    parsed_address = None
    parsed_data = {}
    scan_status = ScanStatus.safe


def make_adult_ticket():
    t = StubTicket()
    t.user_dob = date(1990, 1, 1)
    return t


def make_matching_doc(name="John Doe"):
    d = StubDocument()
    d.parsed_name = name
    d.parsed_dob = date(1990, 1, 1)
    return d


# ---------------------------------------------------------------------------
# RequiredDocumentRule
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_required_document_rule_fails_when_no_docs():
    result = await RequiredDocumentRule().check(StubTicket(), [])
    assert not result.passed
    assert result.severity == "hard"


@pytest.mark.asyncio
async def test_required_document_rule_passes_with_doc():
    result = await RequiredDocumentRule().check(StubTicket(), [StubDocument()])
    assert result.passed


# ---------------------------------------------------------------------------
# AgeValidationRule
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_age_validation_rejects_under_18():
    result = await AgeValidationRule().check(StubTicket(), [])
    assert not result.passed
    assert result.severity == "hard"


@pytest.mark.asyncio
async def test_age_validation_passes_adult():
    result = await AgeValidationRule().check(make_adult_ticket(), [])
    assert result.passed


# ---------------------------------------------------------------------------
# NameMatchRule
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_name_match_soft_fail_on_mismatch():
    result = await NameMatchRule().check(StubTicket(), [StubDocument()])
    assert not result.passed
    assert result.severity == "soft"


@pytest.mark.asyncio
async def test_name_match_passes_on_match():
    result = await NameMatchRule().check(make_adult_ticket(), [make_matching_doc("John Doe")])
    assert result.passed


# ---------------------------------------------------------------------------
# DOBConsistencyRule
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_dob_consistency_soft_fail_on_mismatch():
    ticket = make_adult_ticket()
    doc = StubDocument()
    doc.parsed_dob = date(1985, 5, 5)  # different DOB
    result = await DOBConsistencyRule().check(ticket, [doc])
    assert not result.passed
    assert result.severity == "soft"


@pytest.mark.asyncio
async def test_dob_consistency_passes_on_match():
    ticket = make_adult_ticket()
    doc = make_matching_doc()
    doc.parsed_dob = date(1990, 1, 1)
    result = await DOBConsistencyRule().check(ticket, [doc])
    assert result.passed


# ---------------------------------------------------------------------------
# DocumentFormatRule
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_document_format_rejects_exe():
    doc = StubDocument()
    doc.mime_type = "application/exe"
    result = await DocumentFormatRule().check(StubTicket(), [doc])
    assert not result.passed
    assert result.severity == "hard"


@pytest.mark.asyncio
async def test_document_format_passes_pdf():
    result = await DocumentFormatRule().check(StubTicket(), [StubDocument()])
    assert result.passed


# ---------------------------------------------------------------------------
# DuplicateUserRule
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_duplicate_user_soft_fail():
    ticket = StubTicket()
    ticket.is_duplicate = True
    result = await DuplicateUserRule().check(ticket, [])
    assert not result.passed
    assert result.severity == "soft"


# ---------------------------------------------------------------------------
# DuplicateDocumentRule
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_duplicate_document_hard_fail():
    doc = StubDocument()
    doc.is_duplicate = True
    result = await DuplicateDocumentRule().check(StubTicket(), [doc])
    assert not result.passed
    assert result.severity == "hard"


# ---------------------------------------------------------------------------
# VirusScanRule
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_virus_scan_rejects_quarantined():
    doc = StubDocument()
    doc.scan_status = ScanStatus.quarantined
    result = await VirusScanRule().check(StubTicket(), [doc])
    assert not result.passed
    assert result.severity == "hard"


@pytest.mark.asyncio
async def test_virus_scan_passes_safe():
    result = await VirusScanRule().check(StubTicket(), [StubDocument()])
    assert result.passed


# ---------------------------------------------------------------------------
# Full ValidationEngine
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_hard_fail_rejects_ticket():
    """No documents → RequiredDocumentRule hard fail → rejected."""
    report = await ValidationEngine().run(StubTicket(), [])
    assert report.final_status == TicketStatus.rejected


@pytest.mark.asyncio
async def test_soft_fail_moves_to_manual_review():
    """Name mismatch (soft) with adult, safe doc → requires_manual_review."""
    ticket = make_adult_ticket()
    doc = StubDocument()          # parsed_name = "Jane Smith" — mismatches "John Doe"
    doc.parsed_dob = date(1990, 1, 1)
    report = await ValidationEngine().run(ticket, [doc])
    assert report.final_status == TicketStatus.requires_manual_review


@pytest.mark.asyncio
async def test_all_rules_pass_approves_ticket():
    """Perfect match ticket + doc → approved."""
    ticket = make_adult_ticket()
    doc = make_matching_doc("John Doe")
    doc.parsed_dob = date(1990, 1, 1)
    report = await ValidationEngine().run(ticket, [doc])
    assert report.final_status == TicketStatus.approved


@pytest.mark.asyncio
async def test_underage_ticket_rejected():
    """Age < 18 → AgeValidationRule hard fail → rejected."""
    ticket = StubTicket()  # DOB 2010 → underage
    doc = make_matching_doc("John Doe")
    doc.parsed_dob = date(2010, 1, 1)
    report = await ValidationEngine().run(ticket, [doc])
    assert report.final_status == TicketStatus.rejected


@pytest.mark.asyncio
async def test_quarantined_doc_rejected():
    """Quarantined document → VirusScanRule → ticket moves to failed (FR-16)."""
    ticket = make_adult_ticket()
    doc = make_matching_doc("John Doe")
    doc.parsed_dob = date(1990, 1, 1)
    doc.scan_status = ScanStatus.quarantined
    report = await ValidationEngine().run(ticket, [doc])
    # FR-16: quarantined → failed, not rejected
    assert report.final_status == TicketStatus.failed
