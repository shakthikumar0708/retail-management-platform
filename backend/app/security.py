from datetime import datetime, timedelta, timezone
import uuid

import jwt
from pwdlib import PasswordHash

from .settings import settings

password_hasher = PasswordHash.recommended()
DUMMY_PASSWORD_HASH = password_hasher.hash("non-user-login-timing-protection-only")

def hash_password(password: str) -> str:
    return password_hasher.hash(password)

def verify_password(password: str, password_hash: str) -> bool:
    try:
        return password_hasher.verify(password, password_hash)
    except (ValueError, TypeError):
        return False

def create_access_token(user_id: uuid.UUID, token_version: int, *, business_id: uuid.UUID | None = None, branch_id: uuid.UUID | None = None, owner_access: bool = False) -> tuple[str, int]:
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=settings.access_token_ttl_minutes)
    payload = {
        "sub": str(user_id), "ver": token_version, "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience, "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()), "exp": int(expires_at.timestamp()), "jti": str(uuid.uuid4()),
        "owner_access": owner_access,
        "business_id": str(business_id) if business_id else None,
        "branch_id": str(branch_id) if branch_id else None,
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm="HS256"), int(expires_at.timestamp())

def decode_access_token(token: str) -> dict:
    return jwt.decode(
        token, settings.jwt_secret_key, algorithms=["HS256"],
        issuer=settings.jwt_issuer, audience=settings.jwt_audience,
        options={"require": ["exp", "iat", "nbf", "sub", "ver", "jti", "owner_access", "business_id", "branch_id"]},
    )
