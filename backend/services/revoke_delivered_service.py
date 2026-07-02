"""RevokeDeliveredService — thin client for the 'Revoke Delivered' internal API.

Follows the exact contract laid out in the Delivered → Undelivered SOP:

    POST {REVOKE_DELIVERED_API_URL}
    Content-Type: application/json
    Authorization: Bearer <REVOKE_DELIVERED_API_KEY>   (only when configured)

    Payload:
        {
            "type": "RevokeDelivered",
            "awb":  "<AWB>"
        }

Business rule (frozen by SOP):
    If the response body contains the substring `Cash received for`, the
    caller MUST stop the workflow — the shipment cannot be marked
    Undelivered because cash has already been collected. This service
    detects that condition and surfaces it via `cash_received=True` on the
    returned dict so the resolver can short-circuit cleanly.

Design mirrors the existing `UpdateTrackingService` / `DeleteTrackingService`
architecture — env-driven URL + key, `is_configured` toggle used by the
admin System Status card, demo-mode stub when unconfigured.
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from config import get_settings

logger = logging.getLogger(__name__)


# SOP-frozen sentinel — case-insensitive substring match, per spec.
CASH_RECEIVED_SENTINEL = "cash received for"


class RevokeDeliveredService:
    def __init__(self) -> None:
        s = get_settings()
        self.url = s.revoke_delivered_api_url
        self.api_key = s.revoke_delivered_api_key
        self.is_configured = bool(self.url)

    def build_payload(self, *, awb: str) -> dict[str, Any]:
        return {"type": "RevokeDelivered", "awb": awb}

    @staticmethod
    def _extract_body_text(resp_json: Any, resp_text: str) -> str:
        """Concatenate all string fields of the response so we can grep for
        the SOP sentinel regardless of where it appears (message / detail /
        error / etc.)."""
        parts: list[str] = []
        if resp_text:
            parts.append(resp_text)
        stack: list[Any] = [resp_json]
        while stack:
            node = stack.pop()
            if isinstance(node, str):
                parts.append(node)
            elif isinstance(node, dict):
                stack.extend(node.values())
            elif isinstance(node, (list, tuple)):
                stack.extend(node)
        return "\n".join(parts)

    async def revoke(self, awb: str) -> dict[str, Any]:
        payload = self.build_payload(awb=awb)

        if not self.is_configured:
            logger.info(f"[REVOKE-DELIVERED][DEMO] payload={payload}")
            return {
                "ok": True,
                "payload": payload,
                "response": {"message": f"Revoke Delivered accepted for {awb}"},
                "cash_received": False,
                "demo": True,
            }

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        try:
            async with httpx.AsyncClient(timeout=20) as cli:
                resp = await cli.post(self.url, headers=headers, json=payload)
                try:
                    resp_json = resp.json()
                except Exception:  # noqa: BLE001
                    resp_json = None
                body_text = self._extract_body_text(resp_json, resp.text or "")
                cash_received = CASH_RECEIVED_SENTINEL in body_text.lower()

                if cash_received:
                    # SOP: this is NOT a network failure; the API responded,
                    # but business rules forbid continuing. Surface both
                    # facts so the resolver can decide.
                    logger.info(
                        f"[REVOKE-DELIVERED] cash_received hit for awb={awb}: "
                        f"{body_text[:200]!r}"
                    )
                    return {
                        "ok": False,
                        "payload": payload,
                        "response": resp_json if resp_json is not None else {"text": resp.text},
                        "cash_received": True,
                        "body_text": body_text,
                    }

                if resp.status_code >= 400:
                    return {
                        "ok": False,
                        "payload": payload,
                        "response": resp_json if resp_json is not None else {"text": resp.text},
                        "cash_received": False,
                        "error": f"HTTP {resp.status_code}: {(resp.text or '')[:300]}",
                    }
                return {
                    "ok": True,
                    "payload": payload,
                    "response": resp_json if resp_json is not None else {"text": resp.text},
                    "cash_received": False,
                }
        except httpx.HTTPError as e:
            logger.error(f"[REVOKE-DELIVERED] transport error: {e!r}")
            return {
                "ok": False,
                "payload": payload,
                "cash_received": False,
                "error": f"Transport error: {e}",
            }


revoke_delivered_service = RevokeDeliveredService()
