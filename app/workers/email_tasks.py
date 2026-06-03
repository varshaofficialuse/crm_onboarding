from celery import chain
from app.workers.celery_app import celery_app


@celery_app.task(
    bind=True, autoretry_for=(Exception,), retry_backoff=True, retry_kwargs={"max_retries": 3}
)
def persist_raw_email(self, ticket_id: str) -> str:
    return ticket_id


@celery_app.task(
    bind=True, autoretry_for=(Exception,), retry_backoff=True, retry_kwargs={"max_retries": 3}
)
def process_email(self, ticket_id: str):
    from app.workers.document_tasks import extract_attachments, run_virus_scan, parse_documents
    from app.workers.validation_tasks import extract_fields, detect_duplicates, run_validation
    from app.workers.ticket_tasks import detect_priority, assign_ticket, write_timeline_event
    from app.workers.notification_tasks import send_notification

    workflow = chain(
        persist_raw_email.s(),
        extract_attachments.s(),
        run_virus_scan.s(),
        parse_documents.s(),
        extract_fields.s(),
        detect_duplicates.s(),
        run_validation.s(),
        detect_priority.s(),
        assign_ticket.s(),
        write_timeline_event.s(event_type="TICKET_PROCESSED"),
        send_notification.s(event_type="TICKET_CREATED"),
    )
    return workflow.apply_async(args=[ticket_id])
