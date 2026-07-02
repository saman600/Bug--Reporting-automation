"""OpsFlow Assistant — FastAPI entrypoint.

Slack-first operations automation platform.

Layers:
    routes/         — HTTP edge (Slack events, interactivity, admin, demo)
    resolvers/      — ResolverEngine + SOP implementations
    services/       — SlackService, MetabaseService, ShipmentService,
                      DeleteTrackingService, UpdateTrackingService
    detectors/      — Issue + AWB pattern matching
    models/         — Pydantic + Mongo-safe documents
"""
from __future__ import annotations

# MUST be first — points OpenSSL at certifi's bundle so pymongo/slack_sdk
# and every other stdlib-SSL consumer get a valid trust store on macOS.
import _ssl_bootstrap  # noqa: F401

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from auth import seed_admin_user
from config import get_settings
from database import init_indexes
from routes.admin_routes import router as admin_router
from routes.demo_routes import router as demo_router
from routes.slack_routes import router as slack_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
)
logger = logging.getLogger("opsflow")
logger.info(f"[SSL] trust bundle = {_ssl_bootstrap.CA_BUNDLE_PATH}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("[BOOT] OpsFlow Assistant starting…")
    await init_indexes()
    await seed_admin_user()
    yield
    logger.info("[SHUTDOWN] OpsFlow Assistant stopping…")


app = FastAPI(
    title="OpsFlow Assistant",
    version="1.0.0",
    description="Slack-first ops automation platform (admin dashboard + Slack bot).",
    lifespan=lifespan,
)

settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins.split(",") if settings.cors_origins != "*" else ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/")
async def root():
    return {
        "service": "OpsFlow Assistant",
        "status": "ok",
        "demo_mode": settings.demo_mode,
    }


@app.get("/api/health")
async def health():
    return {"status": "healthy"}


# Mount routers
app.include_router(admin_router)
app.include_router(slack_router)
app.include_router(demo_router)
