from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.security import decode_token
from app.models import User, Permission, RolePermission, UserPermission, UserBranchAccess
bearer = HTTPBearer(auto_error=False)
def current_user(creds: HTTPAuthorizationCredentials|None=Depends(bearer), db: Session=Depends(get_db)):
    if not creds: raise HTTPException(status_code=401, detail="Authentication required")
    try: payload=decode_token(creds.credentials)
    except Exception: raise HTTPException(status_code=401, detail="Invalid or expired access token")
    if payload.get("type") != "access": raise HTTPException(status_code=401, detail="Invalid token type")
    user=db.get(User,payload.get("sub"))
    if not user or not user.is_active: raise HTTPException(status_code=401, detail="Account is inactive")
    return user
def allow_roles(*roles):
    def guard(user: User=Depends(current_user)):
        if user.role.code not in roles: raise HTTPException(status_code=403, detail="Insufficient role permissions")
        return user
    return guard


def has_permission(db: Session, user: User, code: str) -> bool:
    if user.role.code == "super_admin":
        return True
    perm = db.scalar(select(Permission).where(Permission.code == code))
    if not perm:
        return False
    override = db.scalar(select(UserPermission).where(UserPermission.user_id == user.id, UserPermission.permission_id == perm.id))
    if override:
        return override.granted
    return bool(db.scalar(select(RolePermission).where(RolePermission.role_id == user.role_id, RolePermission.permission_id == perm.id)))

def require_permission(code: str):
    def guard(user: User = Depends(current_user), db: Session = Depends(get_db)):
        if not has_permission(db, user, code):
            raise HTTPException(status_code=403, detail=f"Missing permission: {code}")
        return user
    return guard

def allowed_branch_ids(db: Session, user: User) -> list[str] | None:
    if user.role.code in ("admin", "super_admin"):
        return None
    return list(db.scalars(select(UserBranchAccess.branch_id).where(UserBranchAccess.user_id == user.id)).all())

def optional_current_user(creds: HTTPAuthorizationCredentials|None=Depends(bearer), db: Session=Depends(get_db)):
    """Resolve a valid bearer token when present; allow anonymous public browsing."""
    if not creds:
        return None
    try:
        payload=decode_token(creds.credentials)
    except Exception:
        return None
    if payload.get("type") != "access":
        return None
    user=db.get(User,payload.get("sub"))
    return user if user and user.is_active else None
