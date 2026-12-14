import json
import logging
import smtplib
from email.message import EmailMessage
from urllib.request import Request, urlopen
from sqlalchemy import select
from sqlalchemy.orm import Session
from redis import Redis
from rq import Queue, Retry
from app.core.config import settings
from app.core.database import SessionLocal
from app.models import BusinessSetting, TenantSetting, OrderNotification, RetailOrder, RetailOrderItem, User
from app.services.realtime import publish_event

log = logging.getLogger("menmozhi.order_notifications")


def order_business_profile(db: Session, order: RetailOrder):
    tenant_id = getattr(order, "tenant_id", None) or getattr(order, "retailer_id", None)
    if tenant_id:
        row = db.scalar(select(TenantSetting).where(
            TenantSetting.tenant_id == tenant_id,
            TenantSetting.key == "business_profile",
        ))
        return row.value if row and isinstance(row.value, dict) else {}
    row = db.scalar(select(BusinessSetting).where(BusinessSetting.key == "business_profile"))
    return row.value if row and isinstance(row.value, dict) else {}


def notify_new_order(db: Session, order: RetailOrder, event: str = "order_placed"):
    """Persist the in-app notification and enqueue external delivery; never call providers inline."""
    existing = db.scalar(select(OrderNotification).where(
        OrderNotification.order_id == order.id,
        OrderNotification.event == event
    ))
    if existing:
        return existing

    profile = order_business_profile(db, order)
    items = db.scalars(select(RetailOrderItem).where(RetailOrderItem.order_id == order.id)).all()
    item_lines = [f"{item.product_name} × {item.quantity}" for item in items]
    address = order.address_snapshot or {}
    title = f"New order {order.order_number}"
    instructions = (order.notes or "").strip()
    message = (f"New {order.payment_method.upper()} order {order.order_number}. "
               f"Total: ₹{order.total}. Customer: {address.get('recipient_name', 'Customer')}. "
               f"Items: {', '.join(item_lines)}")
    if instructions:
        message += f" Customer instructions: {instructions}"
    seller_email = (profile.get("email") or "").strip()
    buyer = db.get(User, order.user_id) if getattr(order, "user_id", None) else None
    customer_email = (getattr(buyer, "email", None) or getattr(order, "guest_email", None) or "").strip()
    email_recipients = list(dict.fromkeys(address for address in (seller_email, customer_email) if address))
    email_ready = bool(email_recipients and settings.SMTP_HOST and settings.SMTP_FROM)
    phone = (profile.get("whatsapp") or profile.get("phone") or (settings.RETAILER_WHATSAPP_NUMBER if not (order.tenant_id or order.retailer_id) else "") or "").strip()
    whatsapp_ready = bool(phone and settings.WHATSAPP_ACCESS_TOKEN and settings.WHATSAPP_PHONE_NUMBER_ID)
    row = OrderNotification(
        order_id=order.id,
        event=event,
        title=title,
        message=message,
        details={"order_number": order.order_number, "total": str(order.total),
                 "payment_method": order.payment_method, "payment_status": order.payment_status,
                 "customer": address.get("recipient_name"), "phone": address.get("phone"),
                 "items": item_lines, "customer_instructions": instructions},
        email_status="queued" if email_ready else "not_configured",
        whatsapp_status="queued" if whatsapp_ready else "not_configured",
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    tenant_topic_id = order.tenant_id or order.retailer_id
    if tenant_topic_id:
        publish_event(f"retail:notifications:{tenant_topic_id}", "notification", {
            "notification_id": row.id, "order_id": order.id, "event": event
        })
    # The global topic is reserved for authenticated Super Admin monitoring.
    publish_event("retail:notifications", "notification", {
        "notification_id": row.id, "order_id": order.id, "event": event
    })
    if email_ready or whatsapp_ready:
        try:
            connection = Redis.from_url(settings.VALKEY_URL, socket_connect_timeout=3)
            try:
                Queue("notifications", connection=connection).enqueue(
                    "app.services.order_notifications.deliver_order_notification",
                    row.id,
                    job_timeout=90,
                    result_ttl=3600,
                    failure_ttl=86400,
                    retry=Retry(max=3, interval=[10, 30, 60]),
                )
            finally:
                connection.close()
        except Exception as exc:
            log.exception("Could not enqueue order notification delivery id=%s", row.id)
            row.email_status = "queue_failed" if email_ready else row.email_status
            row.whatsapp_status = "queue_failed" if whatsapp_ready else row.whatsapp_status
            row.details = {**(row.details or {}), "delivery_queue_error": str(exc)[:300]}
            db.commit()
    return row


def deliver_order_notification(notification_id: str):
    """RQ task: send outbound email/WhatsApp outside the checkout or webhook request."""
    db = SessionLocal()
    try:
        row = db.get(OrderNotification, notification_id)
        if not row:
            return
        order = db.get(RetailOrder, row.order_id)
        if not order:
            log.error("Order notification has no order id=%s", notification_id)
            return
        profile = order_business_profile(db, order)
        details = row.details or {}
        address = order.address_snapshot or {}
        item_lines = details.get("items") or []
        seller_email = (profile.get("email") or "").strip()
        buyer = db.get(User, order.user_id) if getattr(order, "user_id", None) else None
        customer_email = (getattr(buyer, "email", None) or getattr(order, "guest_email", None) or "").strip()
        email_recipients = list(dict.fromkeys(address for address in (seller_email, customer_email) if address))
        delivery_errors = []

        if row.email_status in ("queued", "failed", "queue_failed", "pending"):
            if not (email_recipients and settings.SMTP_HOST and settings.SMTP_FROM):
                row.email_status = "not_configured"
            else:
                try:
                    mail = EmailMessage()
                    mail["Subject"] = row.title
                    mail["From"] = settings.SMTP_FROM
                    if seller_email:
                        mail["To"] = seller_email
                        if customer_email and customer_email != seller_email:
                            mail["Cc"] = customer_email
                    else:
                        mail["To"] = customer_email
                    mail.set_content(
                        row.message
                        + "\n\nThis order confirmation has been sent to both the retailer and the customer."
                        + "\nPlease sign in to the retailer dashboard to process this order."
                    )
                    smtp_class = smtplib.SMTP_SSL if settings.SMTP_USE_SSL else smtplib.SMTP
                    with smtp_class(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as server:
                        if settings.SMTP_STARTTLS and not settings.SMTP_USE_SSL:
                            server.starttls()
                        if settings.SMTP_USER:
                            server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
                        server.send_message(mail)
                    row.email_status = "sent"
                except Exception as exc:
                    log.exception("Order email notification failed for %s", order.order_number)
                    row.email_status = "failed"
                    delivery_errors.append(f"email: {exc}")
                    row.details = {**(row.details or {}), "email_error": str(exc)[:300]}

        if row.whatsapp_status in ("queued", "failed", "queue_failed", "pending"):
            phone = (profile.get("whatsapp") or profile.get("phone") or (settings.RETAILER_WHATSAPP_NUMBER if not (order.tenant_id or order.retailer_id) else "") or "").strip()
            if not (phone and settings.WHATSAPP_ACCESS_TOKEN and settings.WHATSAPP_PHONE_NUMBER_ID):
                row.whatsapp_status = "not_configured"
            else:
                try:
                    payload = {
                        "messaging_product": "whatsapp", "to": phone, "type": "template",
                        "template": {
                            "name": settings.WHATSAPP_ORDER_TEMPLATE,
                            "language": {"code": "en"},
                            "components": [{"type": "body", "parameters": [
                                {"type": "text", "text": order.order_number},
                                {"type": "text", "text": str(order.total)},
                                {"type": "text", "text": address.get("recipient_name", "Customer")},
                                {"type": "text", "text": ", ".join(item_lines)[:900]},
                            ]}],
                        },
                    }
                    req = Request(
                        f"https://graph.facebook.com/{settings.WHATSAPP_API_VERSION}/{settings.WHATSAPP_PHONE_NUMBER_ID}/messages",
                        data=json.dumps(payload).encode(),
                        headers={"Authorization": f"Bearer {settings.WHATSAPP_ACCESS_TOKEN}",
                                 "Content-Type": "application/json"},
                        method="POST",
                    )
                    with urlopen(req, timeout=15) as response:
                        if response.status >= 300:
                            raise RuntimeError(f"WhatsApp HTTP {response.status}")
                        provider_result = json.loads(response.read().decode("utf-8"))
                    messages = provider_result.get("messages") or []
                    row.whatsapp_message_id = messages[0].get("id") if messages else None
                    row.whatsapp_status = "sent" if row.whatsapp_message_id else "accepted"
                except Exception as exc:
                    log.exception("Order WhatsApp notification failed for %s", order.order_number)
                    row.whatsapp_status = "failed"
                    delivery_errors.append(f"WhatsApp: {exc}")
                    row.details = {**(row.details or {}), "whatsapp_error": str(exc)[:300]}

        db.commit()
        tenant_topic_id = order.tenant_id or order.retailer_id
        if tenant_topic_id:
            publish_event(f"retail:notifications:{tenant_topic_id}", "notification_delivery", {
                "notification_id": row.id,
                "email_status": row.email_status,
                "whatsapp_status": row.whatsapp_status,
            })
        # The global topic is reserved for authenticated Super Admin monitoring.
        publish_event("retail:notifications", "notification_delivery", {
            "notification_id": row.id,
            "email_status": row.email_status,
            "whatsapp_status": row.whatsapp_status,
        })
        if delivery_errors:
            raise RuntimeError("; ".join(delivery_errors))
    finally:
        db.close()
