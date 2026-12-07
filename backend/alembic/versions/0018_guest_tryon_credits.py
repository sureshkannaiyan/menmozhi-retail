"""Add guest Try-On identity, purchased image balances and usage ledger.

Revision ID: 0018_guest_tryon_credits
Revises: 0017_session_device_analytics
"""
from alembic import op
import sqlalchemy as sa

revision = "0018_guest_tryon_credits"
down_revision = "0017_session_device_analytics"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "tryon_guest_sessions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("ip_address", sa.String(length=64), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column("device_type", sa.String(length=20), nullable=False, server_default="kiosk"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_tryon_guest_sessions_user_id", "tryon_guest_sessions", ["user_id"])
    op.create_index("ix_tryon_guest_sessions_token_hash", "tryon_guest_sessions", ["token_hash"])
    op.create_index("ix_tryon_guest_sessions_ip_address", "tryon_guest_sessions", ["ip_address"])
    op.create_index("ix_tryon_guest_sessions_created_at", "tryon_guest_sessions", ["created_at"])
    op.create_index("ix_tryon_guest_sessions_expires_at", "tryon_guest_sessions", ["expires_at"])

    op.add_column("ai_credit_wallets", sa.Column("input_images_balance", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("ai_credit_wallets", sa.Column("output_images_balance", sa.Integer(), nullable=False, server_default="0"))

    op.add_column("tryon_jobs", sa.Column("legacy_credit_units", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("tryon_jobs", sa.Column("purchased_input_units", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("tryon_jobs", sa.Column("purchased_output_units", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("tryon_jobs", sa.Column("input_image_count", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("tryon_jobs", sa.Column("output_image_count", sa.Integer(), nullable=False, server_default="1"))

    # Preserve credits already reserved on in-flight jobs from before this migration.
    op.execute("""
        UPDATE tryon_jobs
        SET legacy_credit_units = credit_units
        WHERE credit_units > 0 AND status IN ('queued', 'processing')
    """)
    # Preserve the original single/four-view image count for historical jobs.
    op.execute("""
        UPDATE tryon_jobs
        SET input_image_count = COALESCE(json_array_length(selected_views), 1),
            output_image_count = COALESCE(json_array_length(selected_views), 1)
    """)

    op.create_table(
        "tryon_credit_purchases",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("wallet_id", sa.String(length=36), sa.ForeignKey("ai_credit_wallets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("owner_user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("input_images", sa.Integer(), nullable=False),
        sa.Column("output_images", sa.Integer(), nullable=False),
        sa.Column("subtotal", sa.Numeric(14, 2), nullable=False),
        sa.Column("gst_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("total_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="INR"),
        sa.Column("gateway_order_id", sa.String(length=120), nullable=False, unique=True),
        sa.Column("gateway_payment_id", sa.String(length=120), nullable=True, unique=True),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="created"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_tryon_credit_purchases_wallet_id", "tryon_credit_purchases", ["wallet_id"])
    op.create_index("ix_tryon_credit_purchases_owner_user_id", "tryon_credit_purchases", ["owner_user_id"])
    op.create_index("ix_tryon_credit_purchases_gateway_order_id", "tryon_credit_purchases", ["gateway_order_id"])
    op.create_index("ix_tryon_credit_purchases_status", "tryon_credit_purchases", ["status"])


def downgrade():
    op.drop_index("ix_tryon_credit_purchases_status", table_name="tryon_credit_purchases")
    op.drop_index("ix_tryon_credit_purchases_gateway_order_id", table_name="tryon_credit_purchases")
    op.drop_index("ix_tryon_credit_purchases_owner_user_id", table_name="tryon_credit_purchases")
    op.drop_index("ix_tryon_credit_purchases_wallet_id", table_name="tryon_credit_purchases")
    op.drop_table("tryon_credit_purchases")
    op.drop_column("tryon_jobs", "output_image_count")
    op.drop_column("tryon_jobs", "input_image_count")
    op.drop_column("tryon_jobs", "purchased_output_units")
    op.drop_column("tryon_jobs", "purchased_input_units")
    op.drop_column("tryon_jobs", "legacy_credit_units")
    op.drop_column("ai_credit_wallets", "output_images_balance")
    op.drop_column("ai_credit_wallets", "input_images_balance")
    op.drop_index("ix_tryon_guest_sessions_expires_at", table_name="tryon_guest_sessions")
    op.drop_index("ix_tryon_guest_sessions_created_at", table_name="tryon_guest_sessions")
    op.drop_index("ix_tryon_guest_sessions_ip_address", table_name="tryon_guest_sessions")
    op.drop_index("ix_tryon_guest_sessions_token_hash", table_name="tryon_guest_sessions")
    op.drop_index("ix_tryon_guest_sessions_user_id", table_name="tryon_guest_sessions")
    op.drop_table("tryon_guest_sessions")
