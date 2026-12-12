from decimal import Decimal, ROUND_HALF_UP
from sqlalchemy import select
from app.models import MarketplaceSellerLedger, RetailOrder

CENT = Decimal("0.01")
RATE = Decimal("15.00")


def record_marketplace_sale_ledger(db, order: RetailOrder):
    """Create one auditable 15% commission record for a paid tenant order."""
    if not order.tenant_id or order.payment_status != "paid":
        return None
    existing = db.scalar(select(MarketplaceSellerLedger).where(
        MarketplaceSellerLedger.order_id == order.id).with_for_update())
    if existing:
        return existing
    commission_base = max(
        Decimal("0.00"),
        Decimal(str(order.subtotal or 0)) - Decimal(str(order.discount or 0)),
    )
    commission = (commission_base * RATE / Decimal("100")).quantize(CENT, rounding=ROUND_HALF_UP)
    gross = Decimal(str(order.total or 0)).quantize(CENT, rounding=ROUND_HALF_UP)
    payable = max(Decimal("0.00"), gross - commission)
    row = MarketplaceSellerLedger(
        tenant_id=order.tenant_id,
        order_id=order.id,
        gross_amount=gross,
        platform_commission_rate=RATE,
        platform_commission=commission,
        seller_payable=payable,
        currency=order.currency or "INR",
        status="payable",
    )
    db.add(row)
    db.flush()
    return row
