"""UpdateTrackingService - placeholder for the 'Update Tracking' API.

Production payload contract (frozen, used by the resolver):
    {
        "awb": str,
        "location": str,
        "userId": int,
        "shipperId": int,
        "updateTime": str (ISO8601, UTC),
        "remark": str,
        "shipmentStatus": str,   # 'Delivered'
    }
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from config import get_settings

logger = logging.getLogger(__name__)


class UpdateTrackingService:
    def __init__(self) -> None:
        s = get_settings()
        self.url = s.tracking_update_api_url
        self.api_key = s.tracking_update_api_key
        self.default_shipper_id = int(s.default_shipper_id)
        self.default_location = s.default_location
        self.is_configured = bool(self.url)

    def build_payload(
        self,
        *,
        awb: str,
        user_id: int,
        shipper_id: int | None = None,
        location: str | None = None,
        remark: str = "",
        shipment_status: str = "Delivered",
    ) -> dict[str, Any]:
        return {
            "awb": awb,
            "location": location or self.default_location,
            "userId": user_id,
            "shipperId": shipper_id or self.default_shipper_id,
            "updateTime": datetime.now(timezone.utc).isoformat(),
            "remark": remark,
            "shipmentStatus": shipment_status,
        }

    async def update(self, payload: dict[str, Any]) -> dict[str, Any]:
        """POST the tracking update."""
        if not self.is_configured:
            logger.info(f"[UPDATE-TRACKING][DEMO] payload={payload}")
            return {"ok": True, "payload": payload, "demo": True}

        # TODO(prod):
        # async with httpx.AsyncClient(timeout=20) as cli:
        #     resp = await cli.post(
        #         self.url,
        #         headers={"Authorization": f"Bearer {self.api_key}"},
        #         json=payload,
        #     )
        #     resp.raise_for_status()
        #     return resp.json()
        raise NotImplementedError("Real Update-Tracking API not yet wired.")


update_tracking_service = UpdateTrackingService()
