from alembic import op
import sqlalchemy as sa

revision = "0015_address_ai_credits"
down_revision = "0014_user_profile"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column("users", sa.Column("door_number", sa.String(length=80), nullable=True))
    op.add_column("users", sa.Column("building_name", sa.String(length=160), nullable=True))
    op.add_column("users", sa.Column("street_name", sa.String(length=200), nullable=True))
    op.add_column("tryon_jobs", sa.Column("credit_units", sa.Integer(), nullable=False, server_default="0"))
    op.create_table(
        "ai_credit_wallets",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("owner_user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("balance", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ai_credit_wallets_owner_user_id", "ai_credit_wallets", ["owner_user_id"], unique=True)
    op.create_table(
        "ai_credit_transactions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("wallet_id", sa.String(length=36), sa.ForeignKey("ai_credit_wallets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("actor_user_id", sa.String(length=36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("balance_after", sa.Numeric(14, 2), nullable=False),
        sa.Column("kind", sa.String(length=30), nullable=False),
        sa.Column("reference", sa.String(length=100), nullable=True),
        sa.Column("description", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ai_credit_transactions_wallet_id", "ai_credit_transactions", ["wallet_id"])
    op.create_index("ix_ai_credit_transactions_reference", "ai_credit_transactions", ["reference"])

def downgrade():
    op.drop_index("ix_ai_credit_transactions_reference", table_name="ai_credit_transactions")
    op.drop_index("ix_ai_credit_transactions_wallet_id", table_name="ai_credit_transactions")
    op.drop_table("ai_credit_transactions")
    op.drop_index("ix_ai_credit_wallets_owner_user_id", table_name="ai_credit_wallets")
    op.drop_table("ai_credit_wallets")
    op.drop_column("tryon_jobs", "credit_units")
    op.drop_column("users", "street_name")
    op.drop_column("users", "building_name")
    op.drop_column("users", "door_number")
