"""JWT admin authentication.

Single seeded admin user from ADMIN_EMAIL / ADMIN_PASSWORD.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from config import get_settings
from database import db
from models.admin_user import AdminUser

logger = logging.getLogger(__name__)
_bearer = HTTPBearer(auto_error=False)


# ---------------- password helpers ----------------
def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()


def verify_password(pw: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(pw.encode(), hashed.encode())
    except Exception:  # noqa: BLE001
        return False


# ---------------- token helpers ----------------
def create_access_token(*, sub: str, email: str) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": sub,
        "email": email,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=s.jwt_expiry_hours)).timestamp()),
    }
    return jwt.encode(payload, s.jwt_secret, algorithm=s.jwt_algorithm)


def decode_token(token: str) -> dict:
    s = get_settings()
    try:
        return jwt.decode(token, s.jwt_secret, algorithms=[s.jwt_algorithm])
    except jwt.PyJWTError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid token: {e}",
        )


# ---------------- seed ----------------
async def seed_admin_user() -> None:
    """Idempotently create the admin user from .env."""
    s = get_settings()
    if not s.admin_email or not s.admin_password:
        logger.warning("[AUTH] admin credentials not set in env — skipping seed")
        return
    existing = await db.admin_users.find_one({"email": s.admin_email})
    if existing:
        logger.info(f"[AUTH] admin already exists: {s.admin_email}")
        return
    user = AdminUser(email=s.admin_email, password_hash=hash_password(s.admin_password))
    await db.admin_users.insert_one(user.to_mongo())
    logger.info(f"[AUTH] seeded admin user: {s.admin_email}")


# ---------------- lookup ----------------
async def get_user_by_email(email: str) -> Optional[dict]:
    return await db.admin_users.find_one({"email": email}, {"_id": 0})


# ---------------- FastAPI dependency ----------------
async def require_admin(
    creds: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
) -> dict:
    if not creds or not creds.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing bearer token",
        )
    payload = decode_token(creds.credentials)
    email = payload.get("email")
    if not email:
        raise HTTPException(status_code=401, detail="Invalid token payload")
    user = await get_user_by_email(email)
    if not user:
        raise HTTPException(status_code=401, detail="User no longer exists")
    return {"id": user.get("id"), "email": user.get("email"), "name": user.get("name")}
