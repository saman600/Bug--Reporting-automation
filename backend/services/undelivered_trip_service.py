"""UndeliveredTripService — thin client for the 'Undelivered Trip' internal API.

SOP-frozen contract:

    POST {UNDELIVERED_TRIP_API_URL}/V1/trip_undelivered
    Content-Type: application/json
    Authorization: Bearer <UNDELIVERED_TRIP_API_KEY>   (only when configured)

    Payload:
        {
            "tripId": "<cleanTripId>",    # commas already stripped by the resolver
            "reason": "Customer refused to accept"
        }

The reason string is fixed by SOP — it must NEVER be parameterised.

Same demo-mode / real-API split as UpdateTrackingService.
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from config import get_settings

logger = logging.getLogger(__name__)


SOP_UNDELIVERED_REASON = "Customer refused to accept"
UNDELIVERED_TRIP_PATH = "/V1/trip_undelivered"


class UndeliveredTripService:
    def __init__(self) -> None:
        s = get_settings()
        self.base_url = s.undelivered_trip_api_url.rstrip("/") if s.undelivered_trip_api_url else ""
        self.api_key = s.undelivered_trip_api_key
        self.is_configured = bool(self.base_url)

    @property
    def endpoint(self) -> str:
        return f"{self.base_url}{UNDELIVERED_TRIP_PATH}" if self.base_url else ""

    def build_payload(self, *, trip_id: str) -> dict[str, Any]:
        return {"tripId": trip_id, "reason": SOP_UNDELIVERED_REASON}

    async def mark_undelivered(self, *, trip_id: str) -> dict[str, Any]:
        payload = self.build_payload(trip_id=trip_id)

        if not self.is_configured:
            logger.info(f"[UNDELIVERED-TRIP][DEMO] payload={payload}")
            return {"ok": True, "payload": payload, "demo": True}

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        try:
            async with httpx.AsyncClient(timeout=20) as cli:
                resp = await cli.post(self.endpoint, headers=headers, json=payload)
                resp.raise_for_status()
                try:
                    return {"ok": True, "payload": payload, "response": resp.json()}
                except Exception:  # noqa: BLE001
                    return {"ok": True, "payload": payload, "response": {"text": resp.text}}
        except httpx.HTTPStatusError as e:
            logger.error(
                f"[UNDELIVERED-TRIP] HTTP {e.response.status_code}: {e.response.text[:300]}"
            )
            return {
                "ok": False,
                "payload": payload,
                "error": f"HTTP {e.response.status_code}: {e.response.text[:300]}",
            }
        except httpx.HTTPError as e:
            logger.error(f"[UNDELIVERED-TRIP] transport error: {e!r}")
            return {"ok": False, "payload": payload, "error": f"Transport error: {e}"}


undelivered_trip_service = UndeliveredTripService()
