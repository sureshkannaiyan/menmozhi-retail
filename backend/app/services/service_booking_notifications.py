import logging
import smtplib
from email.message import EmailMessage
from redis import Redis
from rq import Queue, Retry
from sqlalchemy import select
from app.core.config import settings
from app.core.database import SessionLocal
from app.models import Tenant, TenantSetting, User
from app.models.services import ServiceBooking, ServiceListing

log = logging.getLogger("menmozhi.service_booking_notifications")


def notify_service_booking(db, booking: ServiceBooking):
    """Queue provider and customer email notifications after a booking is committed."""
    try:
        connection = Redis.from_url(settings.VALKEY_URL, socket_connect_timeout=3)
        try:
            Queue("notifications", connection=connection).enqueue(
                "app.services.service_booking_notifications.deliver_service_booking_notification",
                booking.id,
                job_timeout=60,
                result_ttl=3600,
                failure_ttl=86400,
                retry=Retry(max=3, interval=[10, 30, 60]),
            )
        finally:
            connection.close()
    except Exception:
        log.exception("Could not enqueue service booking notification id=%s", booking.id)


def deliver_service_booking_notification(booking_id: str):
    db = SessionLocal()
    try:
        booking = db.get(ServiceBooking, booking_id)
        if not booking:
            return
        service = db.get(ServiceListing, booking.service_id)
        if not service:
            return
        setting = db.scalar(select(TenantSetting).where(
            TenantSetting.tenant_id == booking.tenant_id,
            TenantSetting.key == "business_profile",
        ))
        profile = setting.value if setting and isinstance(setting.value, dict) else {}
        tenant = db.get(Tenant, booking.tenant_id)
        owner = db.get(User, tenant.owner_user_id) if tenant and tenant.owner_user_id else None
        provider_email = str(profile.get("email") or (owner.email if owner else "") or "").strip()
        customer = db.get(User, booking.customer_id) if booking.customer_id else None
        customer_email = str((customer.email if customer else booking.guest_email) or "").strip()
        recipients = list(dict.fromkeys(x for x in (provider_email, customer_email) if x))
        if not recipients or not settings.SMTP_HOST or not settings.SMTP_FROM:
            log.info("Service booking email is not configured id=%s", booking.id)
            return
        start = booking.starts_at.strftime("%d %b %Y, %I:%M %p UTC")
        customer_name = customer.full_name if customer else booking.guest_name
        customer_phone = customer.phone if customer else booking.guest_phone
        body = (
            f"Service booking request {booking.booking_number}\n\n"
            f"Service: {service.name}\n"
            f"Customer: {customer_name or 'Customer'}\n"
            f"Email: {customer_email or 'Not provided'}\n"
            f"Mobile: {customer_phone or 'Not provided'}\n"
            f"Appointment: {start}\n"
            f"Service address: {booking.service_address or 'Not provided'}\n"
            f"Quoted amount: {booking.currency} {booking.quoted_price if booking.quoted_price is not None else 'On request'}\n"
            f"Status: {booking.status}\n"
            f"Customer note: {booking.customer_note or 'None'}\n\n"
            "The provider can review and update this request from the retailer dashboard."
        )
        message = EmailMessage()
        message["Subject"] = f"Service booking request {booking.booking_number}"
        message["From"] = settings.SMTP_FROM
        message["To"] = provider_email or customer_email
        if provider_email and customer_email and provider_email != customer_email:
            message["Cc"] = customer_email
        message.set_content(body)
        smtp_class = smtplib.SMTP_SSL if settings.SMTP_USE_SSL else smtplib.SMTP
        with smtp_class(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as server:
            if settings.SMTP_STARTTLS and not settings.SMTP_USE_SSL:
                server.starttls()
            if settings.SMTP_USER:
                server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            server.send_message(message)
    except Exception:
        log.exception("Service booking email delivery failed id=%s", booking_id)
        raise
    finally:
        db.close()
