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


def adjust_marketplace_ledger_for_refund(db, order: RetailOrder, refunded_amount):
    """Reduce unpaid seller liability after refunds; flag already-settled money for recovery."""
    row = db.scalar(select(MarketplaceSellerLedger).where(
        MarketplaceSellerLedger.order_id == order.id).with_for_update())
    if not row:
        return None
    if row.status == "settled":
        row.status = "recovery_required"
        return row
    refunded = max(Decimal("0.00"), Decimal(str(refunded_amount or 0)))
    original_total = max(Decimal("0.01"), Decimal(str(order.total or 0)))
    remaining_ratio = max(Decimal("0.00"), (original_total-refunded)/original_total)
    remaining_gross = max(Decimal("0.00"), original_total-refunded).quantize(CENT, rounding=ROUND_HALF_UP)
    original_commission = Decimal(str(row.platform_commission))
    remaining_commission = (original_commission*remaining_ratio).quantize(CENT, rounding=ROUND_HALF_UP)
    row.gross_amount = remaining_gross
    row.platform_commission = remaining_commission
    row.seller_payable = max(Decimal("0.00"), remaining_gross-remaining_commission)
    row.status = "reversed" if remaining_gross == 0 else "payable"
    return row
