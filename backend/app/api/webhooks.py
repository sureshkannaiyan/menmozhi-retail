import hashlib
import hmac
import json
import logging
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Header
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.config import settings
from app.core.database import get_db
from app.models import CommunicationLog, OrderNotification, CRMLead, CRMActivity
from app.services.webhook_events import event_identity, begin_webhook, finish_webhook
from app.services.realtime import publish_event

router = APIRouter(prefix="/webhooks", tags=["provider-webhooks"])
log = logging.getLogger("menmozhi.webhooks")


@router.get("/whatsapp", response_class=PlainTextResponse)
def verify_whatsapp_webhook(
    mode: str = Query("", alias="hub.mode"),
    token: str = Query("", alias="hub.verify_token"),
    challenge: str = Query("", alias="hub.challenge"),
):
    if not settings.WHATSAPP_VERIFY_TOKEN:
        raise HTTPException(503, "WhatsApp webhook verification token is not configured")
    if mode != "subscribe" or not hmac.compare_digest(token, settings.WHATSAPP_VERIFY_TOKEN):
        raise HTTPException(403, "WhatsApp webhook verification failed")
    return challenge


@router.post("/whatsapp")
async def whatsapp_webhook(
    request: Request,
    db: Session = Depends(get_db),
    signature: str | None = Header(None, alias="X-Hub-Signature-256"),
):
    if not settings.WHATSAPP_APP_SECRET:
        raise HTTPException(503, "WhatsApp app secret is not configured")
    raw = await request.body()
    expected = "sha256=" + hmac.new(settings.WHATSAPP_APP_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    if not signature or not hmac.compare_digest(expected, signature):
        raise HTTPException(401, "Invalid WhatsApp webhook signature")
    try:
        payload = json.loads(raw)
    except Exception:
        raise HTTPException(400, "Invalid WhatsApp webhook payload")

    event_id, digest = event_identity(raw, request.headers.get("X-Hub-Delivery"))
    ledger, duplicate = begin_webhook(db, "meta_whatsapp", event_id, "whatsapp.callback", digest)
    if duplicate:
        return {"received": True, "duplicate": True}

    updated = 0
    incoming_messages = 0
    try:
        for entry in payload.get("entry", []) or []:
            for change in entry.get("changes", []) or []:
                value = change.get("value") or {}
                contacts = value.get("contacts") or []
                for message in value.get("messages", []) or []:
                    provider_id = message.get("id")
                    sender = str(message.get("from") or "").strip()
                    if not provider_id or not sender:
                        continue
                    existing_message = db.scalar(select(CommunicationLog).where(
                        CommunicationLog.provider_message_id == provider_id
                    ))
                    if existing_message:
                        continue
                    contact = next((item for item in contacts if str(item.get("wa_id") or "") == sender), contacts[0] if contacts else {})
                    display_name = str((contact.get("profile") or {}).get("name") or sender).strip()[:180]
                    lead = db.scalar(select(CRMLead).where(CRMLead.phone == sender).order_by(CRMLead.updated_at.desc()))
                    if not lead:
                        lead = CRMLead(name=display_name or sender, phone=sender, source="whatsapp", stage="New")
                        db.add(lead)
                        db.flush()
                    message_type = str(message.get("type") or "unknown")
                    content = ""
                    if message_type == "text":
                        content = str((message.get("text") or {}).get("body") or "")
                    elif message_type == "interactive":
                        interactive = message.get("interactive") or {}
                        reply = interactive.get("button_reply") or interactive.get("list_reply") or {}
                        content = str(reply.get("title") or reply.get("description") or "[Interactive WhatsApp reply]")
                    elif message_type == "button":
                        content = str((message.get("button") or {}).get("text") or "[WhatsApp button reply]")
                    else:
                        detail = message.get(message_type) or {}
                        content = str(detail.get("caption") or f"[{message_type} message received]")
                    log_row = CommunicationLog(
                        lead_id=lead.id,
                        channel="whatsapp",
                        recipient=sender,
                        subject=None,
                        body=content[:5000] or f"[{message_type} message received]",
                        status="received",
                        provider_message_id=provider_id,
                    )
                    db.add(log_row)
                    db.add(CRMActivity(
                        lead_id=lead.id,
                        activity_type="whatsapp_inbound",
                        channel="whatsapp",
                        title="Incoming WhatsApp message",
                        details={"provider_message_id": provider_id, "message_type": message_type,
                                 "message_preview": content[:1000]},
                    ))
                    incoming_messages += 1
                for status_item in value.get("statuses", []) or []:
                    provider_id = status_item.get("id")
                    status = str(status_item.get("status") or "").lower()
                    if not provider_id or status not in ("sent", "delivered", "read", "failed"):
                        continue
                    notification = db.scalar(select(OrderNotification).where(
                        OrderNotification.whatsapp_message_id == provider_id
                    ).with_for_update())
                    if notification:
                        notification.whatsapp_status = status
                        if status == "failed":
                            notification.details = {
                                **(notification.details or {}),
                                "whatsapp_delivery_error": status_item.get("errors") or [],
                            }
                        updated += 1
                    communication = db.scalar(select(CommunicationLog).where(
                        CommunicationLog.provider_message_id == provider_id
                    ).with_for_update())
                    if communication:
                        communication.status = status
                        if status == "failed":
                            communication.error_message = json.dumps(status_item.get("errors") or [])[:2000]
                        elif status in ("delivered", "read") and not communication.sent_at:
                            communication.sent_at = datetime.now(timezone.utc)
                        updated += 1
        db.commit()
        finish_webhook(db, ledger, "processed")
        if updated:
            publish_event("retail:notifications", "notification_delivery", {"provider": "whatsapp", "updated": updated})
        return {"received": True, "updated_statuses": updated, "incoming_messages_stored": incoming_messages}
    except Exception as exc:
        db.rollback()
        row = db.get(type(ledger), ledger.id)
        if row:
            finish_webhook(db, row, "failed", str(exc))
        log.exception("WhatsApp webhook processing failed event_id=%s", event_id)
        raise
