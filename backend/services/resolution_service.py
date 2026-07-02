"""Persists Resolution documents to MongoDB."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

from database import db
from models.resolution import Resolution

logger = logging.getLogger(__name__)


class ResolutionService:
    COLLECTION = "resolutions"

    async def create(self, resolution: Resolution) -> Resolution:
        doc = resolution.to_mongo()
        await db[self.COLLECTION].insert_one(doc)
        logger.info(f"[RESOLUTION] created id={resolution.id} awb={resolution.awb}")
        return resolution

    async def update(self, resolution_id: str, fields: dict[str, Any]) -> None:
        fields = {**fields, "updated_at": datetime.now(timezone.utc).isoformat()}
        await db[self.COLLECTION].update_one({"id": resolution_id}, {"$set": fields})

    async def save_full(self, resolution: Resolution) -> None:
        """Upsert the full resolution document (used after each step update)."""
        resolution.updated_at = datetime.now(timezone.utc)
        doc = resolution.to_mongo()
        await db[self.COLLECTION].update_one(
            {"id": resolution.id}, {"$set": doc}, upsert=True
        )

    async def get(self, resolution_id: str) -> Optional[dict]:
        return await db[self.COLLECTION].find_one({"id": resolution_id}, {"_id": 0})

    async def find_by_thread(self, thread_ts: str) -> Optional[dict]:
        return await db[self.COLLECTION].find_one(
            {"slack_thread_ts": thread_ts}, {"_id": 0}
        )

    async def list_recent(self, limit: int = 50) -> list[dict]:
        cursor = db[self.COLLECTION].find({}, {"_id": 0}).sort("created_at", -1).limit(limit)
        return await cursor.to_list(length=limit)

    async def stats(self) -> dict[str, Any]:
        coll = db[self.COLLECTION]
        total = await coll.count_documents({})
        success = await coll.count_documents({"status": "success"})
        failed = await coll.count_documents({"status": "failed"})
        running = await coll.count_documents({"status": "running"})

        # Today (UTC)
        today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        today = await coll.count_documents({"created_at": {"$regex": f"^{today_iso}"}})

        success_rate = round((success / total) * 100, 1) if total else 0.0
        return {
            "total": total,
            "success": success,
            "failed": failed,
            "running": running,
            "today": today,
            "success_rate": success_rate,
        }


resolution_service = ResolutionService()
