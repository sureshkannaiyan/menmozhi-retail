from decimal import Decimal
from types import SimpleNamespace

from app.api.storefront import understand_marketplace_query
from app.api.commerce import gst_tax_breakdown
from app.services.marketplace_ledger import record_marketplace_sale_ledger


class FakeDB:
    def __init__(self):
        self.added = []

    def scalar(self, statement):
        return None

    def add(self, row):
        self.added.append(row)

    def flush(self):
        return None


def test_marketplace_query_fallback_understands_terms_without_api_key(monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    understand_marketplace_query.cache_clear()
    parsed = understand_marketplace_query("Silk sarees for wedding in Trichy")
    assert "silk" in parsed["terms"]
    assert "sarees" in parsed["terms"]
    assert parsed["city"] is None
    understand_marketplace_query.cache_clear()


def test_invoice_tax_breakdown_splits_intrastate_gst():
    order = SimpleNamespace(tenant_id=None, buyer_gstin=None, buyer_gst_requested=False,
        address_snapshot={"state": "Tamil Nadu"}, tax_amount=Decimal("18.00"))
    result = gst_tax_breakdown(FakeDB(), order, {"gstin": "33ABCDE1234F1Z5", "state": "Tamil Nadu"})
    assert result["tax_mode"] == "intra_state"
    assert result["cgst"] == "9.00"
    assert result["sgst"] == "9.00"
    assert result["igst"] == "0.00"


def test_invoice_tax_breakdown_uses_igst_for_interstate_supply():
    order = SimpleNamespace(tenant_id=None, buyer_gstin=None, buyer_gst_requested=False,
        address_snapshot={"state": "Kerala"}, tax_amount=Decimal("18.00"))
    result = gst_tax_breakdown(FakeDB(), order, {"gstin": "33ABCDE1234F1Z5", "state": "Tamil Nadu"})
    assert result["tax_mode"] == "inter_state"
    assert result["igst"] == "18.00"


def test_paid_order_creates_one_fifteen_percent_commission_entry():
    db = FakeDB()
    order = SimpleNamespace(tenant_id="tenant-1", id="order-1", payment_status="paid",
        subtotal=Decimal("1000.00"), discount=Decimal("0.00"), total=Decimal("1180.00"), currency="INR")
    row = record_marketplace_sale_ledger(db, order)
    assert row.platform_commission == Decimal("150.00")
    assert row.seller_payable == Decimal("1030.00")
    assert len(db.added) == 1


def test_explicit_unregistered_seller_does_not_fall_back_to_legacy_gstin():
    profile = SimpleNamespace(gst_registered=False, gstin=None, state="Tamil Nadu")
    class ProfileDB(FakeDB):
        def scalar(self, statement):
            return profile
    order = SimpleNamespace(tenant_id="tenant-1", buyer_gstin=None, buyer_gst_requested=False,
        address_snapshot={"state": "Tamil Nadu"}, tax_amount=Decimal("0.00"))
    result = gst_tax_breakdown(ProfileDB(), order, {"gstin": "33ABCDE1234F1Z5", "state": "Tamil Nadu"})
    assert result["tax_mode"] == "no_gst_collected"
    assert result["seller_state_code"] is None


def test_public_marketplace_route_points_to_discovery_feed():
    from app.api.storefront import router, public_marketplace
    route = next(route for route in router.routes if getattr(route, "path", None) == "/storefront/marketplace")
    assert route.endpoint is public_marketplace



def test_product_tenant_resolution_prefers_current_retailer_owner_mapping():
    from app.api.commerce import effective_product_tenant_id

    class TenantDB:
        def scalar(self, statement):
            return "current-tenant"

    product = SimpleNamespace(tenant_id="stale-tenant", retailer_id="retailer-owner")
    assert effective_product_tenant_id(TenantDB(), product) == "current-tenant"


def test_product_tenant_resolution_falls_back_to_tenant_id_without_owner():
    from app.api.commerce import effective_product_tenant_id

    class TenantDB:
        def scalar(self, statement):
            return None

    product = SimpleNamespace(tenant_id="tenant-legacy", retailer_id=None)
    assert effective_product_tenant_id(TenantDB(), product) == "tenant-legacy"
