from types import SimpleNamespace

from app.api.tryon import effective_product_tenant_id

class FakeDB:
    def __init__(self, owners):
        self.owners = owners
        self.lookups = []

    def scalar(self, statement):
        compiled = statement.compile()
        owner_id = compiled.params.get("owner_user_id_1")
        self.lookups.append(owner_id)
        return self.owners.get(owner_id)


def test_tryon_resolves_legacy_product_by_created_by_when_retailer_id_is_missing():
    db = FakeDB({"retailer-owner": "tenant-1"})
    product = SimpleNamespace(tenant_id=None, retailer_id=None, created_by="retailer-owner")

    assert effective_product_tenant_id(db, product) == "tenant-1"
    assert db.lookups == ["retailer-owner"]


def test_tryon_falls_back_to_created_by_if_legacy_retailer_id_is_stale():
    db = FakeDB({"creator-owner": "tenant-2"})
    product = SimpleNamespace(tenant_id=None, retailer_id="stale-owner", created_by="creator-owner")

    assert effective_product_tenant_id(db, product) == "tenant-2"
    assert db.lookups == ["stale-owner", "creator-owner"]


def test_explicit_product_tenant_id_takes_precedence():
    db = FakeDB({})
    product = SimpleNamespace(tenant_id="tenant-explicit", retailer_id="owner", created_by="creator")

    assert effective_product_tenant_id(db, product) == "tenant-explicit"
    assert db.lookups == []
