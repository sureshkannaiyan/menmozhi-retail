"""Introduce retailer tenants and backfill safely attributable business data.

Revision ID: 0024_multi_tenant_foundation
Revises: 0023_buyer_gst_refund_audit
"""
import re
import uuid
from alembic import op
import sqlalchemy as sa

revision = "0024_multi_tenant_foundation"
down_revision = "0023_buyer_gst_refund_audit"
branch_labels = None
depends_on = None


def _slug(value):
    value = re.sub(r"[^a-z0-9]+", "-", (value or "").strip().lower()).strip("-")
    return value[:80].strip("-") or "store"


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("tenants"):
        op.create_table(
            "tenants",
            sa.Column("id", sa.String(36), primary_key=True),
            # The owner ID is validated by application logic. Omitting a FK avoids
            # a circular dependency with users.tenant_id on fresh installations.
            sa.Column("owner_user_id", sa.String(36), nullable=False, unique=True),
            sa.Column("slug", sa.String(80), nullable=False, unique=True),
            sa.Column("display_name", sa.String(160), nullable=False),
            sa.Column("custom_domain", sa.String(255), nullable=True, unique=True),
            sa.Column("status", sa.String(20), nullable=False, server_default="active"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
    inspector = sa.inspect(bind)
    tenant_indexes = {item["name"] for item in inspector.get_indexes("tenants")}
    for index_name, columns in (
        ("ix_tenants_owner_user_id", ["owner_user_id"]),
        ("ix_tenants_slug", ["slug"]),
        ("ix_tenants_custom_domain", ["custom_domain"]),
        ("ix_tenants_status", ["status"]),
    ):
        if index_name not in tenant_indexes:
            op.create_index(index_name, "tenants", columns)

    inspector = sa.inspect(bind)
    if not inspector.has_table("tenant_settings"):
        op.create_table(
            "tenant_settings",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
            sa.Column("key", sa.String(100), nullable=False),
            sa.Column("value", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("tenant_id", "key", name="uq_tenant_settings_tenant_key"),
        )
    inspector = sa.inspect(bind)
    if "ix_tenant_settings_tenant_id" not in {item["name"] for item in inspector.get_indexes("tenant_settings")}:
        op.create_index("ix_tenant_settings_tenant_id", "tenant_settings", ["tenant_id"])

    # Some original revisions create tables from the current ORM models rather
    # than immutable DDL snapshots. On a fresh database those tables may already
    # contain tenant_id (without a FK); existing installations will not. Make
    # this revision safe for both upgrade paths.
    bind = op.get_bind()
    for table in ("users", "branches", "categories", "products", "product_variants", "retail_orders",
                  "shopping_cart_items", "wishlist_items", "commerce_activity_events", "tryon_jobs"):
        inspector = sa.inspect(bind)
        columns = {column["name"] for column in inspector.get_columns(table)}
        if "tenant_id" not in columns:
            op.add_column(table, sa.Column("tenant_id", sa.String(36), nullable=True))
        inspector = sa.inspect(bind)
        foreign_keys = inspector.get_foreign_keys(table)
        fk_name = f"fk_{table}_tenant_id_tenants"
        if not any(
            fk.get("name") == fk_name
            or (fk.get("constrained_columns") == ["tenant_id"] and fk.get("referred_table") == "tenants")
            for fk in foreign_keys
        ):
            op.create_foreign_key(
                fk_name,
                table, "tenants", ["tenant_id"], ["id"], ondelete="SET NULL"
            )
        inspector = sa.inspect(bind)
        index_names = {index["name"] for index in inspector.get_indexes(table)}
        index_name = f"ix_{table}_tenant_id"
        if index_name not in index_names:
            op.create_index(index_name, table, ["tenant_id"])

    # Replace installation-wide unique indexes with tenant-scoped indexes.
    # The migration preserves a separate global namespace for rows with tenant_id NULL.
    index_specs = (
        ("categories", "slug", "ix_categories_slug", (
            ("uq_categories_tenant_slug", ["tenant_id", "slug"], "tenant_id IS NOT NULL"),
            ("uq_categories_global_slug", ["slug"], "tenant_id IS NULL"),
        )),
        ("products", "sku", "ix_products_sku", (
            ("uq_products_tenant_sku", ["tenant_id", "sku"], "tenant_id IS NOT NULL"),
            ("uq_products_global_sku", ["sku"], "tenant_id IS NULL"),
        )),
        ("products", "barcode", "ix_products_barcode", (
            ("uq_products_tenant_barcode", ["tenant_id", "barcode"], "tenant_id IS NOT NULL AND barcode IS NOT NULL"),
            ("uq_products_global_barcode", ["barcode"], "tenant_id IS NULL AND barcode IS NOT NULL"),
        )),
        ("product_variants", "sku", "ix_product_variants_sku", (
            ("uq_product_variants_tenant_sku", ["tenant_id", "sku"], "tenant_id IS NOT NULL"),
            ("uq_product_variants_global_sku", ["sku"], "tenant_id IS NULL"),
        )),
        ("product_variants", "barcode", "ix_product_variants_barcode", (
            ("uq_product_variants_tenant_barcode", ["tenant_id", "barcode"], "tenant_id IS NOT NULL AND barcode IS NOT NULL"),
            ("uq_product_variants_global_barcode", ["barcode"], "tenant_id IS NULL AND barcode IS NOT NULL"),
        )),
        ("branches", "code", "ix_branches_code", (
            ("uq_branches_tenant_code", ["tenant_id", "code"], "tenant_id IS NOT NULL"),
            ("uq_branches_global_code", ["code"], "tenant_id IS NULL"),
        )),
    )
    for table, column, legacy_index, scoped_indexes in index_specs:
        inspector = sa.inspect(bind)
        indexes = {item["name"]: item for item in inspector.get_indexes(table)}
        legacy = indexes.get(legacy_index)
        if legacy and legacy.get("unique"):
            op.drop_index(legacy_index, table_name=table)
            indexes.pop(legacy_index, None)
        if legacy_index not in indexes:
            op.create_index(legacy_index, table, [column], unique=False)
        for index_name, columns, predicate in scoped_indexes:
            inspector = sa.inspect(bind)
            present = {item["name"] for item in inspector.get_indexes(table)}
            if index_name not in present:
                op.create_index(
                    index_name,
                    table,
                    columns,
                    unique=True,
                    postgresql_where=sa.text(predicate),
                    sqlite_where=sa.text(predicate),
                )

    bind = op.get_bind()
    retailers = bind.execute(sa.text("""
        SELECT u.id, u.full_name, u.email
        FROM users AS u
        JOIN roles AS r ON r.id = u.role_id
        WHERE r.code = 'admin'
        ORDER BY u.created_at, u.id
    """)).mappings().all()

    shared_profile = {}
    if len(retailers) == 1:
        row = bind.execute(sa.text("""
            SELECT value FROM business_settings
            WHERE key IN ('business_profile', 'profile')
            ORDER BY CASE WHEN key = 'business_profile' THEN 0 ELSE 1 END
            LIMIT 1
        """)).first()
        if row and isinstance(row[0], dict):
            shared_profile = row[0]

    used_slugs = set()
    for retailer in retailers:
        owner_id = retailer["id"]
        display_name = (
            (shared_profile.get("display_name") or shared_profile.get("legal_name"))
            if len(retailers) == 1 else None
        ) or retailer["full_name"] or retailer["email"].split("@", 1)[0]
        base = _slug(display_name)
        slug = base
        suffix = 2
        while slug in used_slugs:
            tail = f"-{suffix}"
            slug = f"{base[:80-len(tail)]}{tail}"
            suffix += 1
        used_slugs.add(slug)
        bind.execute(sa.text("""
            INSERT INTO tenants (id, owner_user_id, slug, display_name, custom_domain, status, created_at, updated_at)
            VALUES (:id, :owner_user_id, :slug, :display_name, NULL, 'active', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
        """), {
            "id": owner_id,
            "owner_user_id": owner_id,
            "slug": slug,
            "display_name": display_name[:160],
        })

    # Retailer and staff accounts receive a tenant only when an existing retailer
    # owner link resolves to a tenant. Customer accounts remain platform identities;
    # a customer may shop with more than one retailer.
    op.execute("""
        UPDATE users
        SET tenant_id = id
        WHERE id IN (SELECT owner_user_id FROM tenants)
    """)
    op.execute("""
        UPDATE users AS staff
        SET tenant_id = COALESCE(
            (SELECT id FROM tenants WHERE owner_user_id = staff.retailer_id),
            (SELECT id FROM tenants WHERE owner_user_id = staff.parent_user_id)
        )
        WHERE staff.tenant_id IS NULL
          AND staff.role_id IN (SELECT id FROM roles WHERE code IN ('end_user', 'staff', 'manager'))
    """)

    op.execute("""
        UPDATE branches AS b
        SET tenant_id = t.id
        FROM tenants AS t
        WHERE b.tenant_id IS NULL AND t.owner_user_id = b.retailer_id
    """)
    op.execute("""
        UPDATE products AS p
        SET tenant_id = t.id
        FROM tenants AS t
        WHERE p.tenant_id IS NULL AND t.owner_user_id = p.retailer_id
    """)
    op.execute("""
        UPDATE products AS p
        SET tenant_id = u.tenant_id
        FROM users AS u
        WHERE p.tenant_id IS NULL AND p.created_by = u.id AND u.tenant_id IS NOT NULL
    """)
    op.execute("""
        UPDATE product_variants AS v
        SET tenant_id = p.tenant_id
        FROM products AS p
        WHERE v.product_id = p.id AND v.tenant_id IS NULL AND p.tenant_id IS NOT NULL
    """)
    op.execute("""
        UPDATE categories AS c
        SET tenant_id = (
            SELECT MIN(p.tenant_id)
            FROM products AS p
            WHERE p.category_id = c.id AND p.tenant_id IS NOT NULL
            GROUP BY p.category_id
            HAVING COUNT(DISTINCT p.tenant_id) = 1
        )
        WHERE c.tenant_id IS NULL
    """)
    op.execute("""
        UPDATE retail_orders AS o
        SET tenant_id = t.id
        FROM tenants AS t
        WHERE o.tenant_id IS NULL AND t.owner_user_id = o.retailer_id
    """)
    op.execute("""
        UPDATE retail_orders AS o
        SET tenant_id = (
            SELECT MIN(p.tenant_id)
            FROM retail_order_items AS oi
            JOIN products AS p ON p.id = oi.product_id
            WHERE oi.order_id = o.id AND p.tenant_id IS NOT NULL
            GROUP BY oi.order_id
            HAVING COUNT(DISTINCT p.tenant_id) = 1
        )
        WHERE o.tenant_id IS NULL
    """)
    op.execute("""
        UPDATE shopping_cart_items AS ci
        SET tenant_id = p.tenant_id
        FROM products AS p
        WHERE ci.product_id = p.id AND ci.tenant_id IS NULL AND p.tenant_id IS NOT NULL
    """)
    op.execute("""
        UPDATE wishlist_items AS wi
        SET tenant_id = p.tenant_id
        FROM products AS p
        WHERE wi.product_id = p.id AND wi.tenant_id IS NULL AND p.tenant_id IS NOT NULL
    """)

    op.execute("""
        UPDATE commerce_activity_events AS e
        SET tenant_id = p.tenant_id
        FROM products AS p
        WHERE e.product_id = p.id AND e.tenant_id IS NULL AND p.tenant_id IS NOT NULL
    """)
    op.execute("""
        UPDATE commerce_activity_events AS e
        SET tenant_id = o.tenant_id
        FROM retail_orders AS o
        WHERE e.tenant_id IS NULL
          AND e.extra_data->>'order_id' = o.id
          AND o.tenant_id IS NOT NULL
    """)
    op.execute("""
        UPDATE tryon_jobs AS j
        SET tenant_id = p.tenant_id
        FROM products AS p
        WHERE j.product_id = p.id AND j.tenant_id IS NULL AND p.tenant_id IS NOT NULL
    """)
    op.execute("""
        UPDATE tryon_jobs AS j
        SET tenant_id = u.tenant_id
        FROM users AS u
        WHERE j.shopper_id = u.id AND j.tenant_id IS NULL AND u.tenant_id IS NOT NULL
    """)

    op.execute("""
        UPDATE commerce_activity_events AS e
        SET tenant_id = p.tenant_id
        FROM products AS p
        WHERE e.product_id = p.id AND e.tenant_id IS NULL AND p.tenant_id IS NOT NULL
    """)
    op.execute("""
        UPDATE commerce_activity_events AS e
        SET tenant_id = o.tenant_id
        FROM retail_orders AS o
        WHERE e.tenant_id IS NULL
          AND e.extra_data->>'order_id' = o.id
          AND o.tenant_id IS NOT NULL
    """)
    op.execute("""
        UPDATE tryon_jobs AS j
        SET tenant_id = p.tenant_id
        FROM products AS p
        WHERE j.product_id = p.id AND j.tenant_id IS NULL AND p.tenant_id IS NOT NULL
    """)
    op.execute("""
        UPDATE tryon_jobs AS j
        SET tenant_id = u.tenant_id
        FROM users AS u
        WHERE j.shopper_id = u.id AND j.tenant_id IS NULL AND u.tenant_id IS NOT NULL
    """)

    # Preserve legacy single-storefront settings only when one retailer owns the
    # installation. With multiple retailers, global settings are not copied into
    # every tenant because doing so could disclose another shop's business identity.
    if len(retailers) == 1:
        tenant_id = retailers[0]["id"]
        settings = bind.execute(sa.text("""
            SELECT key, value FROM business_settings
            WHERE key IN ('business_profile', 'profile', 'business_branding', 'homepage_settings', 'commerce_settings')
        """)).mappings().all()
        copied = set()
        for row in settings:
            key = row["key"]
            if key == "profile":
                key = "business_profile"
            if key in copied:
                continue
            copied.add(key)
            statement = sa.text("""
                INSERT INTO tenant_settings (id, tenant_id, key, value, created_at, updated_at)
                VALUES (:id, :tenant_id, :key, :value, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                ON CONFLICT (tenant_id, key) DO NOTHING
            """).bindparams(sa.bindparam("value", type_=sa.JSON()))
            bind.execute(statement, {
                "id": str(uuid.uuid4()),
                "tenant_id": tenant_id,
                "key": key,
                "value": row["value"],
            })


def downgrade():
    for table in ("wishlist_items", "shopping_cart_items", "retail_orders", "product_variants",
                  "products", "categories", "branches", "users"):
        op.drop_index(f"ix_{table}_tenant_id", table_name=table)
        op.drop_constraint(f"fk_{table}_tenant_id_tenants", table, type_="foreignkey")
        op.drop_column(table, "tenant_id")
    op.drop_index("ix_tenant_settings_tenant_id", table_name="tenant_settings")
    op.drop_table("tenant_settings")
    op.drop_index("ix_tenants_status", table_name="tenants")
    op.drop_index("ix_tenants_custom_domain", table_name="tenants")
    op.drop_index("ix_tenants_slug", table_name="tenants")
    op.drop_index("ix_tenants_owner_user_id", table_name="tenants")
    op.drop_table("tenants")
