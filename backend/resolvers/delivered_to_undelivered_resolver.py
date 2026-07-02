"""DeliveredToUndeliveredResolver — the 'Delivered → Undelivered' SOP.

Pipeline (all steps rendered in the same Slack thread using the shared
progress card + resolution-report blocks):

    1. Extract AWB
    2. Verify Shipment          → ShipmentService
    3. Fetch Trip Details       → MetabaseService (awb, trip_status, user_id, trip_id)
    4. Validate Trip Status     → must be COMPLETED
    5. Fetch User ID            → mirrors OFD's dedicated User-ID step
    6. Fetch Trip ID            → strip commas ('12,345' → '12345')
    7. Revoke Delivered API     → RevokeDeliveredService
       ⛔  If the response body contains `Cash received for` (case-insens.)
           STOP. DO NOT call Delete Tracking. DO NOT call Undelivered Trip.
           Resolution FAILED with SOP-frozen wording.
    8. Delete Tracking API      → DeleteTrackingService.delete_by_awb(...)
    9. Undelivered Trip API     → UndeliveredTripService (POST /V1/trip_undelivered)
    10. Generate Resolution Report

Architecture mirrors DeliveredButOFDResolver / RTOUnfreezeResolver exactly:
    - `_start_step` / `_finish_step` on the shared base class for the live
      Slack card.
    - Downstream steps are `skipped` — never phantom-✓ — whenever a
      required precondition fails.
    - Report Checks / Actions are provided by this class via
      `checks_performed` / `actions_performed`, keeping shared code free of
      SOP-specific wording (same generic-report pattern the other resolvers
      already use).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from models.resolution import Resolution
from services.delete_tracking_service import delete_tracking_service
from services.metabase_service import metabase_service
from services.revoke_delivered_service import revoke_delivered_service
from services.shipment_service import shipment_service
from services.undelivered_trip_service import undelivered_trip_service

from .base import IssueResolver, ProgressCb

logger = logging.getLogger(__name__)


class DeliveredToUndeliveredResolver(IssueResolver):
    issue_type = "delivered_to_undelivered"
    issue_label = "Delivered → Undelivered"

    STEP_NAMES = (
        "Extract AWB",
        "Verify Shipment",
        "Fetch Trip Details",
        "Validate Trip Status",
        "Fetch User ID",
        "Fetch Trip ID",
        "Revoke Delivered API",
        "Delete Tracking API",
        "Undelivered Trip API",
        "Generate Resolution Report",
    )

    # ------------------------------------------------------------------
    # Resolution Report vocabulary (SOP-frozen).
    # ------------------------------------------------------------------
    def checks_performed(self, resolution: Resolution) -> list[str]:
        out: list[str] = []
        if _ok(resolution, "Verify Shipment"):
            out.append("✓ Shipment Verified")
        if _ok(resolution, "Fetch Trip Details"):
            out.append("✓ Trip Details Retrieved")
        if _ok(resolution, "Validate Trip Status"):
            out.append("✓ Trip Completed")
        if _ok(resolution, "Fetch User ID"):
            out.append("✓ User ID Retrieved")
        if _ok(resolution, "Fetch Trip ID"):
            out.append("✓ Trip ID Retrieved")
        return out

    def actions_performed(self, resolution: Resolution) -> list[str]:
        out: list[str] = []
        if _ok(resolution, "Revoke Delivered API"):
            out.append("✓ Revoke Delivered API")
        if _ok(resolution, "Delete Tracking API"):
            out.append("✓ Delete Tracking API")
        if _ok(resolution, "Undelivered Trip API"):
            out.append("✓ Trip Marked Undelivered")
        return out

    # ------------------------------------------------------------------
    async def resolve(
        self,
        resolution: Resolution,
        on_progress: ProgressCb = None,
    ) -> Resolution:
        awb = resolution.awb
        logger.info(f"[D2U-RESOLVER] start awb={awb}")
        resolution.status = "running"
        await self._emit(on_progress, resolution)

        def _skip_remaining(from_index: int, reason: str) -> None:
            for name in self.STEP_NAMES[from_index:]:
                step = self._start_step(resolution, name)
                self._finish_step(step, status="skipped", detail=reason)

        async def _fail(reason: str) -> Resolution:
            resolution.status = "failed"
            resolution.completed_at = datetime.now(timezone.utc)
            logger.info(f"[D2U-RESOLVER] fail awb={awb} reason={reason!r}")
            await self._emit(on_progress, resolution)
            return resolution

        # -------------------- Step 1: Extract AWB --------------------
        s = self._start_step(resolution, "Extract AWB")
        await self._emit(on_progress, resolution)
        if not awb:
            self._finish_step(s, status="failed", detail="No AWB found in message")
            _skip_remaining(1, "no AWB")
            return await _fail("no AWB")
        self._finish_step(s, status="success", detail=f"AWB: {awb}", data={"awb": awb})
        await self._emit(on_progress, resolution)

        # -------------------- Step 2: Verify Shipment --------------------
        s = self._start_step(resolution, "Verify Shipment")
        await self._emit(on_progress, resolution)
        shipment = await shipment_service.verify(awb)
        if not shipment.get("found"):
            self._finish_step(s, status="failed", detail="Shipment not found")
            _skip_remaining(2, "shipment not found")
            return await _fail("shipment not found")
        self._finish_step(s, status="success", detail="Shipment Found", data=shipment)
        await self._emit(on_progress, resolution)

        # -------------------- Step 3: Fetch Trip Details --------------------
        s = self._start_step(resolution, "Fetch Trip Details")
        await self._emit(on_progress, resolution)
        trip = await metabase_service.get_trip_details(awb)
        resolution.trip_details = trip
        if trip.get("error"):
            self._finish_step(s, status="failed", detail=trip["error"], data=trip)
            _skip_remaining(3, "trip details unavailable")
            return await _fail("trip details unavailable")

        trip_status = trip.get("trip_status")
        user_id = trip.get("user_id")
        trip_id_raw = trip.get("trip_id")
        missing: list[str] = []
        if not trip_status:
            missing.append("trip_status")
        if user_id in (None, "", 0):
            missing.append("user_id")
        if trip_id_raw in (None, ""):
            missing.append("trip_id")
        if missing:
            self._finish_step(
                s, status="failed",
                detail=f"Missing field(s) from trip row: {', '.join(missing)}",
                data=trip,
            )
            _skip_remaining(3, f"missing {','.join(missing)}")
            return await _fail(f"missing {','.join(missing)}")
        self._finish_step(
            s, status="success",
            detail=(
                f"tripStatus={trip_status} • userId={user_id} • "
                f"tripId={trip_id_raw} • source=Metabase"
            ),
            data={
                "trip_status": trip_status,
                "user_id": user_id,
                "trip_id_raw": trip_id_raw,
                "raw": trip.get("raw"),
            },
        )
        await self._emit(on_progress, resolution)

        # -------------------- Step 4: Validate Trip Status --------------------
        s = self._start_step(resolution, "Validate Trip Status")
        await self._emit(on_progress, resolution)
        if str(trip_status).upper() != "COMPLETED":
            self._finish_step(
                s, status="failed",
                detail=(
                    f"Trip status is {trip_status!r} — SOP requires COMPLETED."
                ),
                data={"trip_status": trip_status},
            )
            _skip_remaining(4, f"trip_status={trip_status}")
            return await _fail(f"trip_status={trip_status}")
        self._finish_step(
            s, status="success",
            detail="Trip status == COMPLETED",
            data={"trip_status": trip_status},
        )
        await self._emit(on_progress, resolution)

        # -------------------- Step 5: Fetch User ID --------------------
        s = self._start_step(resolution, "Fetch User ID")
        await self._emit(on_progress, resolution)
        try:
            user_id_int = int(user_id)
        except (TypeError, ValueError):
            self._finish_step(
                s, status="failed",
                detail=f"user_id not numeric: {user_id!r}",
                data={"user_id": user_id},
            )
            _skip_remaining(5, "invalid user_id")
            return await _fail("invalid user_id")
        self._finish_step(
            s, status="success",
            detail=f"userId={user_id_int}",
            data={"user_id": user_id_int},
        )
        await self._emit(on_progress, resolution)

        # -------------------- Step 6: Fetch Trip ID --------------------
        s = self._start_step(resolution, "Fetch Trip ID")
        await self._emit(on_progress, resolution)
        clean_trip_id = str(trip_id_raw).replace(",", "").strip()
        if not clean_trip_id:
            self._finish_step(
                s, status="failed",
                detail=f"Trip ID empty after cleaning: raw={trip_id_raw!r}",
                data={"trip_id_raw": trip_id_raw},
            )
            _skip_remaining(6, "invalid trip_id")
            return await _fail("invalid trip_id")
        self._finish_step(
            s, status="success",
            detail=f"tripId (raw={trip_id_raw!r}) → cleaned={clean_trip_id!r}",
            data={"trip_id_raw": trip_id_raw, "trip_id": clean_trip_id},
        )
        await self._emit(on_progress, resolution)

        # -------------------- Step 7: Revoke Delivered API --------------------
        s = self._start_step(resolution, "Revoke Delivered API")
        await self._emit(on_progress, resolution)
        revoke_result = await revoke_delivered_service.revoke(awb)
        resolution.revoke_delivered_payload = revoke_result.get("payload")

        if revoke_result.get("cash_received"):
            # SOP short-circuit: cash already collected — STOP here.
            self._finish_step(
                s, status="failed",
                detail=(
                    "Cash has already been received. Shipment cannot be "
                    "marked Undelivered according to SOP."
                ),
                data={
                    "request": revoke_result.get("payload"),
                    "response": revoke_result.get("response"),
                    "body_text": revoke_result.get("body_text"),
                    "cash_received": True,
                },
            )
            _skip_remaining(7, "cash already received")
            return await _fail("cash already received")

        if not revoke_result.get("ok"):
            self._finish_step(
                s, status="failed",
                detail=f"Revoke Delivered API failed: {revoke_result.get('error', 'unknown')}",
                data=revoke_result,
            )
            _skip_remaining(7, "revoke delivered api failed")
            return await _fail("revoke delivered api failed")

        self._finish_step(
            s, status="success",
            detail=(
                "Revoke Delivered API executed"
                + (" — DEMO" if revoke_result.get("demo") else "")
            ),
            data={
                "request": revoke_result.get("payload"),
                "response": revoke_result.get("response"),
            },
        )
        await self._emit(on_progress, resolution)

        # -------------------- Step 8: Delete Tracking API --------------------
        s = self._start_step(resolution, "Delete Tracking API")
        await self._emit(on_progress, resolution)
        delete_result = await delete_tracking_service.delete_by_awb(
            awb=awb, shipment_status="Delivered"
        )
        resolution.delete_tracking_payload = delete_result.get("payload") or {
            "awb": awb, "shipmentStatus": "Delivered",
        }
        if not delete_result.get("ok", True) or "error" in delete_result:
            self._finish_step(
                s, status="failed",
                detail=f"Delete Tracking API failed: {delete_result.get('error', 'unknown')}",
                data=delete_result,
            )
            _skip_remaining(8, "delete tracking api failed")
            return await _fail("delete tracking api failed")
        self._finish_step(
            s, status="success",
            detail=(
                "Delete Tracking API executed"
                + (" — DEMO" if delete_result.get("demo") else "")
            ),
            data=delete_result,
        )
        await self._emit(on_progress, resolution)

        # -------------------- Step 9: Undelivered Trip API --------------------
        s = self._start_step(resolution, "Undelivered Trip API")
        await self._emit(on_progress, resolution)
        undel_result = await undelivered_trip_service.mark_undelivered(trip_id=clean_trip_id)
        resolution.undelivered_trip_payload = undel_result.get("payload")
        if not undel_result.get("ok", True) or "error" in undel_result:
            self._finish_step(
                s, status="failed",
                detail=f"Undelivered Trip API failed: {undel_result.get('error', 'unknown')}",
                data=undel_result,
            )
            _skip_remaining(9, "undelivered trip api failed")
            return await _fail("undelivered trip api failed")
        self._finish_step(
            s, status="success",
            detail=(
                "Undelivered Trip API executed"
                + (" — DEMO" if undel_result.get("demo") else "")
            ),
            data=undel_result,
        )
        await self._emit(on_progress, resolution)

        # -------------------- Step 10: Generate Resolution Report --------------------
        s = self._start_step(resolution, "Generate Resolution Report")
        await self._emit(on_progress, resolution)
        self._finish_step(s, status="success", detail="All steps passed — report generated.")

        resolution.status = "success"
        resolution.completed_at = datetime.now(timezone.utc)
        await self._emit(on_progress, resolution)
        logger.info(
            f"[D2U-RESOLVER] success awb={awb} user_id={user_id_int} "
            f"trip_id={clean_trip_id}"
        )
        return resolution


def _ok(resolution: Resolution, step_name: str) -> bool:
    return any(s.name == step_name and s.status == "success" for s in resolution.steps)
