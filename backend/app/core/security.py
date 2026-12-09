from datetime import datetime, timedelta, timezone
from uuid import uuid4
from hashlib import sha256
import hmac
from jose import jwt
from passlib.context import CryptContext
from app.core.config import settings
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
ALGORITHM = "HS256"
def hash_password(password: str) -> str: return pwd_context.hash(password)
def verify_password(password: str, hashed: str) -> bool: return pwd_context.verify(password, hashed)
def create_access_token(user_id: str, role: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {"sub": user_id, "role": role, "type": "access", "iat": now, "exp": now + timedelta(minutes=settings.ACCESS_TOKEN_MINUTES), "jti": str(uuid4())}
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=ALGORITHM)
def decode_token(token: str): return jwt.decode(token, settings.SECRET_KEY, algorithms=[ALGORITHM])


def digest_value(value: str) -> str:
    return hmac.new(settings.SECRET_KEY.encode(), value.encode(), sha256).hexdigest()

def validate_password_strength(password: str) -> bool:
    """Existing password-reset/staff rule; preserve its 10-character minimum."""
    return (len(password) >= 10 and any(c.islower() for c in password) and
            any(c.isupper() for c in password) and any(c.isdigit() for c in password) and
            any(not c.isalnum() for c in password))


def validate_customer_password(password: str) -> bool:
    """Customer signup policy: 8–15 characters with all required character classes."""
    return (8 <= len(password) <= 15 and any(c.islower() for c in password) and
            any(c.isupper() for c in password) and any(c.isdigit() for c in password) and
            any(not c.isalnum() for c in password))
