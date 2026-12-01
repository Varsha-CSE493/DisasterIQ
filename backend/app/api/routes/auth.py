"""Authentication endpoints."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, record_audit, require
from app.api.schemas import LoginRequest, LoginResponse, UserOut
from app.core.security import PERMISSIONS, ROLE_LABELS, Role, create_access_token, verify_password
from app.database.models import User
from app.database.session import get_db
from app.services.rate_limit import limiter

router = APIRouter(prefix="/auth", tags=["auth"])


def user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        name=user.name,
        role=user.role,
        organisation=user.organisation,
        role_label=ROLE_LABELS.get(Role(user.role), user.role),
    )


@router.post("/login", response_model=LoginResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    client = request.client.host if request.client else "unknown"
    if not limiter.allow(f"login:{client}", limit=12, window_s=60):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many sign-in attempts. Wait a minute.")

    user = db.scalar(select(User).where(User.email == payload.email.lower()))
    if not user or not verify_password(payload.password, user.password_hash):
        record_audit(db, None, "auth.login_failed", "user", payload.email, "Invalid credentials", request)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Email or password is incorrect.")
    if not user.active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This account has been deactivated.")

    token, expires = create_access_token(str(user.id), user.role, user.name)
    user.last_login_at = datetime.now(timezone.utc)
    db.commit()
    record_audit(db, user, "auth.login", "user", user.id, "Signed in", request)
    return LoginResponse(
        access_token=token,
        expires_at=expires.isoformat(),
        user=user_out(user),
        permissions=sorted(PERMISSIONS.get(Role(user.role), set())),
    )


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user_out(user)


@router.get("/users", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db), user: User = Depends(require("manage_users"))):
    return [user_out(u) for u in db.scalars(select(User).order_by(User.id)).all()]
