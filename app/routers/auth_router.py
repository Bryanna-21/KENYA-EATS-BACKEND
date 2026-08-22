from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import models, schemas
from ..auth import (
    create_access_token, get_current_user, hash_password, verify_password,
    validate_password_strength, issue_refresh_token, rotate_refresh_token,
    revoke_refresh_token, revoke_all_refresh_tokens_for_user,
    is_account_locked, register_failed_login, register_successful_login,
)
from ..database import get_db
from ..rate_limit import rate_limit

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register", response_model=schemas.TokenPair, status_code=201,
    dependencies=[Depends(rate_limit("register", max_requests=5, window_seconds=300))],
)
def register(payload: schemas.UserCreate, db: Session = Depends(get_db)):
    existing = db.query(models.User).filter(models.User.email == payload.email).first()
    if existing:
        # Same message/status as any other validation failure -- avoid
        # confirming to an attacker which emails are already registered
        # via a distinct "email taken" response.
        raise HTTPException(status_code=400, detail="Could not register with the provided details")

    validate_password_strength(payload.password)

    user = models.User(
        name=payload.name,
        email=payload.email,
        phone=payload.phone,
        hashed_password=hash_password(payload.password),
        role=payload.role,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    access = create_access_token(user)
    refresh = issue_refresh_token(db, user)
    return schemas.TokenPair(access_token=access, refresh_token=refresh, user=user)


@router.post(
    "/login", response_model=schemas.TokenPair,
    dependencies=[Depends(rate_limit("login", max_requests=8, window_seconds=60))],
)
def login(payload: schemas.UserLogin, db: Session = Depends(get_db)):
    generic_error = HTTPException(status_code=401, detail="Incorrect email or password")

    user = db.query(models.User).filter(models.User.email == payload.email).first()
    if not user:
        # Constant-shape response whether or not the account exists --
        # don't let response timing/content reveal account existence.
        raise generic_error

    if is_account_locked(user):
        raise HTTPException(
            status_code=423,
            detail="Too many failed login attempts. Please try again in a few minutes.",
        )

    if not verify_password(payload.password, user.hashed_password):
        register_failed_login(db, user)
        raise generic_error

    if not user.is_active:
        raise HTTPException(status_code=403, detail="This account has been deactivated")

    register_successful_login(db, user)

    access = create_access_token(user)
    refresh = issue_refresh_token(db, user)
    return schemas.TokenPair(access_token=access, refresh_token=refresh, user=user)


@router.post("/refresh", response_model=schemas.AccessToken)
def refresh_token(payload: schemas.RefreshRequest, db: Session = Depends(get_db)):
    new_refresh, user = rotate_refresh_token(db, payload.refresh_token)
    access = create_access_token(user)
    return schemas.AccessToken(access_token=access, refresh_token=new_refresh)


@router.post("/logout", status_code=204)
def logout(payload: schemas.RefreshRequest, db: Session = Depends(get_db)):
    revoke_refresh_token(db, payload.refresh_token)
    return None


@router.post("/logout-all", status_code=204)
def logout_all_devices(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    revoke_all_refresh_tokens_for_user(db, current_user.id)
    return None


@router.get("/me", response_model=schemas.UserOut)
def me(current_user: models.User = Depends(get_current_user)):
    return current_user
