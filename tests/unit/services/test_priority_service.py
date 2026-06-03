from app.models.ticket import TicketPriority
from app.services.priority_service import PriorityService


class T:
    user_email = "a@example.com"
    is_duplicate = False


def test_missing_docs_returns_high():
    assert PriorityService().compute_priority(T(), []) == TicketPriority.high


def test_repeat_submission_returns_urgent():
    t = T()
    t.is_duplicate = True
    assert PriorityService().compute_priority(t, [object()]) == TicketPriority.urgent


def test_complete_submission_returns_medium():
    assert PriorityService().compute_priority(T(), [object()]) == TicketPriority.medium
