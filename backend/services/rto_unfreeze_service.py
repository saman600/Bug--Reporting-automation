"""RTOUnfreezeService — thin client for the RTO Unfreeze internal API.

Follows exactly the same architectural contract as `UpdateTrackingService` and
`DeleteTrackingService`:

    - Config comes from `.env` via `get_settings()`; nothing is hardcoded.
    - `is_configured` flips based on whether the URL is set — the admin
      System Status card uses this to display connected/demo state.
    - `build_payload(...)` returns the exact JSON that will be POSTed so the
      resolver can persist it on the Resolution document (audit trail) BEFORE
      the network call, mirroring the "Collect Reply" step in OFD.
    - `unfreeze(payload)` performs the POST. In demo mode (no URL configured)
      it logs the payload and returns a success stub — same behaviour every
      other outbound API in the codebase already has.

Contract (frozen — the resolver depends on it):

    {
        "awb":         str,
        "userId":      int,
        "tripId":      int,
        "paymentType": str,   # always "COD" when we call — PREPAID short-circuits earlier
        "requestTime": str,   # ISO8601 UTC
        "remark":      str,
    }
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

import httpx

from config import get_settings

logger = logging.getLogger(__name__)


class RTOUnfreezeService:
    def __init__(self) -> None:
        s = get_settings()
        self.url = s.rto_unfreeze_api_url
        self.api_key = s.rto_unfreeze_api_key
        self.is_configured = bool(self.url)

    # ------------------------------------------------------------------
    # Payload composition — kept separate so resolvers can persist the
    # exact JSON that will be POSTed (audit trail on the Resolution doc).
    # ------------------------------------------------------------------
    def build_payload(
        self,
        *,
        awb: str,
        user_id: int,
        trip_id: int,
        payment_type: str = "COD",
        remark: str = "",
    ) -> dict[str, Any]:
        return {
            "awb": awb,
            "userId": user_id,
            "tripId": trip_id,
            "paymentType": payment_type,
            "requestTime": datetime.now(timezone.utc).isoformat(),
            "remark": remark,
        }

    # ------------------------------------------------------------------
    # POST to the RTO Unfreeze endpoint.
    # ------------------------------------------------------------------
    async def unfreeze(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.is_configured:
            logger.info(f"[RTO-UNFREEZE][DEMO] payload={payload}")
            return {"ok": True, "payload": payload, "demo": True}

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        try:
            async with httpx.AsyncClient(timeout=20) as cli:
                resp = await cli.post(self.url, headers=headers, json=payload)
                resp.raise_for_status()
                try:
                    return {"ok": True, "response": resp.json()}
                except Exception:  # noqa: BLE001 — some APIs reply 200 with empty body
                    return {"ok": True, "response": {"text": resp.text}}
        except httpx.HTTPStatusError as e:
            logger.error(f"[RTO-UNFREEZE] HTTP {e.response.status_code}: {e.response.text[:300]}")
            return {
                "ok": False,
                "error": f"HTTP {e.response.status_code}: {e.response.text[:300]}",
            }
        except httpx.HTTPError as e:
            logger.error(f"[RTO-UNFREEZE] transport error: {e!r}")
            return {"ok": False, "error": f"Transport error: {e}"}


rto_unfreeze_service = RTOUnfreezeService()
