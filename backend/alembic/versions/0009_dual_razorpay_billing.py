from alembic import op
import sqlalchemy as sa
revision='0009_dual_razorpay_billing'
down_revision='0008_variant_images'
branch_labels=None
depends_on=None
def upgrade():
 op.create_table('client_credit_purchases',sa.Column('id',sa.String(36),primary_key=True),sa.Column('package_id',sa.String(36),sa.ForeignKey('client_credit_packages.id'),nullable=False),sa.Column('wallet_id',sa.String(36),sa.ForeignKey('client_service_wallets.id'),nullable=False),sa.Column('gateway_order_id',sa.String(120),nullable=False,unique=True),sa.Column('gateway_payment_id',sa.String(120),unique=True),sa.Column('amount',sa.Numeric(14,2),nullable=False),sa.Column('credits',sa.Numeric(14,2),nullable=False),sa.Column('status',sa.String(30),nullable=False),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False))
 op.create_index('ix_client_credit_purchases_gateway_order_id','client_credit_purchases',['gateway_order_id'])
 op.create_index('ix_client_credit_purchases_status','client_credit_purchases',['status'])
def downgrade(): op.drop_table('client_credit_purchases')
