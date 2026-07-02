"""Async MongoDB client + indexes."""
# Layer 1: ensure OpenSSL's default verify paths point at certifi's bundle
# BEFORE motor/pymongo builds any SSL context. Idempotent — safe even if
# server.py already imported it.
import _ssl_bootstrap  # noqa: F401

import logging

import certifi
from motor.motor_asyncio import AsyncIOMotorClient

from config import get_settings

logger = logging.getLogger(__name__)

_settings = get_settings()


def _uses_tls(uri: str) -> bool:
    """PyMongo enables TLS automatically for `mongodb+srv://` URIs and when
    the URI carries `tls=true` / `ssl=true`. Passing `tlsCAFile` to a
    non-TLS server would break it (pymongo implicitly forces tls=True when
    any TLS kwarg is supplied), so we only inject the CA file when TLS is
    actually in play.
    """
    lo = (uri or "").lower()
    if lo.startswith("mongodb+srv://"):
        return True
    return "tls=true" in lo or "ssl=true" in lo


_kwargs: dict = {}
if _uses_tls(_settings.mongo_url):
    # Layer 2: pass tlsCAFile explicitly to pymongo. Works even if the
    # SSL_CERT_FILE env var is later unset. Full TLS verification stays
    # enforced — this only tells pymongo WHERE the CA anchors live.
    _kwargs["tlsCAFile"] = certifi.where()
    logger.info(f"[DB] TLS enabled — tlsCAFile={certifi.where()}")
else:
    logger.info("[DB] plain (non-TLS) MongoDB connection")

client = AsyncIOMotorClient(_settings.mongo_url, **_kwargs)
db = client[_settings.db_name]


async def init_indexes() -> None:
    """Create indexes for fast lookups (idempotent)."""
    try:
        await db.resolutions.create_index("awb")
        await db.resolutions.create_index("slack_thread_ts")
        await db.resolutions.create_index([("created_at", -1)])
        await db.slack_events.create_index("event_id", unique=True, sparse=True)
        await db.slack_events.create_index([("created_at", -1)])
        await db.admin_users.create_index("email", unique=True)
        logger.info("[DB] indexes ensured")
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[DB] index creation failed: {e}", exc_info=True)
