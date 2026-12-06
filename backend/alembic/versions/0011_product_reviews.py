from alembic import op
import sqlalchemy as sa
revision = '0011_product_reviews'
down_revision = '0010_order_notifications'
branch_labels = None
depends_on = None

def upgrade():
    op.create_table('product_reviews',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('product_id', sa.String(36), sa.ForeignKey('products.id', ondelete='CASCADE'), nullable=False),
        sa.Column('customer_id', sa.String(36), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('rating', sa.Integer(), nullable=False),
        sa.Column('comment', sa.Text(), nullable=False),
        sa.Column('is_visible', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('is_deleted', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('verified_purchase', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('moderated_by', sa.String(36), sa.ForeignKey('users.id', ondelete='SET NULL')),
        sa.Column('moderation_note', sa.String(500)),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('product_id', 'customer_id', name='uq_product_review_customer'))
    op.create_index('ix_product_reviews_product_id', 'product_reviews', ['product_id'])
    op.create_index('ix_product_reviews_customer_id', 'product_reviews', ['customer_id'])
    op.create_index('ix_product_reviews_is_visible', 'product_reviews', ['is_visible'])
    op.create_index('ix_product_reviews_is_deleted', 'product_reviews', ['is_deleted'])
    op.create_index('ix_product_reviews_public', 'product_reviews', ['product_id', 'is_visible', 'is_deleted'])

def downgrade():
    op.drop_index('ix_product_reviews_public', table_name='product_reviews')
    op.drop_index('ix_product_reviews_is_deleted', table_name='product_reviews')
    op.drop_index('ix_product_reviews_is_visible', table_name='product_reviews')
    op.drop_index('ix_product_reviews_customer_id', table_name='product_reviews')
    op.drop_index('ix_product_reviews_product_id', table_name='product_reviews')
    op.drop_table('product_reviews')
