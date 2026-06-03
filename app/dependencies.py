from app.services.email_service import EmailService
from app.services.ticket_service import TicketService
from app.services.document_service import DocumentService
from app.services.parsing_service import ParsingService
from app.services.duplicate_service import DuplicateService
from app.services.validation_service import ValidationEngine
from app.services.priority_service import PriorityService
from app.services.assignment_service import AssignmentService
from app.services.notification_service import NotificationService
from app.services.sla_service import SLAService
from app.services.metrics_service import MetricsService


def get_email_service():
    return EmailService()


def get_ticket_service():
    return TicketService()


def get_document_service():
    return DocumentService()


def get_parsing_service():
    return ParsingService()


def get_duplicate_service():
    return DuplicateService()


def get_validation_engine():
    return ValidationEngine()


def get_priority_service():
    return PriorityService()


def get_assignment_service():
    return AssignmentService()


def get_notification_service():
    return NotificationService()


def get_sla_service():
    return SLAService()


def get_metrics_service():
    return MetricsService()
