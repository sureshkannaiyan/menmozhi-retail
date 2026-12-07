"""Add retained commerce activity, order lifecycle history and customer issues.

Revision ID: 0019_commerce_history_issues
Revises: 0018_guest_tryon_credits
"""
from alembic import op
import sqlalchemy as sa

revision = "0019_commerce_history_issues"
down_revision = "0018_guest_tryon_credits"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "commerce_activity_events",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("product_id", sa.String(length=36), sa.ForeignKey("products.id", ondelete="SET NULL"), nullable=True),
        sa.Column("variant_id", sa.String(length=36), sa.ForeignKey("product_variants.id", ondelete="SET NULL"), nullable=True),
        sa.Column("product_name", sa.String(length=220), nullable=False),
        sa.Column("sku", sa.String(length=80), nullable=True),
        sa.Column("variant_name", sa.String(length=160), nullable=True),
        sa.Column("quantity", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("unit_price", sa.Numeric(14, 2), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="INR"),
        sa.Column("extra_data", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_commerce_activity_events_user_id", "commerce_activity_events", ["user_id"])
    op.create_index("ix_commerce_activity_events_event_type", "commerce_activity_events", ["event_type"])
    op.create_index("ix_commerce_activity_events_product_id", "commerce_activity_events", ["product_id"])
    op.create_index("ix_commerce_activity_events_created_at", "commerce_activity_events", ["created_at"])

    op.create_table(
        "retail_order_status_events",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("order_id", sa.String(length=36), sa.ForeignKey("retail_orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("actor_user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("previous_status", sa.String(length=30), nullable=True),
        sa.Column("new_status", sa.String(length=30), nullable=False),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_retail_order_status_events_order_id", "retail_order_status_events", ["order_id"])
    op.create_index("ix_retail_order_status_events_actor_user_id", "retail_order_status_events", ["actor_user_id"])
    op.create_index("ix_retail_order_status_events_new_status", "retail_order_status_events", ["new_status"])
    op.create_index("ix_retail_order_status_events_created_at", "retail_order_status_events", ["created_at"])
    # Preserve the latest known state for orders that existed before timeline tracking.
    op.execute("""
        INSERT INTO retail_order_status_events
            (id, order_id, actor_user_id, previous_status, new_status, note, created_at)
        SELECT id, id, user_id, NULL, status, 'Historical status snapshot at timeline rollout', created_at
        FROM retail_orders
    """)

    op.create_table(
        "customer_issues",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("issue_number", sa.String(length=40), nullable=False, unique=True),
        sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("order_id", sa.String(length=36), sa.ForeignKey("retail_orders.id", ondelete="SET NULL"), nullable=True),
        sa.Column("assigned_to_user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("subject", sa.String(length=180), nullable=False),
        sa.Column("category", sa.String(length=40), nullable=False, server_default="general"),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="open"),
        sa.Column("priority", sa.String(length=20), nullable=False, server_default="normal"),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_customer_issues_issue_number", "customer_issues", ["issue_number"])
    op.create_index("ix_customer_issues_user_id", "customer_issues", ["user_id"])
    op.create_index("ix_customer_issues_order_id", "customer_issues", ["order_id"])
    op.create_index("ix_customer_issues_assigned_to_user_id", "customer_issues", ["assigned_to_user_id"])
    op.create_index("ix_customer_issues_category", "customer_issues", ["category"])
    op.create_index("ix_customer_issues_status", "customer_issues", ["status"])
    op.create_index("ix_customer_issues_priority", "customer_issues", ["priority"])
    op.create_index("ix_customer_issues_created_at", "customer_issues", ["created_at"])

    op.create_table(
        "customer_issue_messages",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("issue_id", sa.String(length=36), sa.ForeignKey("customer_issues.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sender_user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("is_internal", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_customer_issue_messages_issue_id", "customer_issue_messages", ["issue_id"])
    op.create_index("ix_customer_issue_messages_sender_user_id", "customer_issue_messages", ["sender_user_id"])
    op.create_index("ix_customer_issue_messages_created_at", "customer_issue_messages", ["created_at"])


def downgrade():
    op.drop_index("ix_customer_issue_messages_created_at", table_name="customer_issue_messages")
    op.drop_index("ix_customer_issue_messages_sender_user_id", table_name="customer_issue_messages")
    op.drop_index("ix_customer_issue_messages_issue_id", table_name="customer_issue_messages")
    op.drop_table("customer_issue_messages")

    op.drop_index("ix_customer_issues_created_at", table_name="customer_issues")
    op.drop_index("ix_customer_issues_priority", table_name="customer_issues")
    op.drop_index("ix_customer_issues_status", table_name="customer_issues")
    op.drop_index("ix_customer_issues_category", table_name="customer_issues")
    op.drop_index("ix_customer_issues_assigned_to_user_id", table_name="customer_issues")
    op.drop_index("ix_customer_issues_order_id", table_name="customer_issues")
    op.drop_index("ix_customer_issues_user_id", table_name="customer_issues")
    op.drop_index("ix_customer_issues_issue_number", table_name="customer_issues")
    op.drop_table("customer_issues")

    op.drop_index("ix_retail_order_status_events_created_at", table_name="retail_order_status_events")
    op.drop_index("ix_retail_order_status_events_new_status", table_name="retail_order_status_events")
    op.drop_index("ix_retail_order_status_events_actor_user_id", table_name="retail_order_status_events")
    op.drop_index("ix_retail_order_status_events_order_id", table_name="retail_order_status_events")
    op.drop_table("retail_order_status_events")

    op.drop_index("ix_commerce_activity_events_created_at", table_name="commerce_activity_events")
    op.drop_index("ix_commerce_activity_events_product_id", table_name="commerce_activity_events")
    op.drop_index("ix_commerce_activity_events_event_type", table_name="commerce_activity_events")
    op.drop_index("ix_commerce_activity_events_user_id", table_name="commerce_activity_events")
    op.drop_table("commerce_activity_events")
