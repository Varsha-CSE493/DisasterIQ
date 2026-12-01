"""Authentication, password hashing, JWT issuing/verification and RBAC."""

from __future__ import annotations

import hashlib
import hmac
import os
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Dict, Optional

import jwt

from app.core.config import settings

PBKDF2_ITERATIONS = 240_000
ALGORITHM = "HS256"


class Role(str, Enum):
    ADMIN = "administrator"
    ANALYST = "disaster_analyst"
    COORDINATOR = "response_coordinator"
    EVALUATOR = "read_only_evaluator"


ROLE_LABELS = {
    Role.ADMIN: "Administrator",
    Role.ANALYST: "Disaster Analyst",
    Role.COORDINATOR: "Response Coordinator",
    Role.EVALUATOR: "Read-only Evaluator",
}

# Capabilities are explicit, so routes never have to reason about role ordering.
PERMISSIONS = {
    Role.ADMIN: {
        "read",
        "ingest",
        "run_analysis",
        "review",
        "run_agents",
        "plan",
        "approve",
        "manage_users",
        "manage_settings",
    },
    Role.ANALYST: {"read", "ingest", "run_analysis", "review", "run_agents", "plan"},
    Role.COORDINATOR: {"read", "run_agents", "plan", "approve", "review"},
    Role.EVALUATOR: {"read"},
}


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations, salt_hex, digest_hex = encoded.split("$")
    except ValueError:
        return False
    if algorithm != "pbkdf2_sha256":
        return False
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode(), bytes.fromhex(salt_hex), int(iterations)
    )
    return hmac.compare_digest(digest.hex(), digest_hex)


def create_access_token(subject: str, role: str, name: str) -> tuple[str, datetime]:
    expires = datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_ttl_minutes)
    payload: Dict[str, Any] = {
        "sub": subject,
        "role": role,
        "name": name,
        "iat": int(datetime.now(timezone.utc).timestamp()),
        "exp": int(expires.timestamp()),
        "iss": "disasteriq",
    }
    return jwt.encode(payload, settings.secret_key, algorithm=ALGORITHM), expires


def decode_token(token: str) -> Optional[Dict[str, Any]]:
    try:
        return jwt.decode(
            token, settings.secret_key, algorithms=[ALGORITHM], issuer="disasteriq"
        )
    except jwt.PyJWTError:
        return None


def has_permission(role: str, permission: str) -> bool:
    try:
        parsed = Role(role)
    except ValueError:
        return False
    return permission in PERMISSIONS.get(parsed, set())
