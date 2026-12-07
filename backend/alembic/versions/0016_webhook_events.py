"""Add webhook event ledger and WhatsApp delivery callback reference.

Revision ID: 0016_webhook_events
Revises: 0015_address_ai_credits
"""
from alembic import op
import sqlalchemy as sa

revision = "0016_webhook_events"
down_revision = "0015_address_ai_credits"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column("order_notifications", sa.Column("whatsapp_message_id", sa.String(length=180), nullable=True))
    op.create_index("ix_order_notifications_whatsapp_message_id", "order_notifications", ["whatsapp_message_id"])
    op.create_table(
        "webhook_events",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("event_id", sa.String(length=180), nullable=False),
        sa.Column("event_type", sa.String(length=120), nullable=False),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="received"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("provider", "event_id", name="uq_webhook_provider_event"),
    )
    op.create_index("ix_webhook_events_provider", "webhook_events", ["provider"])
    op.create_index("ix_webhook_events_event_type", "webhook_events", ["event_type"])
    op.create_index("ix_webhook_events_status", "webhook_events", ["status"])

def downgrade():
    op.drop_index("ix_webhook_events_status", table_name="webhook_events")
    op.drop_index("ix_webhook_events_event_type", table_name="webhook_events")
    op.drop_index("ix_webhook_events_provider", table_name="webhook_events")
    op.drop_table("webhook_events")
    op.drop_index("ix_order_notifications_whatsapp_message_id", table_name="order_notifications")
    op.drop_column("order_notifications", "whatsapp_message_id")
