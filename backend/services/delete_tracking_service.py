"""DeleteTrackingService - placeholder for the 'Remove duplicate Delivered tracking' API.

When real creds arrive, swap the TODO block with the actual HTTP call.
The interface here is what the resolver depends on — keep it stable.
"""
from __future__ import annotations

import logging
from typing import Any

from config import get_settings

logger = logging.getLogger(__name__)


class DeleteTrackingService:
    def __init__(self) -> None:
        s = get_settings()
        self.url = s.delete_tracking_api_url
        self.api_key = s.delete_tracking_api_key
        self.is_configured = bool(self.url)

    async def delete_duplicate_delivered(
        self, *, awb: str, user_id: int
    ) -> dict[str, Any]:
        """Remove duplicate Delivered tracking rows for the AWB."""
        if not self.is_configured:
            logger.info(f"[DELETE-TRACKING][DEMO] awb={awb} user_id={user_id}")
            return {
                "ok": True,
                "awb": awb,
                "user_id": user_id,
                "deleted_rows": 1,
                "demo": True,
            }

        # TODO(prod):
        # async with httpx.AsyncClient(timeout=20) as cli:
        #     resp = await cli.post(
        #         self.url,
        #         headers={"Authorization": f"Bearer {self.api_key}"},
        #         json={"awb": awb, "userId": user_id, "status": "Delivered"},
        #     )
        #     resp.raise_for_status()
        #     return resp.json()
        raise NotImplementedError("Real Delete-Tracking API not yet wired.")


delete_tracking_service = DeleteTrackingService()
