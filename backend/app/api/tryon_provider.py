from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import allow_roles
from app.core.database import get_db
from app.models import User
from app.services.tryon_providers import (
    delete_provider_api_key,
    get_provider_settings,
    save_active_provider,
    save_provider_api_key,
)

router = APIRouter(prefix="/tryon/admin", tags=["virtual-try-on-admin"])


@router.get("/provider")
def read_provider_settings(
    user: User = Depends(allow_roles("super_admin")),
    db: Session = Depends(get_db),
):
    """Provider names and credential status are intentionally Super Admin-only."""
    return get_provider_settings(db)


@router.put("/provider")
def update_provider_settings(
    payload: dict,
    user: User = Depends(allow_roles("super_admin")),
    db: Session = Depends(get_db),
):
    try:
        return save_active_provider(db, payload.get("provider"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))



@router.put("/provider/credentials")
def update_provider_credential(
    payload: dict,
    user: User = Depends(allow_roles("super_admin")),
    db: Session = Depends(get_db),
):
    """Encrypt and save a provider API key; the submitted secret is never returned."""
    try:
        return save_provider_api_key(
            db,
            payload.get("provider"),
            payload.get("api_key"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/provider/credentials/{provider}")
def remove_provider_credential(
    provider: str,
    user: User = Depends(allow_roles("super_admin")),
    db: Session = Depends(get_db),
):
    """Remove a dashboard-managed key and fall back to the server environment key."""
    try:
        return delete_provider_api_key(db, provider)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
