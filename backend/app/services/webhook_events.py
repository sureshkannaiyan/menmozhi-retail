import hashlib
from datetime import datetime, timezone
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.models import WebhookEvent


def event_identity(raw: bytes, supplied_id: str | None = None) -> tuple[str, str]:
    digest = hashlib.sha256(raw).hexdigest()
    return (supplied_id.strip()[:180] if supplied_id and supplied_id.strip() else digest, digest)


def begin_webhook(db: Session, provider: str, event_id: str, event_type: str, payload_hash: str):
    row = db.scalar(select(WebhookEvent).where(
        WebhookEvent.provider == provider,
        WebhookEvent.event_id == event_id
    ).with_for_update())
    if row:
        if row.status in ("processed", "ignored"):
            return row, True
        row.attempts = int(row.attempts or 0) + 1
        row.event_type = event_type
        row.payload_hash = payload_hash
        row.status = "received"
        row.error_message = None
        return row, False
    row = WebhookEvent(provider=provider, event_id=event_id, event_type=event_type,
                       payload_hash=payload_hash, status="received", attempts=1)
    db.add(row)
    try:
        db.flush()
        return row, False
    except IntegrityError:
        db.rollback()
        row = db.scalar(select(WebhookEvent).where(
            WebhookEvent.provider == provider,
            WebhookEvent.event_id == event_id
        ).with_for_update())
        if not row:
            raise
        if row.status in ("processed", "ignored"):
            return row, True
        row.attempts = int(row.attempts or 0) + 1
        row.status = "received"
        row.error_message = None
        return row, False


def finish_webhook(db: Session, row: WebhookEvent, status: str = "processed", error: str | None = None):
    row.status = status
    row.error_message = error[:1000] if error else None
    row.processed_at = datetime.now(timezone.utc) if status in ("processed", "ignored") else None
    db.commit()
