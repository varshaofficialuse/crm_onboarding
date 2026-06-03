from app.config import get_settings
from app.models.ticket import TicketPriority


class PriorityService:
    def compute_priority(self, ticket, documents):
        if getattr(ticket, "is_duplicate", False):
            return TicketPriority.urgent
        if not documents:
            return TicketPriority.high
        domain = (ticket.user_email or "").split("@")[-1].lower()
        if domain in get_settings().vip_domain_list:
            return TicketPriority.high
        return TicketPriority.medium
