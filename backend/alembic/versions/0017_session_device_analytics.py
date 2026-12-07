"""Add device type and explicit session end timestamps.

Revision ID: 0017_session_device_analytics
Revises: 0016_webhook_events
"""
from alembic import op
import sqlalchemy as sa

revision = "0017_session_device_analytics"
down_revision = "0016_webhook_events"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("user_sessions", sa.Column("device_type", sa.String(length=20), nullable=False, server_default="desktop"))
    op.add_column("user_sessions", sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_user_sessions_device_type", "user_sessions", ["device_type"])
    op.create_index("ix_user_sessions_ended_at", "user_sessions", ["ended_at"])


def downgrade():
    op.drop_index("ix_user_sessions_ended_at", table_name="user_sessions")
    op.drop_index("ix_user_sessions_device_type", table_name="user_sessions")
    op.drop_column("user_sessions", "ended_at")
    op.drop_column("user_sessions", "device_type")
