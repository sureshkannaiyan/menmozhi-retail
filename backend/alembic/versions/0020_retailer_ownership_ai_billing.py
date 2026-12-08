"""Add retailer ownership, optional branch inventory, COD and AI subscription ledger.

Revision ID: 0020_retailer_ownership_ai_billing
Revises: 0019_commerce_history_issues
"""
from alembic import op
import sqlalchemy as sa

revision = "0020_retailer_ownership_ai_billing"
down_revision = "0019_commerce_history_issues"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("parent_user_id", sa.String(36), nullable=True))
    op.add_column("users", sa.Column("retailer_id", sa.String(36), nullable=True))
    op.create_foreign_key("fk_users_parent_user", "users", "users", ["parent_user_id"], ["id"], ondelete="SET NULL")
    op.create_foreign_key("fk_users_retailer", "users", "users", ["retailer_id"], ["id"], ondelete="SET NULL")
    op.create_index("ix_users_parent_user_id", "users", ["parent_user_id"])
    op.create_index("ix_users_retailer_id", "users", ["retailer_id"])

    op.add_column("branches", sa.Column("retailer_id", sa.String(36), nullable=True))
    op.create_foreign_key("fk_branches_retailer", "branches", "users", ["retailer_id"], ["id"], ondelete="CASCADE")
    op.create_index("ix_branches_retailer_id", "branches", ["retailer_id"])

    op.add_column("products", sa.Column("retailer_id", sa.String(36), nullable=True))
    op.add_column("products", sa.Column("cod_enabled", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.create_foreign_key("fk_products_retailer", "products", "users", ["retailer_id"], ["id"], ondelete="SET NULL")
    op.create_index("ix_products_retailer_id", "products", ["retailer_id"])

    op.add_column("retail_orders", sa.Column("retailer_id", sa.String(36), nullable=True))
    op.create_foreign_key("fk_retail_orders_retailer", "retail_orders", "users", ["retailer_id"], ["id"], ondelete="SET NULL")
    op.create_index("ix_retail_orders_retailer_id", "retail_orders", ["retailer_id"])

    op.alter_column("inventory", "branch_id", existing_type=sa.String(36), nullable=True)
    op.alter_column("stock_movements", "branch_id", existing_type=sa.String(36), nullable=True)

    op.add_column("ai_credit_transactions", sa.Column("input_images_delta", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("ai_credit_transactions", sa.Column("output_images_delta", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("ai_credit_transactions", sa.Column("input_images_after", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("ai_credit_transactions", sa.Column("output_images_after", sa.Integer(), nullable=False, server_default="0"))

    op.execute("""
        UPDATE users AS u SET retailer_id = u.id
        FROM roles AS r WHERE u.role_id = r.id AND r.code = 'admin' AND u.retailer_id IS NULL
    """)
    op.execute("""
        UPDATE users AS u
        SET retailer_id = (
            SELECT u2.id FROM users u2 JOIN roles r2 ON r2.id = u2.role_id
            WHERE r2.code = 'admin' ORDER BY u2.created_at LIMIT 1
        )
        WHERE u.retailer_id IS NULL
          AND (SELECT count(*) FROM users u2 JOIN roles r2 ON r2.id = u2.role_id WHERE r2.code = 'admin') = 1
          AND u.role_id IN (SELECT id FROM roles WHERE code IN ('end_user','customer'))
    """)
    op.execute("""
        UPDATE branches SET retailer_id = (
            SELECT u.id FROM users u JOIN roles r ON r.id = u.role_id
            WHERE r.code = 'admin' ORDER BY u.created_at LIMIT 1
        )
        WHERE retailer_id IS NULL
          AND (SELECT count(*) FROM users u JOIN roles r ON r.id = u.role_id WHERE r.code = 'admin') = 1
    """)
    op.execute("""
        UPDATE products AS p SET retailer_id = COALESCE(u.retailer_id, u.id)
        FROM users AS u JOIN roles AS r ON r.id = u.role_id
        WHERE p.retailer_id IS NULL AND p.created_by = u.id AND r.code = 'admin'
    """)
    op.execute("""
        UPDATE products AS p SET retailer_id = u.retailer_id
        FROM users AS u
        WHERE p.retailer_id IS NULL AND p.created_by = u.id AND u.retailer_id IS NOT NULL
    """)
    op.execute("""
        UPDATE retail_orders AS o SET retailer_id = (
            SELECT min(p.retailer_id)
            FROM retail_order_items oi JOIN products p ON p.id = oi.product_id
            WHERE oi.order_id = o.id
            GROUP BY oi.order_id
            HAVING count(DISTINCT p.retailer_id) = 1
        )
        WHERE o.retailer_id IS NULL
    """)

    op.create_table(
        "retailer_ai_credit_subscriptions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("razorpay_plan_id", sa.String(120), nullable=False),
        sa.Column("razorpay_subscription_id", sa.String(120), nullable=False, unique=True),
        sa.Column("status", sa.String(30), nullable=False, server_default="created"),
        sa.Column("monthly_fee", sa.Numeric(14, 2), nullable=False, server_default="499.00"),
        sa.Column("currency", sa.String(3), nullable=False, server_default="INR"),
        sa.Column("current_start_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("current_end_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_charge_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_retailer_ai_credit_subscriptions_owner_user_id", "retailer_ai_credit_subscriptions", ["owner_user_id"])
    op.create_index("ix_retailer_ai_credit_subscriptions_razorpay_subscription_id", "retailer_ai_credit_subscriptions", ["razorpay_subscription_id"])
    op.create_index("ix_retailer_ai_credit_subscriptions_status", "retailer_ai_credit_subscriptions", ["status"])
    op.create_index(
        "uq_inventory_no_branch_product_variant",
        "inventory",
        ["product_id", sa.text("COALESCE(variant_id, '')")],
        unique=True,
        postgresql_where=sa.text("branch_id IS NULL"),
    )
    op.execute("""
        INSERT INTO business_settings(key, value)
        SELECT 'retailer_razorpay:' || u.id, bs.value
        FROM business_settings AS bs
        CROSS JOIN users AS u
        JOIN roles AS r ON r.id = u.role_id
        WHERE bs.key = 'retailer_razorpay'
          AND r.code = 'admin'
          AND (SELECT count(*) FROM users ux JOIN roles rx ON rx.id = ux.role_id WHERE rx.code = 'admin') = 1
        ON CONFLICT (key) DO NOTHING
    """)


def downgrade():
    op.drop_index("uq_inventory_no_branch_product_variant", table_name="inventory")
    op.drop_index("ix_retailer_ai_credit_subscriptions_status", table_name="retailer_ai_credit_subscriptions")
    op.drop_index("ix_retailer_ai_credit_subscriptions_razorpay_subscription_id", table_name="retailer_ai_credit_subscriptions")
    op.drop_index("ix_retailer_ai_credit_subscriptions_owner_user_id", table_name="retailer_ai_credit_subscriptions")
    op.drop_table("retailer_ai_credit_subscriptions")
    op.drop_column("ai_credit_transactions", "output_images_after")
    op.drop_column("ai_credit_transactions", "input_images_after")
    op.drop_column("ai_credit_transactions", "output_images_delta")
    op.drop_column("ai_credit_transactions", "input_images_delta")
    op.alter_column("stock_movements", "branch_id", existing_type=sa.String(36), nullable=False)
    op.alter_column("inventory", "branch_id", existing_type=sa.String(36), nullable=False)
    op.drop_index("ix_retail_orders_retailer_id", table_name="retail_orders")
    op.drop_constraint("fk_retail_orders_retailer", "retail_orders", type_="foreignkey")
    op.drop_column("retail_orders", "retailer_id")
    op.drop_index("ix_products_retailer_id", table_name="products")
    op.drop_constraint("fk_products_retailer", "products", type_="foreignkey")
    op.drop_column("products", "cod_enabled")
    op.drop_column("products", "retailer_id")
    op.drop_index("ix_branches_retailer_id", table_name="branches")
    op.drop_constraint("fk_branches_retailer", "branches", type_="foreignkey")
    op.drop_column("branches", "retailer_id")
    op.drop_index("ix_users_retailer_id", table_name="users")
    op.drop_index("ix_users_parent_user_id", table_name="users")
    op.drop_constraint("fk_users_retailer", "users", type_="foreignkey")
    op.drop_constraint("fk_users_parent_user", "users", type_="foreignkey")
    op.drop_column("users", "retailer_id")
    op.drop_column("users", "parent_user_id")
