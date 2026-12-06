from alembic import op
import sqlalchemy as sa
revision = '0012_photo_processing_consent'
down_revision = '0011_product_reviews'
branch_labels = None
depends_on = None

def upgrade():
    op.create_table('user_privacy_consents',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('user_id', sa.String(36), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, unique=True),
        sa.Column('ai_photo_processing', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('photo_server_storage', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('policy_version', sa.String(30), nullable=False, server_default='2026-12-06-v1'),
        sa.Column('consented_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('withdrawn_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('source', sa.String(30), nullable=False, server_default='registration'),
        sa.Column('ip_address', sa.String(64), nullable=True),
        sa.Column('user_agent', sa.Text(), nullable=True))
    op.create_index('ix_user_privacy_consents_user_id', 'user_privacy_consents', ['user_id'])
    op.add_column('tryon_jobs', sa.Column('photo_storage_consent', sa.Boolean(), nullable=False, server_default=sa.false()))

def downgrade():
    op.drop_column('tryon_jobs', 'photo_storage_consent')
    op.drop_index('ix_user_privacy_consents_user_id', table_name='user_privacy_consents')
    op.drop_table('user_privacy_consents')
