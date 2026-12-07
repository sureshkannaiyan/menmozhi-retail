import hashlib
import secrets


def new_guest_token() -> str:
    return secrets.token_urlsafe(48)


def guest_token_digest(raw_token: str) -> str:
    if not raw_token or len(raw_token) < 32:
        raise ValueError("Guest session token is invalid")
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
