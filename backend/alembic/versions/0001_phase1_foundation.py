"""phase 1 foundation"""
from alembic import op
from app.core.database import Base
from app.models.core import (
    Tenant, TenantSetting, User, Role, Permission, UserSession,
    LoginHistory, BusinessSetting, Branch, AuditLog,
)

revision = "0001_phase1_foundation"
down_revision = None
branch_labels = None
depends_on = None

# These foundational tables contain a deliberate circular relationship:
# tenants.deleted_by -> users.id, while users.tenant_id -> tenants.id.
# Creating each table individually in declaration order fails on a clean
# PostgreSQL database because the first table references a table not yet made.
FOUNDATION_MODELS = (
    Tenant,
    TenantSetting,
    Role,
    Permission,
    User,
    UserSession,
    LoginHistory,
    BusinessSetting,
    Branch,
    AuditLog,
)


def upgrade():
    bind = op.get_bind()
    # SQLAlchemy's metadata DDL sorter creates tables in dependency order and
    # emits cyclic foreign keys separately on PostgreSQL. checkfirst keeps
    # existing installations safe when this historical migration is rerun
    # against a database where some/all foundation tables already exist.
    Base.metadata.create_all(
        bind=bind,
        tables=[model.__table__ for model in FOUNDATION_MODELS],
        checkfirst=True,
    )


def downgrade():
    bind = op.get_bind()
    Base.metadata.drop_all(
        bind=bind,
        tables=[model.__table__ for model in reversed(FOUNDATION_MODELS)],
        checkfirst=True,
    )
