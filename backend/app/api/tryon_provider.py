from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import allow_roles
from app.core.database import get_db
from app.models import User
from app.services.tryon_providers import get_provider_settings, save_active_provider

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
