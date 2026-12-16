"""phase 1 foundation"""
from alembic import op
from app.models.core import Tenant, TenantSetting, User, Role, Permission, UserSession, LoginHistory, BusinessSetting, Branch, AuditLog
revision='0001_phase1_foundation'
down_revision=None
branch_labels=None
depends_on=None

def upgrade():
    bind=op.get_bind()
    for model in (Tenant, TenantSetting, Role, Permission, User, UserSession, LoginHistory, BusinessSetting, Branch, AuditLog):
        model.__table__.create(bind=bind, checkfirst=True)

def downgrade():
    bind=op.get_bind()
    for model in (AuditLog, Branch, BusinessSetting, LoginHistory, UserSession, User, Permission, Role, TenantSetting, Tenant):
        model.__table__.drop(bind=bind, checkfirst=True)
