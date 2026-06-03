from app.adapters.notifier.base import Notifier
from app.core.logging import get_logger


class MockEmailNotifier(Notifier):
    async def send(self, notification) -> None:
        get_logger(__name__).info(
            "mock_email_sent", recipient=notification.recipient, subject=notification.subject
        )
