"""Async MongoDB client + indexes."""
import logging
from motor.motor_asyncio import AsyncIOMotorClient

from config import get_settings

logger = logging.getLogger(__name__)

_settings = get_settings()
client = AsyncIOMotorClient(_settings.mongo_url)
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
