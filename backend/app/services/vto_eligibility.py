def vto_category_allowed(category):
    """Return whether a product category is eligible for a visual try-on experience."""
    if not category or getattr(category, "listing_type", "products") != "products":
        return False
    name = (category.name or "").strip().lower()
    return any(token in name for token in (
        "clothing", "apparel", "fashion", "wear", "beauty", "makeup", "cosmetic",
        "skincare", "skin care", "haircare", "fragrance", "perfume", "jewellery", "jewelry", "bangle", "necklace", "earring", "pendant",
        "gold", "silver", "diamond", "interior", "home design", "home & interiors",
        "modular kitchen", "wardrobe", "furniture", "room design", "saree",
    ))
