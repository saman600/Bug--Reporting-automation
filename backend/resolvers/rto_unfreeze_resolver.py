"""RTOUnfreezeResolver — the 'RTO Unfreeze' SOP.

Pipeline (each step is visible on the live Slack card, in the same thread):
    1. Extract AWB
    2. Verify Shipment                → ShipmentService
    3. Fetch Trip Details             → MetabaseService (awb, user_id,
                                          trip_status, trip_id, payment_type)
    4. Validate Payment Type          → must be COD; PREPAID short-circuits
                                          with a Slack notice in the same thread
    5. Collect Reply                  → assemble RTO-unfreeze payload
    6. RTO Unfreeze API               → RTOUnfreezeService (POST)
    7. Generate Resolution Report

Design mirrors DeliveredButOFDResolver exactly:
    - Every step is created via `_start_step`/`_finish_step` on the shared
      base class so the live Slack progress card renders identically.
    - Downstream steps are `skipped` (never phantom-✓) whenever a required
      precondition fails — the Resolution Report always reflects reality.
    - Slack thread continuity is handled by `routes/slack_routes.py`; this
      resolver only decides what to say and via which Slack helper.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from models.resolution import Resolution
from services.metabase_service import metabase_service
from services.rto_unfreeze_service import rto_unfreeze_service
from services.shipment_service import shipment_service
from services.slack_service import slack_service

from .base import IssueResolver, ProgressCb

logger = logging.getLogger(__name__)


# Slack user IDs to cc on the PREPAID short-circuit notice (per SOP spec).
_PREPAID_CC_USER_IDS = ("U0AQ8P93Y5R", "U080759JM39")


class RTOUnfreezeResolver(IssueResolver):
    issue_type = "rto_unfreeze"
    issue_label = "RTO Unfreeze"

    STEP_NAMES = (
        "Extract AWB",
        "Verify Shipment",
        "Fetch Trip Details",
        "Validate Payment Type",
        "Collect Reply",
        "RTO Unfreeze API",
        "Generate Resolution Report",
    )

    # ------------------------------------------------------------------
    # Report content — used by both the plain-text and Slack-block report
    # renderers via `resolvers.engine.build_resolution_report`.
    # A ✓ line only shows when the *named* step actually succeeded.
    # ------------------------------------------------------------------
    def checks_performed(self, resolution: Resolution) -> list[str]:
        out: list[str] = []
        if _step_ok(resolution, "Verify Shipment"):
            out.append("✓ Shipment Verified")
        if _step_ok(resolution, "Fetch Trip Details"):
            out.append("✓ Trip Details Fetched")
        if _step_ok(resolution, "Validate Payment Type"):
            out.append("✓ Payment Type Verified")
        return out

    def actions_performed(self, resolution: Resolution) -> list[str]:
        out: list[str] = []
        if _step_ok(resolution, "Collect Reply"):
            out.append("✓ RTO Unfreeze Payload Composed")
        if _step_ok(resolution, "RTO Unfreeze API"):
            out.append("✓ RTO API Executed")
        return out

    # ------------------------------------------------------------------
    async def resolve(
        self,
        resolution: Resolution,
        on_progress: ProgressCb = None,
    ) -> Resolution:
        awb = resolution.awb
        logger.info(f"[RTO-RESOLVER] start awb={awb}")
        resolution.status = "running"
        await self._emit(on_progress, resolution)

        def _skip_remaining(from_index: int, reason: str) -> None:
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
        trip_error = trip.get("error")
        if trip_error:
            self._finish_step(
                s, status="failed",
                detail=trip_error,
                data=trip,
            )
            _skip_remaining(3, "trip details unavailable")
            resolution.status = "failed"
            resolution.completed_at = datetime.now(timezone.utc)
            await self._emit(on_progress, resolution)
            return resolution

        user_id = trip.get("user_id")
        trip_id = trip.get("trip_id")
        payment_type_raw = trip.get("payment_type")
        trip_status = trip.get("trip_status")

        missing: list[str] = []
        if user_id in (None, "", 0):
            missing.append("user_id")
        if trip_id in (None, "", 0):
            missing.append("trip_id")
        if not payment_type_raw:
            missing.append("payment_type")

        if missing:
            self._finish_step(
                s, status="failed",
                detail=f"Missing field(s) from trip row: {', '.join(missing)}",
                data=trip,
            )
            _skip_remaining(3, f"missing {','.join(missing)}")
            resolution.status = "failed"
            resolution.completed_at = datetime.now(timezone.utc)
            await self._emit(on_progress, resolution)
            return resolution

        try:
            user_id_int = int(user_id)
            trip_id_int = int(trip_id)
        except (TypeError, ValueError):
            self._finish_step(
                s, status="failed",
                detail=f"user_id/trip_id not numeric: user_id={user_id!r} trip_id={trip_id!r}",
                data=trip,
            )
            _skip_remaining(3, "invalid user_id/trip_id")
            resolution.status = "failed"
            resolution.completed_at = datetime.now(timezone.utc)
            await self._emit(on_progress, resolution)
            return resolution

        payment_type = str(payment_type_raw).strip().upper()
        self._finish_step(
            s, status="success",
            detail=(
                f"userId={user_id_int} • tripId={trip_id_int} • "
                f"paymentType={payment_type} • tripStatus={trip_status} • source=Metabase"
            ),
            data={
                "user_id": user_id_int,
                "trip_id": trip_id_int,
                "payment_type": payment_type,
                "trip_status": trip_status,
                "raw": trip.get("raw"),
            },
        )
        await self._emit(on_progress, resolution)

        # -------------------- Step 4: Validate Payment Type --------------------
        s = self._start_step(resolution, "Validate Payment Type")
        await self._emit(on_progress, resolution)
        if payment_type != "COD":
            # PREPAID (or anything ≠ COD) → STOP. Do NOT call the RTO API.
            self._finish_step(
                s, status="failed",
                detail=(
                    f"Payment type is {payment_type!r}; RTO Unfreeze API "
                    "skipped — manual intervention required."
                ),
                data={"payment_type": payment_type},
            )
            _skip_remaining(4, f"payment_type={payment_type} (not COD)")

            # Post the PREPAID notice inside the SAME Slack thread.
            await self._post_prepaid_notice(resolution)

            resolution.status = "failed"
            resolution.completed_at = datetime.now(timezone.utc)
            await self._emit(on_progress, resolution)
            logger.info(f"[RTO-RESOLVER] stop awb={awb} — payment_type={payment_type}")
            return resolution

        self._finish_step(
            s, status="success",
            detail="Payment type == COD",
            data={"payment_type": payment_type},
        )
        await self._emit(on_progress, resolution)

        # -------------------- Step 5: Collect Reply --------------------
        s = self._start_step(resolution, "Collect Reply")
        await self._emit(on_progress, resolution)
        payload = rto_unfreeze_service.build_payload(
            awb=awb,
            user_id=user_id_int,
            trip_id=trip_id_int,
            payment_type=payment_type,
            remark="",
        )
        resolution.rto_unfreeze_payload = payload
        self._finish_step(
            s, status="success",
            detail=f"payload composed for AWB {awb} • tripId={trip_id_int}",
            data=payload,
        )
        await self._emit(on_progress, resolution)

        # -------------------- Step 6: RTO Unfreeze API --------------------
        s = self._start_step(resolution, "RTO Unfreeze API")
        await self._emit(on_progress, resolution)
        api_result = await rto_unfreeze_service.unfreeze(payload)
        api_ok = bool(api_result.get("ok", True)) and "error" not in api_result
        if not api_ok:
            self._finish_step(
                s, status="failed",
                detail=f"RTO Unfreeze API failed: {api_result.get('error', 'unknown')}",
                data={"request": payload, "response": api_result},
            )
            _skip_remaining(6, "rto unfreeze api failed")
            resolution.status = "failed"
            resolution.completed_at = datetime.now(timezone.utc)
            await self._emit(on_progress, resolution)
            return resolution
        self._finish_step(
            s, status="success",
            detail=(
                "RTO Unfreeze API executed"
                + (" — DEMO" if api_result.get("demo") else "")
            ),
            data={"request": payload, "response": api_result},
        )
        await self._emit(on_progress, resolution)

        # -------------------- Step 7: Generate Resolution Report --------------------
        s = self._start_step(resolution, "Generate Resolution Report")
        await self._emit(on_progress, resolution)
        # Actual report text is built by the engine right after resolve() returns.
        self._finish_step(
            s, status="success",
            detail="All checks passed — report generated.",
        )

        resolution.status = "success"
        resolution.completed_at = datetime.now(timezone.utc)
        await self._emit(on_progress, resolution)
        logger.info(
            f"[RTO-RESOLVER] success awb={awb} user_id={user_id_int} trip_id={trip_id_int}"
        )
        return resolution

    # ------------------------------------------------------------------
    # PREPAID short-circuit notice — posted inside the SAME Slack thread.
    # ------------------------------------------------------------------
    async def _post_prepaid_notice(self, resolution: Resolution) -> None:
        """Post the PREPAID warning in the same thread as the bug report.

        No-op for demo/source == 'demo' resolutions (no real thread to reply
        into). Never raises — Slack failures are logged but must not crash
        the resolver pipeline (identical policy to the rest of the codebase).
        """
        channel_id = resolution.slack_channel_id
        thread_ts = resolution.slack_thread_ts
        if not channel_id or not thread_ts or resolution.source == "demo":
            logger.info(
                f"[RTO-RESOLVER] skipping PREPAID notice — "
                f"source={resolution.source} channel={channel_id} thread={thread_ts}"
            )
            return

        cc = " ".join(f"<@{uid}>" for uid in _PREPAID_CC_USER_IDS)
        text = (
            "⚠️ *PREPAID SHIPMENT*\n\n"
            "This shipment is *PREPAID*.\n"
            "Manual intervention is required.\n"
            "Kindly assist.\n\n"
            f"cc {cc}"
        )
        blocks = [
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": text},
            },
            {
                "type": "context",
                "elements": [
                    {
                        "type": "mrkdwn",
                        "text": f"AWB `{resolution.awb}` • RTO Unfreeze halted",
                    }
                ],
            },
        ]
        try:
            await slack_service.post_message(
                channel_id=channel_id,
                text=(
                    "PREPAID SHIPMENT — manual intervention required "
                    f"for AWB {resolution.awb}"
                ),
                thread_ts=thread_ts,
                blocks=blocks,
            )
        except Exception as e:  # noqa: BLE001 — Slack must never take down the pipeline
            logger.error(f"[RTO-RESOLVER] PREPAID notice post failed: {e!r}", exc_info=True)


def _step_ok(resolution: Resolution, step_name: str) -> bool:
    return any(s.name == step_name and s.status == "success" for s in resolution.steps)
