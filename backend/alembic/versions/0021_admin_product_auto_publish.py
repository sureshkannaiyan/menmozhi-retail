"""Publish existing pending products created by showroom administrators.

Revision ID: 0021_admin_product_auto_publish
Revises: 0020_retailer_ai_billing
"""
from alembic import op

revision = "0021_admin_product_auto_publish"
down_revision = "0020_retailer_ai_billing"
branch_labels = None
depends_on = None


def upgrade():
    # Admin-created products are trusted showroom catalogue entries. Publish
    # only active products still waiting for approval; staff-created products
    # and any previously rejected/archived products remain unchanged.
    op.execute("""
        UPDATE products AS p
        SET status = 'approved',
            is_published = TRUE
        FROM users AS u
        JOIN roles AS r ON r.id = u.role_id
        WHERE p.created_by = u.id
          AND r.code IN ('admin', 'super_admin')
          AND p.status = 'pending_approval'
          AND p.is_published = FALSE
          AND p.is_archived = FALSE
    """)


def downgrade():
    # Intentionally no-op: reversing this data migration by role/status would
    # also unpublish products that may have been edited or approved later.
    pass
