"""PostgreSQL integration test for migration 0036 listing subscription uniqueness.

Runs only against a disposable CI database. It upgrades to 0035, seeds a
legacy subscription, upgrades to head, verifies both listing types can coexist,
then downgrades and upgrades again to verify reversibility.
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


def main() -> None:
    # Start from the real migration chain immediately before 0036.
    alembic("upgrade", "0035_seller_bank_office_profile")

    tenant_id = "migration-test-tenant"
    owner_id = "migration-test-owner"
    subscription_id = "migration-test-subscription"
    razorpay_id = "sub_migration_test_legacy"

    with engine.begin() as conn:
        # CI database only: bypass FK checks for isolated fixture identifiers.
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(
            text(
                """
                INSERT INTO marketplace_listing_subscriptions
                    (id, tenant_id, owner_user_id, razorpay_plan_id,
                     razorpay_subscription_id, status, annual_fee, gst_rate,
                     gst_amount, total_amount, currency, created_at, updated_at)
                VALUES
                    (:id, :tenant, :owner, 'plan_test', :razorpay,
                     'created', 99.00, 18.00, 17.82, 116.82, 'INR',
                     now(), now())
                """
            ),
            {"id": subscription_id, "tenant": tenant_id, "owner": owner_id,
             "razorpay": razorpay_id},
        )

    alembic("upgrade", "head")

    with engine.begin() as conn:
        row = conn.execute(
            text(
                """
                SELECT tenant_id, razorpay_subscription_id, status, annual_fee,
                       gst_amount, total_amount, listing_type
                FROM marketplace_listing_subscriptions WHERE id=:id
                """
            ),
            {"id": subscription_id},
        ).mappings().one()
        assert row["tenant_id"] == tenant_id
        assert row["razorpay_subscription_id"] == razorpay_id
        assert row["status"] == "created"
        assert row["annual_fee"] == Decimal("99.00")
        assert row["gst_amount"] == Decimal("17.82")
        assert row["total_amount"] == Decimal("116.82")
        assert row["listing_type"] == "services"

        # A tenant may now have one subscription for each listing type.
        conn.execute(
            text(
                """
                INSERT INTO marketplace_listing_subscriptions
                    (id, tenant_id, owner_user_id, razorpay_plan_id,
                     razorpay_subscription_id, status, annual_fee, gst_rate,
                     gst_amount, total_amount, currency, created_at, updated_at,
                     listing_type)
                VALUES
                    ('migration-test-products', :tenant, :owner, 'plan_products',
                     'sub_migration_products', 'created', 49.00, 18.00, 8.82,
                     57.82, 'INR', now(), now(), 'products')
                """
            ),
            {"tenant": tenant_id, "owner": owner_id},
        )
        assert scalar(
            conn,
            "SELECT count(*) FROM marketplace_listing_subscriptions WHERE tenant_id=:tenant",
            tenant=tenant_id,
        ) == 2
        assert scalar(
            conn,
            "SELECT count(*) FROM marketplace_listing_pricing",
        ) == 2
        assert scalar(
            conn,
            "SELECT fee FROM marketplace_listing_pricing WHERE listing_type='products'",
        ) == 49
        assert scalar(
            conn,
            "SELECT fee FROM marketplace_listing_pricing WHERE listing_type='services'",
        ) == 99

        # The composite key still prevents duplicate subscriptions of same type.
        try:
            with conn.begin_nested():
                conn.execute(
                    text(
                        """
                        INSERT INTO marketplace_listing_subscriptions
                            (id, tenant_id, owner_user_id, razorpay_plan_id,
                             razorpay_subscription_id, status, annual_fee, gst_rate,
                             gst_amount, total_amount, currency, created_at, updated_at,
                             listing_type)
                        VALUES
                            ('migration-test-duplicate', :tenant, :owner, 'plan_dup',
                             'sub_migration_duplicate', 'created', 49.00, 18.00, 8.82,
                             57.82, 'INR', now(), now(), 'products')
                        """
                    ),
                    {"tenant": tenant_id, "owner": owner_id},
                )
        except IntegrityError:
            pass
        else:
            raise AssertionError("Duplicate products subscription was accepted")

        # Remove the second row so the legacy one-tenant downgrade is possible.
        conn.execute(
            text("DELETE FROM marketplace_listing_subscriptions WHERE id='migration-test-products'")
        )

    alembic("downgrade", "0035_seller_bank_office_profile")

    with engine.begin() as conn:
        assert scalar(
            conn,
            """
            SELECT count(*) FROM pg_constraint
            WHERE conrelid='marketplace_listing_subscriptions'::regclass
              AND conname='marketplace_listing_subscriptions_tenant_id_key'
            """,
        ) == 1
        assert scalar(
            conn,
            """
            SELECT count(*) FROM pg_indexes
            WHERE tablename='marketplace_listing_subscriptions'
              AND indexname='ix_marketplace_listing_subscriptions_tenant_id'
              AND indexdef ILIKE '%UNIQUE%'
            """,
        ) == 1
        row = conn.execute(
            text(
                """
                SELECT razorpay_subscription_id, status, annual_fee
                FROM marketplace_listing_subscriptions WHERE id=:id
                """
            ),
            {"id": subscription_id},
        ).mappings().one()
        assert row["razorpay_subscription_id"] == razorpay_id
        assert row["status"] == "created"
        assert row["annual_fee"] == 99

    alembic("upgrade", "head")
    print("PASS: 0036 PostgreSQL upgrade, data preservation, dual listing types, duplicate protection, downgrade, and re-upgrade")


if __name__ == "__main__":
    main()
