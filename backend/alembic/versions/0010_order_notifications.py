from alembic import op
import sqlalchemy as sa
revision='0010_order_notifications'
down_revision='0009_dual_razorpay_billing'
branch_labels=None
depends_on=None
def upgrade():
 op.create_table('order_notifications',
  sa.Column('id',sa.String(36),primary_key=True),
  sa.Column('order_id',sa.String(36),sa.ForeignKey('retail_orders.id',ondelete='CASCADE'),nullable=False),
  sa.Column('event',sa.String(40),nullable=False),
  sa.Column('title',sa.String(220),nullable=False),
  sa.Column('message',sa.Text(),nullable=False),
  sa.Column('details',sa.JSON(),nullable=True),
  sa.Column('is_read',sa.Boolean(),nullable=False,server_default=sa.false()),
  sa.Column('email_status',sa.String(30),nullable=False,server_default='pending'),
  sa.Column('whatsapp_status',sa.String(30),nullable=False,server_default='pending'),
  sa.Column('created_at',sa.DateTime(timezone=True),nullable=False))
 op.create_index('ix_order_notifications_order_id','order_notifications',['order_id'])
 op.create_index('ix_order_notifications_event','order_notifications',['event'])
 op.create_index('ix_order_notifications_is_read','order_notifications',['is_read'])
 op.create_index('ix_order_notifications_created_at','order_notifications',['created_at'])
def downgrade():
 op.drop_table('order_notifications')
