"""DeliveredButOFDResolver — the 'shipment Delivered but stuck in OFD' SOP.

Pipeline (each step is visible on the live Slack card):
    1. Extract AWB
    2. Verify Shipment                → ShipmentService
    3. Fetch Trip Details             → MetabaseService (via MCP)
    4. Validate Trip Status           → require status == COMPLETED
    5. Fetch User ID                  → require user_id present in trip
    6. Collect Reply                  → assemble tracking-update payload
    7. Tracking Update API            → UpdateTrackingService (POST)
    8. Generate Resolution Report

If any required step fails, subsequent steps are marked "skipped" so the
Resolution Report never misrepresents what actually happened.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from models.resolution import Resolution
from services.metabase_service import metabase_service
from services.shipment_service import shipment_service
from services.update_tracking_service import update_tracking_service

from .base import IssueResolver, ProgressCb

logger = logging.getLogger(__name__)


class DeliveredButOFDResolver(IssueResolver):
    issue_type = "delivered_but_stuck_in_ofd"
    issue_label = "Delivered but Stuck in OFD"

    # Names of every step in execution order. Kept as a class attribute so the
    # report generator can reason about "steps that were expected but skipped".
    STEP_NAMES = (
        "Extract AWB",
        "Verify Shipment",
        "Fetch Trip Details",
        "Validate Trip Status",
        "Fetch User ID",
        "Collect Reply",
        "Tracking Update API",
        "Generate Resolution Report",
    )

    # ------------------------------------------------------------------
    # Report content — moved here so every resolver owns its own
    # Checks/Actions vocabulary. `resolvers.engine.build_resolution_report`
    # and `services.slack_blocks.resolution_report_blocks` both delegate
    # to these methods, keeping the report SOP-specific without any
    # `if issue_type == "..."` branching in shared code.
    # ------------------------------------------------------------------
    def checks_performed(self, resolution):
        def _ok(name: str) -> bool:
            return any(s.name == name and s.status == "success" for s in resolution.steps)

        out: list[str] = []
        if _ok("Verify Shipment"):
            out.append("✓ Shipment Verified")
        if _ok("Fetch Trip Details"):
            out.append("✓ Trip Details Fetched")
        if _ok("Validate Trip Status"):
            out.append("✓ Trip Completed")
        if _ok("Fetch User ID"):
            out.append("✓ User ID Retrieved")
        return out

    def actions_performed(self, resolution):
        def _ok(name: str) -> bool:
            return any(s.name == name and s.status == "success" for s in resolution.steps)

        out: list[str] = []
        if _ok("Collect Reply"):
            out.append("✓ Update Payload Composed")
        if _ok("Tracking Update API"):
            out.append("✓ Shipment Tracking Updated")
        return out

    async def resolve(
        self,
        resolution: Resolution,
        on_progress: ProgressCb = None,
    ) -> Resolution:
        awb = resolution.awb
        logger.info(f"[RESOLVER] start awb={awb}")
        resolution.status = "running"
        await self._emit(on_progress, resolution)

        def _skip_remaining(from_index: int, reason: str) -> None:
            """Mark every step at/after `from_index` as skipped so the final
            report reflects reality (never a phantom ✓)."""
            for name in self.STEP_NAMES[from_index:]:
                step = self._start_step(resolution, name)
                self._finish_step(step, status="skipped", detail=reason)

        # -------------------- Step 1: Extract AWB --------------------
        s = self._start_step(resolution, "Extract AWB")
        await self._emit(on_progress, resolution)
        if not awb:
            self._finish_step(s, status="failed", detail="No AWB found in message")
            _skip_remaining(1, "no AWB")
            resolution.status = "failed"
            resolution.completed_at = datetime.now(timezone.utc)
            await self._emit(on_progress, resolution)
            return resolution
        self._finish_step(s, status="success", detail=f"AWB: {awb}", data={"awb": awb})
        await self._emit(on_progress, resolution)

        # -------------------- Step 2: Verify Shipment --------------------
        s = self._start_step(resolution, "Verify Shipment")
        await self._emit(on_progress, resolution)
        shipment = await shipment_service.verify(awb)
        if not shipment.get("found"):
            self._finish_step(s, status="failed", detail="Shipment not found")
            _skip_remaining(2, "shipment not found")
            resolution.status = "failed"
            resolution.completed_at = datetime.now(timezone.utc)
            await self._emit(on_progress, resolution)
            return resolution
        self._finish_step(s, status="success", detail="Shipment Found", data=shipment)
        await self._emit(on_progress, resolution)

        # -------------------- Step 3: Fetch Trip Details --------------------
        s = self._start_step(resolution, "Fetch Trip Details")
        await self._emit(on_progress, resolution)
        trip = await metabase_service.get_trip_details(awb)
        resolution.trip_details = trip
        trip_status_raw = trip.get("trip_status")
        trip_error = trip.get("error")
        if trip_error or trip_status_raw is None:
            self._finish_step(
                s, status="failed",
                detail=trip_error or f"No trip data returned for AWB {awb}",
                data=trip,
            )
            _skip_remaining(3, "trip details unavailable")
            resolution.status = "failed"
            resolution.completed_at = datetime.now(timezone.utc)
            await self._emit(on_progress, resolution)
            return resolution
        self._finish_step(
            s, status="success",
            detail=f"trip_status={trip_status_raw}  •  source=Metabase",
            data=trip,
        )
        await self._emit(on_progress, resolution)

        # -------------------- Step 4: Validate Trip Status --------------------
        s = self._start_step(resolution, "Validate Trip Status")
        await self._emit(on_progress, resolution)
        trip_status = (trip_status_raw or "").upper()
        if trip_status != "COMPLETED":
            self._finish_step(
                s, status="failed",
                detail=f"Trip status is {trip_status!r}, expected COMPLETED",
                data={"trip_status": trip_status},
            )
            _skip_remaining(4, f"trip status={trip_status!r}")
            resolution.status = "failed"
            resolution.completed_at = datetime.now(timezone.utc)
            await self._emit(on_progress, resolution)
            return resolution
        self._finish_step(
            s, status="success",
            detail="Trip status == COMPLETED",
            data={"trip_status": trip_status},
        )
        await self._emit(on_progress, resolution)

        # -------------------- Step 5: Fetch User ID --------------------
        s = self._start_step(resolution, "Fetch User ID")
        await self._emit(on_progress, resolution)
        user_id = trip.get("user_id")
        if user_id in (None, "", 0):
            self._finish_step(
                s, status="failed",
                detail="user_id missing from trip row",
                data={"trip": trip},
            )
            _skip_remaining(5, "no user_id")
            resolution.status = "failed"
            resolution.completed_at = datetime.now(timezone.utc)
            await self._emit(on_progress, resolution)
            return resolution
        try:
            user_id_int = int(user_id)
        except (TypeError, ValueError):
            self._finish_step(
                s, status="failed",
                detail=f"user_id is not numeric: {user_id!r}",
                data={"user_id": user_id},
            )
            _skip_remaining(5, "invalid user_id")
            resolution.status = "failed"
            resolution.completed_at = datetime.now(timezone.utc)
            await self._emit(on_progress, resolution)
            return resolution
        self._finish_step(
            s, status="success",
            detail=f"userId={user_id_int}",
            data={"user_id": user_id_int},
        )
        await self._emit(on_progress, resolution)

        # -------------------- Step 6: Collect Reply --------------------
        # Build the payload the Update-Tracking API expects. Kept as its
        # own visible step so ops can audit what was submitted.
        s = self._start_step(resolution, "Collect Reply")
        await self._emit(on_progress, resolution)
        payload = update_tracking_service.build_payload(
            awb=awb,
            user_id=user_id_int,
            remark="",
            shipment_status="Delivered",
        )
        resolution.update_tracking_payload = payload
        self._finish_step(
            s, status="success",
            detail=f"payload composed for AWB {awb} → status=Delivered",
            data=payload,
        )
        await self._emit(on_progress, resolution)

        # -------------------- Step 7: Tracking Update API --------------------
        s = self._start_step(resolution, "Tracking Update API")
        await self._emit(on_progress, resolution)
        upd_result = await update_tracking_service.update(payload)
        upd_ok = bool(upd_result.get("ok", True)) and "error" not in upd_result
        if not upd_ok:
            self._finish_step(
                s, status="failed",
                detail=f"Update-Tracking API failed: {upd_result.get('error', 'unknown')}",
                data={"request": payload, "response": upd_result},
            )
            _skip_remaining(7, "tracking update failed")
            resolution.status = "failed"
            resolution.completed_at = datetime.now(timezone.utc)
            await self._emit(on_progress, resolution)
            return resolution
        self._finish_step(
            s, status="success",
            detail=(
                "Tracking updated to Delivered"
                + (" — DEMO" if upd_result.get("demo") else "")
            ),
            data={"request": payload, "response": upd_result},
        )
        await self._emit(on_progress, resolution)

        # -------------------- Step 8: Generate Resolution Report --------------------
        s = self._start_step(resolution, "Generate Resolution Report")
        await self._emit(on_progress, resolution)
        # Actual report text is built by the engine right after resolve() returns
        # (so callers can pick between plain-text and Slack blocks). This step
        # just records that the previous steps succeeded end-to-end.
        self._finish_step(
            s, status="success",
            detail="All checks passed — report generated.",
        )

        resolution.status = "success"
        resolution.completed_at = datetime.now(timezone.utc)
        await self._emit(on_progress, resolution)
        logger.info(f"[RESOLVER] success awb={awb} user_id={user_id_int}")
        return resolution
