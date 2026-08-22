import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from passlib.context import CryptContext
from sqlalchemy.orm import Session

from . import models
from .config import settings
from .database import get_db

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")

# --- Login abuse protection (account-level lockout, on top of the
#     IP-based rate limiter applied at the route level) ---
MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 15


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


def validate_password_strength(password: str) -> None:
    """Called at registration/password-change time. Kept simple and
    honest: length is the single strongest practical signal for
    user-chosen passwords; composition rules mostly just push users
    toward predictable substitutions ("Password1!") without adding
    real entropy, so we don't impose them."""
    if len(password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters long")
    common_passwords = {"password", "password123", "12345678", "qwertyui", "letmein1"}
    if password.lower() in common_passwords:
        raise HTTPException(status_code=400, detail="That password is too common — please choose another")


def is_account_locked(user: models.User) -> bool:
    return bool(user.locked_until and user.locked_until > datetime.utcnow())


def register_failed_login(db: Session, user: models.User) -> None:
    user.failed_login_count = (user.failed_login_count or 0) + 1
    if user.failed_login_count >= MAX_FAILED_LOGINS:
        user.locked_until = datetime.utcnow() + timedelta(minutes=LOCKOUT_MINUTES)
    db.commit()


def register_successful_login(db: Session, user: models.User) -> None:
    user.failed_login_count = 0
    user.locked_until = None
    db.commit()


# ---------------- Access tokens (short-lived JWT) ----------------

def create_access_token(user: models.User) -> str:
    now = datetime.utcnow()
    payload = {
        "sub": user.id,
        "role": user.role.value,
        "type": "access",
        "iss": settings.JWT_ISSUER,
        "aud": settings.JWT_AUDIENCE,
        "iat": now,
        "exp": now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def decode_token(token: str) -> dict:
    return jwt.decode(
        token,
        settings.JWT_SECRET,
        algorithms=[settings.JWT_ALGORITHM],
        audience=settings.JWT_AUDIENCE,
        issuer=settings.JWT_ISSUER,
    )


# ---------------- Refresh tokens (opaque, stored hashed, revocable) ----------------

def _hash_refresh_token(raw: str) -> str:
    # SHA-256 of a high-entropy random token is sufficient here (unlike
    # passwords, this isn't a low-entropy user-chosen secret that needs
    # slow hashing) -- and lets us look it up by exact match at login.
    return hashlib.sha256(raw.encode()).hexdigest()


def issue_refresh_token(db: Session, user: models.User) -> str:
    raw = secrets.token_urlsafe(48)
    record = models.RefreshToken(
        user_id=user.id,
        token_hash=_hash_refresh_token(raw),
        expires_at=datetime.utcnow() + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
    )
    db.add(record)
    db.commit()
    return raw


def rotate_refresh_token(db: Session, raw_token: str) -> tuple[str, models.User]:
    """Validates a refresh token, revokes it, and issues a new one
    (rotation). Raises HTTPException on any invalid/expired/reused
    token. Detects reuse of an already-rotated token as a likely theft
    signal and revokes the entire chain for that user."""
    token_hash = _hash_refresh_token(raw_token)
    record = db.query(models.RefreshToken).filter(models.RefreshToken.token_hash == token_hash).first()

    invalid = HTTPException(status_code=401, detail="Invalid or expired refresh token")
    if not record:
        raise invalid

    if record.revoked_at is not None:
        # This exact token was already used once before -- someone is
        # replaying an old refresh token. Treat as compromise: revoke
        # every refresh token this user currently has.
        db.query(models.RefreshToken).filter(
            models.RefreshToken.user_id == record.user_id,
            models.RefreshToken.revoked_at.is_(None),
        ).update({"revoked_at": datetime.utcnow()})
        db.commit()
        raise invalid

    if record.expires_at < datetime.utcnow():
        raise invalid

    user = db.query(models.User).filter(models.User.id == record.user_id).first()
    if not user or not user.is_active:
        raise invalid

    record.revoked_at = datetime.utcnow()
    new_raw = secrets.token_urlsafe(48)
    new_record = models.RefreshToken(
        user_id=user.id,
        token_hash=_hash_refresh_token(new_raw),
        expires_at=datetime.utcnow() + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
    )
    db.add(new_record)
    db.flush()
    record.replaced_by_id = new_record.id
    db.commit()
    return new_raw, user


def revoke_refresh_token(db: Session, raw_token: str) -> None:
    token_hash = _hash_refresh_token(raw_token)
    record = db.query(models.RefreshToken).filter(models.RefreshToken.token_hash == token_hash).first()
    if record and record.revoked_at is None:
        record.revoked_at = datetime.utcnow()
        db.commit()


def revoke_all_refresh_tokens_for_user(db: Session, user_id: str) -> None:
    """Call this on password change or admin-forced logout."""
    db.query(models.RefreshToken).filter(
        models.RefreshToken.user_id == user_id,
        models.RefreshToken.revoked_at.is_(None),
    ).update({"revoked_at": datetime.utcnow()})
    db.commit()


# ---------------- FastAPI dependencies ----------------

def get_current_user(
    token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)
) -> models.User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = decode_token(token)
        if payload.get("type") != "access":
            raise credentials_exception
        user_id: Optional[str] = payload.get("sub")
        if user_id is None:
            raise credentials_exception
    except JWTError:
        raise credentials_exception

    user = db.query(models.User).filter(models.User.id == user_id).first()
    if user is None or not user.is_active:
        raise credentials_exception
    return user


def require_role(*roles: models.UserRole):
    def checker(user: models.User = Depends(get_current_user)) -> models.User:
        if user.role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires one of roles: {[r.value for r in roles]}",
            )
        return user

    return checker
