from datetime import datetime, timedelta, timezone
from typing import Optional
from jose import JWTError, jwt
from passlib.context import CryptContext

from app.core.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)


MIN_PASSWORD_LENGTH = 8


def check_password_length(password: str) -> None:
    """Raise 400 if a new password is too short."""
    from fastapi import HTTPException, status

    if len(password) < MIN_PASSWORD_LENGTH:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Password must be at least {MIN_PASSWORD_LENGTH} characters",
        )


# Token types ("typ" claim). Only "access" tokens can call the API; the other two are short-lived
# tokens for the second sign-in step (enter a 2FA code) or for setting up 2FA during sign-in.
TOKEN_ACCESS = "access"
TOKEN_MFA = "mfa"
TOKEN_MFA_SETUP = "mfa_setup"
MFA_TOKEN_MINUTES = 5

# Hash checked when the email is unknown, so a wrong email takes as long as a wrong password.
_DUMMY_HASH = pwd_context.hash("not-a-real-password")


def verify_password_or_dummy(plain_password: str, hashed_password: Optional[str]) -> bool:
    if hashed_password is None:
        pwd_context.verify(plain_password, _DUMMY_HASH)
        return False
    return verify_password(plain_password, hashed_password)


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    """Sign a token. `data` should carry sub and tv (the employee's token_version); typ defaults to access."""
    to_encode = data.copy()
    to_encode.setdefault("typ", TOKEN_ACCESS)
    to_encode.setdefault("tv", 0)
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(
            minutes=settings.access_token_expire_minutes
        )
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, settings.secret_key, algorithm=settings.algorithm)
    return encoded_jwt


def decode_access_token(token: str) -> Optional[dict]:
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
        return payload
    except JWTError:
        return None
