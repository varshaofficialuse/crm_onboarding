from dataclasses import dataclass, field
from uuid import UUID
from app.models.document import ScanStatus
from app.models.ticket import TicketStatus
from app.utils.date_utils import is_over_18
from app.utils.text_utils import fuzzy_match


@dataclass
class ValidationResult:
    passed: bool
    rule: str
    severity: str = "hard"
    message: str = ""


@dataclass
class ValidationReport:
    ticket_id: UUID
    results: list[ValidationResult] = field(default_factory=list)
    final_status: TicketStatus = TicketStatus.approved


class ValidationRule:
    name = "base"
    severity = "hard"

    async def check(self, ticket, documents):
        return ValidationResult(True, self.name, self.severity)


class RequiredDocumentRule(ValidationRule):
    name = "required_document"

    async def check(self, ticket, documents):
        return ValidationResult(
            bool(documents), self.name, "hard", "At least one document required"
        )


class DocumentFormatRule(ValidationRule):
    name = "document_format"

    async def check(self, ticket, documents):
        return ValidationResult(
            all(d.mime_type in {"application/pdf", "image/jpeg", "image/png"} for d in documents),
            self.name,
            "hard",
            "Only PDF/JPG/PNG allowed",
        )


class DuplicateUserRule(ValidationRule):
    name = "duplicate_user"
    severity = "soft"

    async def check(self, ticket, documents):
        return ValidationResult(
            not getattr(ticket, "is_duplicate", False), self.name, "soft", "Duplicate user"
        )


class DuplicateDocumentRule(ValidationRule):
    name = "duplicate_document"

    async def check(self, ticket, documents):
        return ValidationResult(
            not any(d.is_duplicate for d in documents), self.name, "hard", "Duplicate document"
        )


class NameMatchRule(ValidationRule):
    name = "name_match"
    severity = "soft"

    async def check(self, ticket, documents):
        names = [d.parsed_name for d in documents if d.parsed_name]
        return ValidationResult(
            not names
            or not ticket.user_name
            or any(fuzzy_match(ticket.user_name, n, 80) for n in names),
            self.name,
            "soft",
            "Name mismatch",
        )


class DOBConsistencyRule(ValidationRule):
    name = "dob_consistency"
    severity = "soft"

    async def check(self, ticket, documents):
        parsed = [d.parsed_dob for d in documents if d.parsed_dob]
        return ValidationResult(
            not ticket.user_dob or not parsed or any(ticket.user_dob == dob for dob in parsed),
            self.name,
            "soft",
            "DOB mismatch",
        )


class AgeValidationRule(ValidationRule):
    name = "age_validation"

    async def check(self, ticket, documents):
        dob = ticket.user_dob or next((d.parsed_dob for d in documents if d.parsed_dob), None)
        return ValidationResult(
            dob is None or is_over_18(dob), self.name, "hard", "User must be over 18"
        )


class AddressConsistencyRule(ValidationRule):
    name = "address_consistency"
    severity = "soft"

    async def check(self, ticket, documents):
        addresses = [
            getattr(d, "parsed_address", None)
            for d in documents
            if getattr(d, "parsed_address", None)
        ]
        user_address = getattr(ticket, "user_address", None)
        ok = (
            not user_address
            or not addresses
            or any(fuzzy_match(user_address, addr, 70) for addr in addresses)
        )
        return ValidationResult(ok, self.name, "soft", "Address mismatch")


class LowConfidenceRule(ValidationRule):
    name = "low_confidence"
    severity = "soft"

    async def check(self, ticket, documents):
        scores = [
            (getattr(d, "parsed_data", {}) or {}).get("confidence_score")
            for d in documents
            if getattr(d, "parsed_data", None)
        ]
        return ValidationResult(
            not scores or all((score or 0) >= 0.5 for score in scores),
            self.name,
            "soft",
            "Low parser confidence",
        )


class VirusScanRule(ValidationRule):
    name = "virus_scan"

    async def check(self, ticket, documents):
        return ValidationResult(
            not any(d.scan_status == ScanStatus.quarantined for d in documents),
            self.name,
            "hard",
            "Quarantined file",
        )


class ValidationEngine:
    def __init__(self):
        self.rules = [
            RequiredDocumentRule(),
            DocumentFormatRule(),
            DuplicateUserRule(),
            DuplicateDocumentRule(),
            NameMatchRule(),
            DOBConsistencyRule(),
            AgeValidationRule(),
            AddressConsistencyRule(),
            LowConfidenceRule(),
            VirusScanRule(),
        ]

    async def run(self, ticket, documents):
        results = [await rule.check(ticket, documents) for rule in self.rules]
        virus_fail = any(not r.passed and r.rule == "virus_scan" for r in results)
        hard_fail = any(not r.passed and r.severity == "hard" for r in results)
        soft_fail = any(not r.passed and r.severity == "soft" for r in results)
        status = (
            TicketStatus.failed               # quarantined doc → failed (FR-16)
            if virus_fail
            else TicketStatus.rejected        # other hard failures → rejected
            if hard_fail
            else TicketStatus.requires_manual_review
            if soft_fail
            else TicketStatus.approved
        )
        return ValidationReport(ticket.id, results, status)
