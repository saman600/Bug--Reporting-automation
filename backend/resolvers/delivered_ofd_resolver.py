"""DeliveredButOFDResolver — Version 1 SOP.

Exact pipeline per problem statement:
    1. Extract AWB                (already done by detector)
    2. Verify Shipment            → ShipmentService
    3. Fetch Trip Details         → MetabaseService (mocked in v1)
    4. Check trip_status == COMPLETED, get user_id
    5. Delete duplicate Delivered tracking → DeleteTrackingService (mocked)
    6. Update Tracking             → UpdateTrackingService (mocked)
    7. Build resolution report
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from models.resolution import Resolution
from services.delete_tracking_service import delete_tracking_service
from services.metabase_service import metabase_service
from services.shipment_service import shipment_service
from services.update_tracking_service import update_tracking_service

from .base import IssueResolver, ProgressCb

logger = logging.getLogger(__name__)


class DeliveredButOFDResolver(IssueResolver):
    issue_type = "delivered_but_stuck_in_ofd"
    issue_label = "Delivered but Stuck in OFD"

    async def resolve(
        self,
        resolution: Resolution,
        on_progress: ProgressCb = None,
    ) -> Resolution:
        awb = resolution.awb
        logger.info(f"[RESOLVER] start awb={awb}")
        resolution.status = "running"
        await self._emit(on_progress, resolution)

        # ---- Step 1: Extract AWB ----
        s = self._start_step(resolution, "Extract AWB")
        await self._emit(on_progress, resolution)
        self._finish_step(s, status="success", detail=f"AWB: {awb}", data={"awb": awb})
        await self._emit(on_progress, resolution)

        # ---- Step 2: Verify Shipment ----
        s = self._start_step(resolution, "Verify Shipment")
        await self._emit(on_progress, resolution)
        shipment = await shipment_service.verify(awb)
        if not shipment.get("found"):
            self._finish_step(s, status="failed", detail="Shipment not found")
            resolution.status = "failed"
            resolution.completed_at = datetime.now(timezone.utc)
            await self._emit(on_progress, resolution)
            return resolution
        self._finish_step(
            s,
            status="success",
            detail="Shipment Found",
            data=shipment,
        )
        await self._emit(on_progress, resolution)

        # ---- Step 3: Fetch Trip Details ----
        s = self._start_step(resolution, "Fetch Trip Details")
        await self._emit(on_progress, resolution)
        trip = await metabase_service.get_trip_details(awb)
        resolution.trip_details = trip
        self._finish_step(
            s,
            status="success",
            detail=(
                f"Trip Status: {trip.get('trip_status')}  •  "
                f"User ID: {trip.get('user_id')}  •  "
                f"Source: Metabase{' (Demo Mode)' if trip.get('demo') else ''}"
            ),
            data=trip,
        )
        await self._emit(on_progress, resolution)

        # ---- Step 4: Check Trip Status / get userId ----
        s = self._start_step(resolution, "Validate Trip Status")
        await self._emit(on_progress, resolution)
        trip_status = (trip.get("trip_status") or "").upper()
        if trip_status != "COMPLETED":
            self._finish_step(
                s,
                status="failed",
                detail=f"Trip status is {trip_status!r}, expected COMPLETED",
                data={"trip_status": trip_status},
            )
            resolution.status = "failed"
            resolution.completed_at = datetime.now(timezone.utc)
            await self._emit(on_progress, resolution)
            return resolution
        user_id = trip.get("user_id")
        if not user_id:
            self._finish_step(s, status="failed", detail="user_id missing in trip data")
            resolution.status = "failed"
            resolution.completed_at = datetime.now(timezone.utc)
            await self._emit(on_progress, resolution)
            return resolution
        self._finish_step(
            s,
            status="success",
            detail=f"Trip COMPLETED  •  userId={user_id}",
            data={"trip_status": trip_status, "user_id": user_id},
        )
        await self._emit(on_progress, resolution)

        # ---- Step 5: Delete duplicate Delivered tracking ----
        s = self._start_step(resolution, "Remove Duplicate Delivered Tracking")
        await self._emit(on_progress, resolution)
        del_result = await delete_tracking_service.delete_duplicate_delivered(
            awb=awb, user_id=int(user_id)
        )
        resolution.delete_tracking_payload = del_result
        self._finish_step(
            s,
            status="success",
            detail=(
                f"Removed duplicate Delivered tracking (rows={del_result.get('deleted_rows', 1)})"
                + (" — DEMO" if del_result.get("demo") else "")
            ),
            data=del_result,
        )
        await self._emit(on_progress, resolution)

        # ---- Step 6: Update Tracking ----
        s = self._start_step(resolution, "Update Tracking")
        await self._emit(on_progress, resolution)
        payload = update_tracking_service.build_payload(
            awb=awb,
            user_id=int(user_id),
            remark="",
            shipment_status="Delivered",
        )
        upd_result = await update_tracking_service.update(payload)
        resolution.update_tracking_payload = payload
        self._finish_step(
            s,
            status="success",
            detail=(
                "Tracking updated to Delivered"
                + (" — DEMO" if upd_result.get("demo") else "")
            ),
            data={"request": payload, "response": upd_result},
        )
        await self._emit(on_progress, resolution)

        # ---- Done ----
        resolution.status = "success"
        resolution.completed_at = datetime.now(timezone.utc)
        await self._emit(on_progress, resolution)
        logger.info(f"[RESOLVER] success awb={awb}")
        return resolution
