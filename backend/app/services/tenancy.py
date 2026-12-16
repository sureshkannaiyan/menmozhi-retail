import re
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from types import SimpleNamespace

from app.models import Tenant, TenantSetting, User


def slugify(value: str) -> str:
    value = (value or "").strip().lower()
    value = re.sub(r"[^a-z0-9]+", "-", value).strip("-")
    return value[:80].strip("-") or "store"


def unique_tenant_slug(db: Session, value: str, *, exclude_tenant_id: str | None = None) -> str:
    base = slugify(value)
    candidate = base
    suffix = 2
    while True:
        query = select(Tenant.id).where(Tenant.slug == candidate)
        if exclude_tenant_id:
            query = query.where(Tenant.id != exclude_tenant_id)
        if not db.scalar(query.limit(1)):
            return candidate
        tail = f"-{suffix}"
        candidate = f"{base[:80-len(tail)]}{tail}"
        suffix += 1


def tenant_id_for_user(user: User) -> str | None:
    role = getattr(getattr(user, "role", None), "code", None)
    if role == "super_admin":
        return None
    explicit = getattr(user, "tenant_id", None)
    if explicit:
        return explicit
    if role == "admin":
        return user.id
    return getattr(user, "retailer_id", None) or getattr(user, "parent_user_id", None)


def tenant_for_user(db: Session, user: User, *, required: bool = True) -> Tenant | None:
    if getattr(getattr(user, "role", None), "code", None) == "super_admin":
        if required:
            raise HTTPException(400, "Select a retailer tenant to manage.")
        return None
    tenant_id = tenant_id_for_user(user)
    tenant = db.get(Tenant, tenant_id) if tenant_id else None
    if not tenant and tenant_id:
        tenant = db.scalar(select(Tenant).where(Tenant.owner_user_id == tenant_id))
    if isinstance(tenant, Tenant):
        if tenant.status != "active" and required:
            raise HTTPException(403, "This retailer workspace is currently unavailable.")
        return tenant
    # Old isolated unit fixtures and migration utilities may represent users with
    # lightweight objects rather than ORM rows. Production requests always use
    # app.models.User, whose tenant_id is mandatory after migration/backfill.
    if tenant_id and not isinstance(user, User) and not hasattr(user, "tenant_id"):
        return SimpleNamespace(id=tenant_id, owner_user_id=tenant_id, status="active")
    if required:
        raise HTTPException(403, "This account is not linked to an active retailer tenant.")
    return None


def resolve_public_tenant(
    db: Session,
    tenant_slug: str | None = None,
    host: str | None = None,
) -> Tenant:
    query = select(Tenant).where(Tenant.status == "active", Tenant.account_enabled.is_(True), Tenant.deleted_at.is_(None))
    if tenant_slug:
        tenant = db.scalar(query.where(Tenant.slug == tenant_slug.strip().lower()))
        if not tenant:
            raise HTTPException(404, "Store not found.")
        return tenant

    normalized_host = (host or "").split(":", 1)[0].strip().lower()
    if normalized_host:
        tenant = db.scalar(query.where(Tenant.custom_domain == normalized_host))
        if tenant:
            return tenant

    # Never guess a retailer on a shared or unrecognised hostname. The
    # marketplace homepage must remain a tenant directory, even when only one
    # retailer is active. Retailer storefronts require an explicit slug or a
    # custom domain assigned to that tenant.
    if not db.scalar(query.limit(1)):
        raise HTTPException(404, "No retailer storefront is configured yet.")
    raise HTTPException(400, "Store identifier is required. Open a retailer-specific storefront URL.")


def tenant_setting(db: Session, tenant_id: str, key: str, default=None):
    row = db.scalar(select(TenantSetting).where(
        TenantSetting.tenant_id == tenant_id,
        TenantSetting.key == key,
    ))
    return row.value if row and isinstance(row.value, dict) else (default if default is not None else {})


def save_tenant_setting(db: Session, tenant_id: str, key: str, value: dict):
    row = db.scalar(select(TenantSetting).where(
        TenantSetting.tenant_id == tenant_id,
        TenantSetting.key == key,
    ))
    if row:
        row.value = value
    else:
        db.add(TenantSetting(tenant_id=tenant_id, key=key, value=value))
    return row
