from app.adapters.notifier.base import Notifier
from app.core.logging import get_logger


class MockWebhookNotifier(Notifier):
    async def send(self, notification) -> None:
        get_logger(__name__).info(
            "mock_webhook_sent", recipient=notification.recipient, body=notification.body
        )
