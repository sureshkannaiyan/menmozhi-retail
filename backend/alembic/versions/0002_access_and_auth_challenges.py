"""Add user permission overrides, branch access and auth challenges."""
from alembic import op
from app.core.database import Base
from app.models import RolePermission, UserPermission, UserBranchAccess, AuthChallenge, CaptchaChallenge

revision = "0002_access_auth"
down_revision = "0001_phase1_foundation"
branch_labels = None
depends_on = None


def upgrade():
    Base.metadata.create_all(bind=op.get_bind(), tables=[
        RolePermission.__table__, UserPermission.__table__, UserBranchAccess.__table__,
        AuthChallenge.__table__, CaptchaChallenge.__table__,
    ])


def downgrade():
    Base.metadata.drop_all(bind=op.get_bind(), tables=[
        CaptchaChallenge.__table__, AuthChallenge.__table__, UserBranchAccess.__table__,
        UserPermission.__table__, RolePermission.__table__,
    ])
