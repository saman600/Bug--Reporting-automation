"""ShipmentService - confirms an AWB exists / is shipped.

Currently mocked. Production should call the internal shipment DB / API.
"""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


class ShipmentService:
    """Verify shipment existence for a given AWB."""

    async def verify(self, awb: str) -> dict[str, Any]:
        """Return a shipment record. In demo mode, always returns 'found'."""
        # TODO(prod): Replace with real Shipment DB / Service call.
        logger.info(f"[SHIPMENT] verify awb={awb} (mock)")
        return {
            "awb": awb,
            "found": True,
            "status": "Delivered",
            "source": "ShipmentService",
            "demo": True,
        }


shipment_service = ShipmentService()
