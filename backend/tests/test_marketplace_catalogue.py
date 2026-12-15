from types import SimpleNamespace

from app.api.marketplace import CATALOGUE, category_catalogue, slugify
from app.services.vto_eligibility import vto_category_allowed


def test_shared_catalogue_covers_products_and_services():
    products = category_catalogue("products")
    services = category_catalogue("services")
    product_names = {item["name"] for item in products["categories"]}
    service_names = {item["name"] for item in services["categories"]}
    assert "Clothing & Fashion" in product_names
    assert "Building Materials" in product_names
    assert "Home Services" in service_names
    assert "Healthcare" in service_names
    assert "Software & IT" in service_names
    assert "Insurance & Finance" in service_names


def test_category_catalogue_has_common_service_types():
    all_services = {sub["name"] for group in CATALOGUE["services"].values() for sub in group}
    assert "Carpentry" in all_services
    assert "Plumbing" in all_services
    assert "Electrical work" in all_services
    assert "Doctors" in all_services
    assert "Hotels" in all_services
    assert "Catering" in all_services


def test_slugify_produces_safe_stable_slugs():
    assert slugify("Beauty & Wellness") == "beauty-wellness"
    assert slugify("  Plywood / Doors ") == "plywood-doors"


def test_virtual_tryon_category_allowlist():
    assert vto_category_allowed(SimpleNamespace(listing_type="products", name="Women's clothing"))
    assert vto_category_allowed(SimpleNamespace(listing_type="products", name="Gold jewellery"))
    assert vto_category_allowed(SimpleNamespace(listing_type="products", name="Beauty & Personal Care"))
    assert vto_category_allowed(SimpleNamespace(listing_type="products", name="Home & Interiors"))
    assert not vto_category_allowed(SimpleNamespace(listing_type="services", name="Interior design"))
    assert vto_category_allowed(SimpleNamespace(listing_type="products", name="Laptop accessories"))
    assert vto_category_allowed(SimpleNamespace(listing_type="products", name="Flooring & Tiles"))
    assert vto_category_allowed(SimpleNamespace(listing_type="products", name="Doors & Windows"))
    assert vto_category_allowed(SimpleNamespace(listing_type="products", name="Furniture"))
