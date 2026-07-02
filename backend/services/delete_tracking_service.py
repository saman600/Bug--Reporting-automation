"""DeleteTrackingService - placeholder for the 'Remove duplicate Delivered tracking' API.

When real creds arrive, swap the TODO block with the actual HTTP call.
The interface here is what the resolver depends on — keep it stable.
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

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

    # ------------------------------------------------------------------
    # SOP-frozen variant used by the Delivered → Undelivered resolver.
    # Payload shape per that SOP:
    #     { "awb": "<AWB>", "shipmentStatus": "Delivered" }
    # Kept as an ADDITIVE method so the existing OFD contract above is
    # untouched.
    # ------------------------------------------------------------------
    async def delete_by_awb(
        self, *, awb: str, shipment_status: str = "Delivered"
    ) -> dict[str, Any]:
        payload = {"awb": awb, "shipmentStatus": shipment_status}

        if not self.is_configured:
            logger.info(f"[DELETE-TRACKING][DEMO] payload={payload}")
            return {"ok": True, "payload": payload, "demo": True}

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        try:
            async with httpx.AsyncClient(timeout=20) as cli:
                resp = await cli.post(self.url, headers=headers, json=payload)
                resp.raise_for_status()
                try:
                    return {"ok": True, "payload": payload, "response": resp.json()}
                except Exception:  # noqa: BLE001
                    return {"ok": True, "payload": payload, "response": {"text": resp.text}}
        except httpx.HTTPStatusError as e:
            logger.error(
                f"[DELETE-TRACKING] HTTP {e.response.status_code}: {e.response.text[:300]}"
            )
            return {
                "ok": False, "payload": payload,
                "error": f"HTTP {e.response.status_code}: {e.response.text[:300]}",
            }
        except httpx.HTTPError as e:
            logger.error(f"[DELETE-TRACKING] transport error: {e!r}")
            return {"ok": False, "payload": payload, "error": f"Transport error: {e}"}


delete_tracking_service = DeleteTrackingService()
