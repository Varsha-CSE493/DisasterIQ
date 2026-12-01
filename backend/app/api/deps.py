"""FastAPI dependencies: auth, RBAC, audit trail."""

from __future__ import annotations

from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import decode_token, has_permission
from app.database.models import AuditEvent, Scenario, User
from app.database.session import get_db

bearer = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Authentication required.")
    payload = decode_token(credentials.credentials)
    if not payload:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired or invalid. Sign in again.")
    user = db.get(User, int(payload.get("sub", 0)))
    if not user or not user.active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Account is not active.")
    return user


def require(permission: str):
    def dependency(user: User = Depends(get_current_user)) -> User:
        if not has_permission(user.role, permission):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                f"Your role ({user.role.replace('_', ' ')}) cannot perform this action.",
            )
        return user

    return dependency


def get_scenario(scenario_id: int, db: Session = Depends(get_db)) -> Scenario:
    scenario = db.get(Scenario, scenario_id)
    if not scenario:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Scenario not found.")
    return scenario


def record_audit(
    db: Session,
    user: Optional[User],
    action: str,
    entity_type: str = "",
    entity_id: Optional[str] = None,
    detail: str = "",
    request: Optional[Request] = None,
) -> None:
    db.add(
        AuditEvent(
            actor_id=user.id if user else None,
            actor_email=user.email if user else "system",
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id is not None else None,
            detail=detail[:2000],
            ip_address=(request.client.host if request and request.client else ""),
        )
    )
    db.commit()
