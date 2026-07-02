"""Admin dashboard + auth routes."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr

from auth import (
    create_access_token,
    get_user_by_email,
    require_admin,
    verify_password,
)
from config import get_settings
from resolvers.engine import resolver_engine
from services.metabase_service import metabase_service
from services.delete_tracking_service import delete_tracking_service
from services.revoke_delivered_service import revoke_delivered_service
from services.rto_unfreeze_service import rto_unfreeze_service
from services.undelivered_trip_service import undelivered_trip_service
from services.update_tracking_service import update_tracking_service
from services.resolution_service import resolution_service
from services.slack_service import slack_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/admin", tags=["admin"])


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict


@router.post("/login", response_model=LoginResponse)
async def login(req: LoginRequest):
    user = await get_user_by_email(req.email)
    if not user or not verify_password(req.password, user.get("password_hash", "")):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    token = create_access_token(sub=user["id"], email=user["email"])
    return LoginResponse(
        access_token=token,
        user={"id": user["id"], "email": user["email"], "name": user.get("name")},
    )


@router.get("/me")
async def me(user: dict = Depends(require_admin)):
    return user


@router.get("/system-status")
async def system_status(user: dict = Depends(require_admin)):
    """Connection health for every integration."""
    s = get_settings()
    return {
        "demo_mode": s.demo_mode,
        "services": [
            {
                "key": "slack",
                "label": "Slack",
                "status": "connected" if slack_service.is_configured else "demo",
                "detail": (
                    "Bot token configured"
                    if slack_service.is_configured
                    else "Live integration pending credentials"
                ),
            },
            {
                "key": "metabase",
                "label": "Metabase",
                "status": "connected" if metabase_service.is_configured else "demo",
                "detail": (
                    "API credentials configured"
                    if metabase_service.is_configured
                    else "Returning mocked trip data"
                ),
            },
            {
                "key": "delete_tracking",
                "label": "Delete Tracking API",
                "status": "connected" if delete_tracking_service.is_configured else "demo",
                "detail": (
                    "API endpoint configured"
                    if delete_tracking_service.is_configured
                    else "Returning mocked success"
                ),
            },
            {
                "key": "update_tracking",
                "label": "Update Tracking API",
                "status": "connected" if update_tracking_service.is_configured else "demo",
                "detail": (
                    "API endpoint configured"
                    if update_tracking_service.is_configured
                    else "Returning mocked success"
                ),
            },
            {
                "key": "rto_unfreeze",
                "label": "RTO Unfreeze API",
                "status": "connected" if rto_unfreeze_service.is_configured else "demo",
                "detail": (
                    "API endpoint configured"
                    if rto_unfreeze_service.is_configured
                    else "Returning mocked success"
                ),
            },
            {
                "key": "revoke_delivered",
                "label": "Revoke Delivered API",
                "status": "connected" if revoke_delivered_service.is_configured else "demo",
                "detail": (
                    "API endpoint configured"
                    if revoke_delivered_service.is_configured
                    else "Returning mocked success"
                ),
            },
            {
                "key": "undelivered_trip",
                "label": "Undelivered Trip API",
                "status": "connected" if undelivered_trip_service.is_configured else "demo",
                "detail": (
                    "API endpoint configured"
                    if undelivered_trip_service.is_configured
                    else "Returning mocked success"
                ),
            },
        ],
    }


@router.get("/stats")
async def stats(user: dict = Depends(require_admin)):
    return await resolution_service.stats()


@router.get("/resolutions")
async def list_resolutions(limit: int = 50, user: dict = Depends(require_admin)):
    return await resolution_service.list_recent(limit=limit)


@router.get("/resolutions/{resolution_id}")
async def get_resolution(resolution_id: str, user: dict = Depends(require_admin)):
    res = await resolution_service.get(resolution_id)
    if not res:
        raise HTTPException(status_code=404, detail="Resolution not found")
    return res


@router.get("/sops")
async def list_sops(user: dict = Depends(require_admin)):
    """Supported + roadmap SOPs."""
    supported = resolver_engine.list_supported()
    roadmap = [
        {"key": "cod", "label": "COD", "status": "planned"},
        {"key": "inventory", "label": "Inventory", "status": "planned"},
        {"key": "payments", "label": "Payments", "status": "planned"},
        {"key": "rider_issues", "label": "Rider Issues", "status": "planned"},
    ]
    return {"supported": supported, "future": roadmap}
