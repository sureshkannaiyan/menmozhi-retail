def vto_category_allowed(category):
    """Allow sellers to opt any product listing into visual try-on.

    The feature is product-driven, not limited to apparel categories: retailers
    may use it for furniture, flooring, doors, interiors and other visual goods.
    Services remain excluded because they are not product images.
    """
    return bool(category and getattr(category, "listing_type", "products") == "products")
