"""Slack Events API + Interactivity endpoints.

Two endpoints:

  POST /api/slack/events           — message + app_mention events
  POST /api/slack/interactivity    — block_actions (Resolve / Cancel button clicks)

Both endpoints:
  - Verify Slack signature (v0 HMAC) when SLACK_SIGNING_SECRET is set.
  - Acknowledge Slack with an immediate 200 OK inside the 3-second budget;
    heavy work runs in FastAPI BackgroundTasks after the ack is flushed.
  - Log every stage (request received, verified, parsed, dispatched) so
    silent failures are impossible to miss.

IMPORTANT — Slack app configuration required for the buttons to work:
  Slack app → Interactivity & Shortcuts → Interactivity ON
  Request URL: https://<your-public-host>/api/slack/interactivity
"""
from __future__ import annotations

import json
import logging
import uuid
from typing import Any
from urllib.parse import parse_qs

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import JSONResponse

from detectors.issue_detector import detect
from resolvers.engine import resolver_engine
from services.resolution_service import resolution_service
from services.slack_blocks import (
    detection_blocks,
    resolution_report_blocks,
    step_progress_blocks,
)
from services.slack_service import slack_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/slack", tags=["slack"])


# ---------------- in-memory dedupe ----------------
_seen_event_ids: set[str] = set()
_SEEN_LIMIT = 5000


def _remember(event_id: str) -> bool:
    if not event_id:
        return True
    if event_id in _seen_event_ids:
        return False
    if len(_seen_event_ids) >= _SEEN_LIMIT:
        _seen_event_ids.clear()
    _seen_event_ids.add(event_id)
    return True


def _verify_slack(request: Request, body_str: str) -> None:
    """Signature guard. Raises 401 if verification fails.
    In demo (no signing secret) the check is bypassed with a warning log."""
    if not slack_service.signing_secret:
        return
    ts = request.headers.get("X-Slack-Request-Timestamp", "")
    sig = request.headers.get("X-Slack-Signature", "")
    if not ts or not sig or not slack_service.verify_signature(ts, body_str, sig):
        logger.warning(
            f"[SLACK] signature check FAILED path={request.url.path} "
            f"has_ts={bool(ts)} has_sig={bool(sig)}"
        )
        raise HTTPException(status_code=401, detail="Invalid Slack signature")


# =====================================================================
# /events — inbound message stream
# =====================================================================
@router.post("/events")
async def slack_events(request: Request, bg: BackgroundTasks):
    body_bytes = await request.body()
    body_str = body_bytes.decode("utf-8")
    logger.info(f"[SLACK-EVENTS] received len={len(body_bytes)}B")
    _verify_slack(request, body_str)

    try:
        payload = json.loads(body_str)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    ptype = payload.get("type")
    if ptype == "url_verification":
        return JSONResponse({"challenge": payload.get("challenge", "")})

    if ptype == "event_callback":
        event_id = payload.get("event_id", "")
        if not _remember(event_id):
            logger.info(f"[SLACK-EVENTS] duplicate event_id={event_id}")
            return JSONResponse({"status": "duplicate"})

        event = payload.get("event") or {}
        if event.get("bot_id") or event.get("subtype") in (
            "bot_message", "message_changed", "message_deleted",
        ):
            return JSONResponse({"status": "ignored"})

        if event.get("type") in ("message", "app_mention"):
            logger.info(
                f"[SLACK-EVENTS] dispatch message ts={event.get('ts')} "
                f"ch={event.get('channel')} user={event.get('user')}"
            )
            bg.add_task(_handle_message_event, event)

    return JSONResponse({"status": "ok"})


async def _handle_message_event(event: dict) -> None:
    """Detect issue → post 'Resolve / Cancel' card in the same thread."""
    try:
        text = (event.get("text") or "").strip()
        channel_id = event.get("channel")
        message_ts = event.get("ts")
        user_id = event.get("user")
        thread_ts = event.get("thread_ts") or message_ts

        if not text or not channel_id or not message_ts:
            return
        # Only react to root-level messages
        if event.get("thread_ts") and event.get("thread_ts") != event.get("ts"):
            return
        # Channel filter (only when configured)
        if slack_service.bug_channel_id and channel_id != slack_service.bug_channel_id:
            logger.info(f"[SLACK-EVENTS] channel {channel_id} ≠ {slack_service.bug_channel_id} — ignoring")
            return

        match = detect(text)
        if not match:
            logger.info(f"[SLACK-EVENTS] no issue detected ts={message_ts}")
            return
        logger.info(
            f"[SLACK-EVENTS] issue detected: {match.issue_type} awb={match.awb} "
            f"phrase={match.matched_phrase!r} conf={match.confidence}"
        )

        # Dedupe by thread — one resolution per bug thread
        existing = await resolution_service.find_by_thread(thread_ts)
        if existing:
            logger.info(f"[SLACK-EVENTS] already processed thread {thread_ts}")
            return

        # Pre-create the resolution record so the button payload carries its id
        from models.resolution import Resolution

        user_info = await slack_service.get_user_info(user_id) if user_id else None
        channel_info = await slack_service.get_channel_info(channel_id)
        resolution = Resolution(
            id=str(uuid.uuid4()),
            awb=match.awb,
            issue_type=match.issue_type,
            issue_label=match.issue_label,
            source="slack",
            status="pending",
            slack_channel_id=channel_id,
            slack_channel_name=(channel_info or {}).get("name"),
            slack_thread_ts=thread_ts,
            slack_user_id=user_id,
            slack_user_name=(user_info or {}).get("real_name") or (user_info or {}).get("name"),
            triggered_by=(user_info or {}).get("real_name") or (user_info or {}).get("name"),
        )
        await resolution_service.create(resolution)

        blocks = detection_blocks(
            awb=match.awb, issue_label=match.issue_label, resolution_id=resolution.id,
        )
        await slack_service.post_message(
            channel_id=channel_id,
            text=f"OpsFlow detected: {match.issue_label} • AWB {match.awb}",
            thread_ts=thread_ts,
            blocks=blocks,
        )
        logger.info(f"[SLACK-EVENTS] detection card posted for awb={match.awb} resolution_id={resolution.id}")

    except Exception as e:  # noqa: BLE001
        logger.error(f"[SLACK-EVENTS] handler error: {e}", exc_info=True)


# =====================================================================
# /interactivity — Resolve / Cancel button clicks
# =====================================================================
@router.post("/interactivity")
async def slack_interactivity(request: Request, bg: BackgroundTasks):
    """Slack sends application/x-www-form-urlencoded with a `payload=` field
    containing a JSON blob. We MUST reply 200 within 3 seconds — so we parse,
    dispatch to a background task, and return immediately.
    """
    body_bytes = await request.body()
    body_str = body_bytes.decode("utf-8")
    logger.info(f"[SLACK-INTERACT] received len={len(body_bytes)}B ct={request.headers.get('content-type','')}")

    _verify_slack(request, body_str)

    # Parse the URL-encoded form directly from the raw body (does NOT depend
    # on `await request.form()`, which would fail if body was already read).
    form = parse_qs(body_str, keep_blank_values=True)
    raw_payload = (form.get("payload") or [None])[0]
    if not raw_payload:
        logger.warning("[SLACK-INTERACT] missing payload field in form body")
        raise HTTPException(status_code=400, detail="Missing payload")
    try:
        payload: dict[str, Any] = json.loads(raw_payload)
    except Exception:
        logger.warning("[SLACK-INTERACT] payload JSON parse failed")
        raise HTTPException(status_code=400, detail="Invalid payload JSON")

    ptype = payload.get("type")
    if ptype != "block_actions":
        logger.info(f"[SLACK-INTERACT] ignoring non-block_actions type={ptype!r}")
        return JSONResponse({"status": "ignored"})

    actions = payload.get("actions") or []
    if not actions:
        logger.info("[SLACK-INTERACT] no actions in payload")
        return JSONResponse({"status": "ignored"})

    action = actions[0]
    action_id = action.get("action_id")
    resolution_id = action.get("value")
    channel_id = (payload.get("channel") or {}).get("id")
    msg_ts = (payload.get("container") or {}).get("message_ts") or (payload.get("message") or {}).get("ts")
    user = payload.get("user") or {}
    user_name = user.get("name") or user.get("username") or user.get("id")
    logger.info(
        f"[SLACK-INTERACT] action_id={action_id!r} resolution_id={resolution_id} "
        f"channel={channel_id} msg_ts={msg_ts} user={user_name}"
    )

    if action_id == "opsflow_cancel":
        bg.add_task(
            _handle_cancel,
            resolution_id=resolution_id, channel_id=channel_id, msg_ts=msg_ts,
            user_name=user_name,
        )
    elif action_id == "opsflow_resolve":
        bg.add_task(
            _handle_resolve,
            resolution_id=resolution_id, channel_id=channel_id, msg_ts=msg_ts,
            user_id=user.get("id"), user_name=user_name,
        )
    else:
        logger.warning(f"[SLACK-INTERACT] unknown action_id={action_id!r}")

    # Immediate 200 ack — Slack requires reply within 3s. Heavy work is in bg.
    return JSONResponse({"status": "ok"})


async def _handle_cancel(*, resolution_id, channel_id, msg_ts, user_name):
    logger.info(f"[SLACK-INTERACT] cancel resolution_id={resolution_id} by={user_name}")
    try:
        await resolution_service.update(
            resolution_id, {"status": "cancelled", "triggered_by": user_name}
        )
        if msg_ts:
            await slack_service.update_message(
                channel_id=channel_id, ts=msg_ts,
                text="OpsFlow Assistant — cancelled by user",
                blocks=[{
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": f":x:  *Resolution cancelled* by *{user_name}*"},
                }],
            )
    except Exception as e:  # noqa: BLE001
        logger.error(f"[SLACK-INTERACT] cancel failed: {e}", exc_info=True)


async def _handle_resolve(*, resolution_id, channel_id, msg_ts, user_id, user_name):
    """Run the resolver, edit the original card live, then post the report."""
    logger.info(f"[SLACK-INTERACT] resolve resolution_id={resolution_id} by={user_name}")
    try:
        doc = await resolution_service.get(resolution_id)
        if not doc:
            logger.error(f"[SLACK-INTERACT] resolution {resolution_id} not found in DB")
            if msg_ts:
                await slack_service.update_message(
                    channel_id=channel_id, ts=msg_ts,
                    text="OpsFlow Resolver — record missing",
                    blocks=[{"type": "section", "text": {"type": "mrkdwn",
                            "text": ":warning: *Resolution record not found — cannot proceed.*"}}],
                )
            return
        thread_ts = doc.get("slack_thread_ts")

        # Replace the 'Resolve / Cancel' card with a 'running' card
        if msg_ts:
            await slack_service.update_message(
                channel_id=channel_id, ts=msg_ts,
                text="OpsFlow Resolver — running",
                blocks=[{
                    "type": "section",
                    "text": {"type": "mrkdwn",
                             "text": f":hourglass_flowing_sand:  *Resolving…* — triggered by *{user_name}*"},
                }],
            )

        # Live progress: single pinned thread reply, updated per step
        _progress_ts: dict[str, Any] = {"ts": None}

        async def _on_progress(r) -> None:
            blocks = step_progress_blocks(r)
            if _progress_ts["ts"] is None:
                resp = await slack_service.post_message(
                    channel_id=channel_id, text="OpsFlow Resolver — live",
                    thread_ts=thread_ts, blocks=blocks,
                )
                if resp and resp.get("ts"):
                    _progress_ts["ts"] = resp["ts"]
            else:
                await slack_service.update_message(
                    channel_id=channel_id, ts=_progress_ts["ts"],
                    text="OpsFlow Resolver — live", blocks=blocks,
                )

        # Rehydrate existing pending Resolution so we don't create a duplicate
        from models.resolution import Resolution

        resolution = Resolution(**{k: v for k, v in doc.items() if k != "_id"})
        # Reset step history so each click is a clean run (avoids duplicated
        # steps if Resolve is clicked twice on the same record).
        resolution.steps = []
        resolution.status = "running"
        resolution.completed_at = None
        resolution.triggered_by = user_name
        await resolution_service.save_full(resolution)

        resolver = resolver_engine.get(resolution.issue_type)
        if resolver is None:
            logger.error(f"[SLACK-INTERACT] no resolver registered for {resolution.issue_type}")
            await slack_service.post_message(
                channel_id=channel_id,
                text=":warning: No resolver registered for this issue.",
                thread_ts=thread_ts,
            )
            return

        async def _emit(r):
            await resolution_service.save_full(r)
            await _on_progress(r)

        try:
            await resolver.resolve(resolution, on_progress=_emit)
        except Exception as e:  # noqa: BLE001
            logger.error(f"[SLACK-INTERACT] resolver crashed: {e}", exc_info=True)
            resolution.status = "failed"

        from resolvers.engine import build_resolution_report

        resolution.report_text = build_resolution_report(resolution)
        await resolution_service.save_full(resolution)

        await slack_service.post_message(
            channel_id=channel_id,
            text="OpsFlow Resolver — Resolution Report",
            thread_ts=thread_ts,
            blocks=resolution_report_blocks(resolution),
        )
        logger.info(
            f"[SLACK-INTERACT] resolve done resolution_id={resolution_id} "
            f"final_status={resolution.status}"
        )
    except Exception as e:  # noqa: BLE001
        logger.error(f"[SLACK-INTERACT] resolve handler crashed: {e}", exc_info=True)
