import json
import logging
import smtplib
from email.message import EmailMessage
from urllib.request import Request, urlopen
from urllib.error import URLError
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.config import settings
from app.models import BusinessSetting, OrderNotification, RetailOrder, RetailOrderItem

log = logging.getLogger("menmozhi.order_notifications")

def notify_new_order(db: Session, order: RetailOrder, event: str = "order_placed"):
    # Avoid duplicate alerts when checkout verification and gateway webhook race.
    existing = db.scalar(select(OrderNotification).where(
        OrderNotification.order_id == order.id,
        OrderNotification.event == event
    ))
    if existing:
        return existing
    profile_row = db.scalar(select(BusinessSetting).where(BusinessSetting.key == "business_profile"))
    profile = profile_row.value if profile_row else {}
    items = db.scalars(select(RetailOrderItem).where(RetailOrderItem.order_id == order.id)).all()
    item_lines = [f"{i.product_name} × {i.quantity}" for i in items]
    address = order.address_snapshot or {}
    title = f"New order {order.order_number}"
    message = (f"New {order.payment_method.upper()} order {order.order_number}. "
               f"Total: ₹{order.total}. Customer: {address.get('recipient_name','Customer')}. "
               f"Items: {', '.join(item_lines)}")
    row = OrderNotification(order_id=order.id, event=event, title=title, message=message,
        details={"order_number":order.order_number,"total":str(order.total),
                 "payment_method":order.payment_method,"payment_status":order.payment_status,
                 "customer":address.get("recipient_name"),"phone":address.get("phone"),
                 "items":item_lines})
    db.add(row); db.commit(); db.refresh(row)

    email_to = (profile.get("email") or "").strip()
    if email_to and settings.SMTP_HOST and settings.SMTP_FROM:
        try:
            mail = EmailMessage()
            mail["Subject"] = title
            mail["From"] = settings.SMTP_FROM
            mail["To"] = email_to
            mail.set_content(message + "\\n\\nPlease sign in to the retailer dashboard to process this order.")
            smtp_class = smtplib.SMTP_SSL if settings.SMTP_USE_SSL else smtplib.SMTP
            with smtp_class(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as server:
                if settings.SMTP_STARTTLS and not settings.SMTP_USE_SSL:
                    server.starttls()
                if settings.SMTP_USER:
                    server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
                server.send_message(mail)
            row.email_status = "sent"
        except Exception:
            log.exception("Order email notification failed for %s", order.order_number)
            row.email_status = "failed"
    else:
        row.email_status = "not_configured"

    phone = (settings.RETAILER_WHATSAPP_NUMBER or profile.get("whatsapp") or profile.get("phone") or "").strip()
    if phone and settings.WHATSAPP_ACCESS_TOKEN and settings.WHATSAPP_PHONE_NUMBER_ID:
        try:
            payload = {"messaging_product":"whatsapp","to":phone,
                "type":"template","template":{"name":settings.WHATSAPP_ORDER_TEMPLATE,
                "language":{"code":"en"},"components":[{"type":"body","parameters":[
                    {"type":"text","text":order.order_number},
                    {"type":"text","text":str(order.total)},
                    {"type":"text","text":address.get("recipient_name","Customer")},
                    {"type":"text","text":", ".join(item_lines)[:900]}
                ]}]}}
            req = Request(f"https://graph.facebook.com/{settings.WHATSAPP_API_VERSION}/{settings.WHATSAPP_PHONE_NUMBER_ID}/messages",
                data=json.dumps(payload).encode(), headers={"Authorization":f"Bearer {settings.WHATSAPP_ACCESS_TOKEN}",
                "Content-Type":"application/json"}, method="POST")
            with urlopen(req, timeout=15) as response:
                if response.status >= 300: raise RuntimeError(f"WhatsApp HTTP {response.status}")
            row.whatsapp_status = "sent"
        except Exception:
            log.exception("Order WhatsApp notification failed for %s", order.order_number)
            row.whatsapp_status = "failed"
    else:
        row.whatsapp_status = "not_configured"
    db.add(row); db.commit()
    return row
