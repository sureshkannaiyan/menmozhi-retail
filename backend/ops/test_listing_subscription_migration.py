"""Focused PostgreSQL integration test for migration 0036.

Builds the production-equivalent pre-0036 subscription table and stamps the
database at 0035. This deliberately tests 0036 itself without replaying older
historical migrations whose bootstrap uses present-day ORM metadata.
"""
import os
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError


ROOT = Path(__file__).resolve().parents[1]
DATABASE_URL = os.environ["DATABASE_URL"]
engine = create_engine(DATABASE_URL)


def alembic(*args: str) -> None:
    subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=ROOT,
        check=True,
        env=os.environ.copy(),
    )


def scalar(conn, sql, **params):
    return conn.execute(text(sql), params).scalar_one()


def create_pre_0036_schema() -> None:
    """Create only the tables/constraints required by migration 0036."""
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
        conn.execute(text("CREATE TABLE tenants (id VARCHAR(36) PRIMARY KEY)"))
        conn.execute(text("CREATE TABLE users (id VARCHAR(36) PRIMARY KEY)"))
        conn.execute(text("""
            CREATE TABLE marketplace_listing_subscriptions (
                id VARCHAR(36) PRIMARY KEY,
                tenant_id VARCHAR(36) NOT NULL
                    REFERENCES tenants(id) ON DELETE CASCADE,
                owner_user_id VARCHAR(36) NOT NULL
                    REFERENCES users(id) ON DELETE CASCADE,
                razorpay_plan_id VARCHAR(120) NOT NULL,
                razorpay_subscription_id VARCHAR(120) NOT NULL UNIQUE,
                status VARCHAR(30) NOT NULL DEFAULT 'created',
                annual_fee NUMERIC(12, 2) NOT NULL DEFAULT 99.00,
                gst_rate NUMERIC(5, 2) NOT NULL DEFAULT 18.00,
                gst_amount NUMERIC(12, 2) NOT NULL DEFAULT 17.82,
                total_amount NUMERIC(12, 2) NOT NULL DEFAULT 116.82,
                currency VARCHAR(3) NOT NULL DEFAULT 'INR',
                current_start_at TIMESTAMPTZ,
                current_end_at TIMESTAMPTZ,
                next_charge_at TIMESTAMPTZ,
                activated_at TIMESTAMPTZ,
                cancelled_at TIMESTAMPTZ,
                last_payment_id VARCHAR(120),
                created_at TIMESTAMPTZ NOT NULL,
                updated_at TIMESTAMPTZ NOT NULL,
                CONSTRAINT marketplace_listing_subscriptions_tenant_id_key
                    UNIQUE (tenant_id)
            )
        """))
        # 0029 also created a separate unique index in addition to the
        # table-level UNIQUE constraint. Both existed in production.
        conn.execute(text("""
            CREATE UNIQUE INDEX ix_marketplace_listing_subscriptions_tenant_id
            ON marketplace_listing_subscriptions (tenant_id)
        """))
        conn.execute(text("""
            CREATE INDEX ix_marketplace_listing_subscriptions_owner_user_id
            ON marketplace_listing_subscriptions (owner_user_id)
        """))
        conn.execute(text("""
            CREATE UNIQUE INDEX ix_marketplace_listing_subscriptions_razorpay_subscription_id
            ON marketplace_listing_subscriptions (razorpay_subscription_id)
        """))
        conn.execute(text("""
            CREATE INDEX ix_marketplace_listing_subscriptions_status
            ON marketplace_listing_subscriptions (status)
        """))
        conn.execute(text("""
            CREATE TABLE alembic_version (
                version_num VARCHAR(32) NOT NULL PRIMARY KEY
            )
        """))
        conn.execute(text(
            "INSERT INTO alembic_version (version_num) VALUES ('0035_seller_bank_office_profile')"
        ))


def main() -> None:
    create_pre_0036_schema()

    tenant_id = "migration-test-tenant"
    owner_id = "migration-test-owner"
    subscription_id = "migration-test-subscription"
    razorpay_id = "sub_migration_test_legacy"

    with engine.begin() as conn:
        conn.execute(text("INSERT INTO tenants (id) VALUES (:id)"), {"id": tenant_id})
        conn.execute(text("INSERT INTO users (id) VALUES (:id)"), {"id": owner_id})
        conn.execute(text("""
            INSERT INTO marketplace_listing_subscriptions
                (id, tenant_id, owner_user_id, razorpay_plan_id,
                 razorpay_subscription_id, status, annual_fee, gst_rate,
                 gst_amount, total_amount, currency, created_at, updated_at)
            VALUES
                (:id, :tenant, :owner, 'plan_test', :razorpay,
                 'created', 99.00, 18.00, 17.82, 116.82, 'INR', now(), now())
        """), {
            "id": subscription_id, "tenant": tenant_id,
            "owner": owner_id, "razorpay": razorpay_id,
        })

    alembic("upgrade", "head")

    with engine.begin() as conn:
        row = conn.execute(text("""
            SELECT tenant_id, razorpay_subscription_id, status, annual_fee,
                   gst_amount, total_amount, listing_type
            FROM marketplace_listing_subscriptions WHERE id=:id
        """), {"id": subscription_id}).mappings().one()
        assert row["tenant_id"] == tenant_id
        assert row["razorpay_subscription_id"] == razorpay_id
        assert row["status"] == "created"
        assert row["annual_fee"] == Decimal("99.00")
        assert row["gst_amount"] == Decimal("17.82")
        assert row["total_amount"] == Decimal("116.82")
        assert row["listing_type"] == "services"

        conn.execute(text("""
            INSERT INTO marketplace_listing_subscriptions
                (id, tenant_id, owner_user_id, razorpay_plan_id,
                 razorpay_subscription_id, status, annual_fee, gst_rate,
                 gst_amount, total_amount, currency, created_at, updated_at,
                 listing_type)
            VALUES
                ('migration-test-products', :tenant, :owner, 'plan_products',
                 'sub_migration_products', 'created', 49.00, 18.00, 8.82,
                 57.82, 'INR', now(), now(), 'products')
        """), {"tenant": tenant_id, "owner": owner_id})

        assert scalar(
            conn,
            "SELECT count(*) FROM marketplace_listing_subscriptions WHERE tenant_id=:tenant",
            tenant=tenant_id,
        ) == 2
        assert scalar(conn, "SELECT count(*) FROM marketplace_listing_pricing") == 2
        assert scalar(
            conn,
            "SELECT fee FROM marketplace_listing_pricing WHERE listing_type='products'",
        ) == Decimal("49.00")
        assert scalar(
            conn,
            "SELECT fee FROM marketplace_listing_pricing WHERE listing_type='services'",
        ) == Decimal("99.00")

        try:
            with conn.begin_nested():
                conn.execute(text("""
                    INSERT INTO marketplace_listing_subscriptions
                        (id, tenant_id, owner_user_id, razorpay_plan_id,
                         razorpay_subscription_id, status, annual_fee, gst_rate,
                         gst_amount, total_amount, currency, created_at, updated_at,
                         listing_type)
                    VALUES
                        ('migration-test-duplicate', :tenant, :owner, 'plan_dup',
                         'sub_migration_duplicate', 'created', 49.00, 18.00, 8.82,
                         57.82, 'INR', now(), now(), 'products')
                """), {"tenant": tenant_id, "owner": owner_id})
        except IntegrityError:
            pass
        else:
            raise AssertionError("Duplicate products subscription was accepted")

        conn.execute(text(
            "DELETE FROM marketplace_listing_subscriptions WHERE id='migration-test-products'"
        ))

    alembic("downgrade", "0035_seller_bank_office_profile")

    with engine.begin() as conn:
        assert scalar(conn, """
            SELECT count(*) FROM pg_constraint
            WHERE conrelid='marketplace_listing_subscriptions'::regclass
              AND conname='marketplace_listing_subscriptions_tenant_id_key'
        """) == 1
        assert scalar(conn, """
            SELECT count(*) FROM pg_indexes
            WHERE tablename='marketplace_listing_subscriptions'
              AND indexname='ix_marketplace_listing_subscriptions_tenant_id'
              AND indexdef ILIKE '%UNIQUE%'
        """) == 1
        row = conn.execute(text("""
            SELECT razorpay_subscription_id, status, annual_fee
            FROM marketplace_listing_subscriptions WHERE id=:id
        """), {"id": subscription_id}).mappings().one()
        assert row["razorpay_subscription_id"] == razorpay_id
        assert row["status"] == "created"
        assert row["annual_fee"] == Decimal("99.00")

    alembic("upgrade", "head")
    print(
        "PASS: 0036 PostgreSQL upgrade, legacy data preservation, dual listing "
        "types, duplicate protection, downgrade, and re-upgrade"
    )


if __name__ == "__main__":
    main()
