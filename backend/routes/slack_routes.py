"""Slack Events API + Interactivity endpoints.

Two endpoints (both production-correct):

  POST /api/slack/events
      - URL verification handshake
      - message + app_mention events
      - signature-verified (skipped in demo mode when SLACK_SIGNING_SECRET is empty)

  POST /api/slack/interactivity
      - Button clicks ('Resolve' / 'Cancel') on the detection card
      - Slack sends application/x-www-form-urlencoded with a `payload=` field
"""
from __future__ import annotations

import json
import logging
import re
import uuid
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import JSONResponse

from database import db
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


# ---------------- /events ----------------
@router.post("/events")
async def slack_events(request: Request, bg: BackgroundTasks):
    print("========== SLACK EVENT RECEIVED ==========")

    body_bytes = await request.body()
    body_str = body_bytes.decode("utf-8")

    # Signature check (skipped in demo when no secret)
    if slack_service.signing_secret:
        ts = request.headers.get("X-Slack-Request-Timestamp", "")
        sig = request.headers.get("X-Slack-Signature", "")
        if not ts or not sig or not slack_service.verify_signature(ts, body_str, sig):
            logger.warning("[SLACK-EVENTS] signature verification failed")
            raise HTTPException(status_code=401, detail="Invalid Slack signature")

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
            return JSONResponse({"status": "duplicate"})

        event = payload.get("event") or {}
        if event.get("bot_id") or event.get("subtype") in (
            "bot_message",
            "message_changed",
            "message_deleted",
        ):
            return JSONResponse({"status": "ignored"})

        if event.get("type") in ("message", "app_mention"):
            bg.add_task(_handle_message_event, event)

    return JSONResponse({"status": "ok"})


async def _handle_message_event(event: dict) -> None:
    """Detect issue → reply with Resolve/Cancel card."""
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
            logger.info("[SLACK-EVENTS] channel mismatch — ignoring")
            return

        match = detect(text)
        if not match:
            logger.info(f"[SLACK-EVENTS] no issue detected ts={message_ts}")
            return

        # Dedupe by thread
        existing = await resolution_service.find_by_thread(thread_ts)
        if existing:
            logger.info(f"[SLACK-EVENTS] already processed thread {thread_ts}")
            return

        # Pre-create the resolution record so the button payload can carry its id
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

        # Post the detection card
        blocks = detection_blocks(
            awb=match.awb,
            issue_label=match.issue_label,
            resolution_id=resolution.id,
        )
        await slack_service.post_message(
            channel_id=channel_id,
            text=f"OpsFlow detected: {match.issue_label} • AWB {match.awb}",
            thread_ts=thread_ts,
            blocks=blocks,
        )
        logger.info(f"[SLACK-EVENTS] detection card posted for {match.awb}")

    except Exception as e:  # noqa: BLE001
        logger.error(f"[SLACK-EVENTS] handler error: {e}", exc_info=True)


# ---------------- /interactivity ----------------
@router.post("/interactivity")
async def slack_interactivity(request: Request, bg: BackgroundTasks):
    body_bytes = await request.body()
    body_str = body_bytes.decode("utf-8")

    if slack_service.signing_secret:
        ts = request.headers.get("X-Slack-Request-Timestamp", "")
        sig = request.headers.get("X-Slack-Signature", "")
        if not ts or not sig or not slack_service.verify_signature(ts, body_str, sig):
            raise HTTPException(status_code=401, detail="Invalid Slack signature")

    # Slack sends application/x-www-form-urlencoded with payload=<json>
    form = await request.form()
    raw = form.get("payload")
    if not raw:
        raise HTTPException(status_code=400, detail="Missing payload")
    try:
        payload = json.loads(raw)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid payload JSON")

    if payload.get("type") != "block_actions":
        return JSONResponse({"status": "ignored"})

    actions = payload.get("actions") or []
    if not actions:
        return JSONResponse({"status": "ignored"})

    action = actions[0]
    action_id = action.get("action_id")
    resolution_id = action.get("value")
    channel_id = (payload.get("channel") or {}).get("id")
    msg_ts = (payload.get("container") or {}).get("message_ts")
    user = payload.get("user") or {}

    if action_id == "opsflow_cancel":
        bg.add_task(
            _handle_cancel,
            resolution_id=resolution_id,
            channel_id=channel_id,
            msg_ts=msg_ts,
            user_name=user.get("name") or user.get("id"),
        )
    elif action_id == "opsflow_resolve":
        bg.add_task(
            _handle_resolve,
            resolution_id=resolution_id,
            channel_id=channel_id,
            msg_ts=msg_ts,
            user_id=user.get("id"),
            user_name=user.get("name") or user.get("id"),
        )

    return JSONResponse({"status": "ok"})


async def _handle_cancel(*, resolution_id, channel_id, msg_ts, user_name):
    await resolution_service.update(
        resolution_id, {"status": "cancelled", "triggered_by": user_name}
    )
    if msg_ts:
        await slack_service.update_message(
            channel_id=channel_id,
            ts=msg_ts,
            text="OpsFlow Assistant — cancelled by user",
            blocks=[
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": f":x:  *Resolution cancelled* by *{user_name}*",
                    },
                }
            ],
        )


async def _handle_resolve(*, resolution_id, channel_id, msg_ts, user_id, user_name):
    """Run the resolver, edit the original message live, then post the report."""
    doc = await resolution_service.get(resolution_id)
    if not doc:
        logger.error(f"[SLACK-INTERACT] resolution {resolution_id} not found")
        return
    thread_ts = doc.get("slack_thread_ts")

    from detectors.issue_detector import IssueMatch

    match = IssueMatch(
        issue_type=doc["issue_type"],
        issue_label=doc["issue_label"],
        awb=doc["awb"],
        matched_phrase="",
        confidence=1.0,
    )

    # Replace the original 'Resolve / Cancel' card with a live progress card
    if msg_ts:
        await slack_service.update_message(
            channel_id=channel_id,
            ts=msg_ts,
            text="OpsFlow Resolver — running",
            blocks=[
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": f":hourglass_flowing_sand:  *Resolving…* — triggered by *{user_name}*",
                    },
                }
            ],
        )

    async def _on_progress(r) -> None:
        # Post a single live progress reply, updating it as steps complete.
        nonlocal _progress_ts
        blocks = step_progress_blocks(r)
        if _progress_ts is None:
            resp = await slack_service.post_message(
                channel_id=channel_id,
                text="OpsFlow Resolver — live",
                thread_ts=thread_ts,
                blocks=blocks,
            )
            if resp and resp.get("ts"):
                _progress_ts = resp["ts"]
        else:
            await slack_service.update_message(
                channel_id=channel_id,
                ts=_progress_ts,
                text="OpsFlow Resolver — live",
                blocks=blocks,
            )

    _progress_ts: str | None = None

    # Reuse the pre-created Resolution by updating it (do NOT create a duplicate).
    # ResolverEngine.run() creates a new Resolution doc; here we instead use the
    # existing pending doc, advance it through the resolver directly.
    from models.resolution import Resolution

    resolution = Resolution(**{k: v for k, v in doc.items() if k != "_id"})
    resolution.status = "running"
    resolution.triggered_by = user_name
    await resolution_service.save_full(resolution)

    resolver = resolver_engine.get(match.issue_type)
    if resolver is None:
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

    # Final report
    from resolvers.engine import build_resolution_report

    resolution.report_text = build_resolution_report(resolution)
    await resolution_service.save_full(resolution)

    await slack_service.post_message(
        channel_id=channel_id,
        text="OpsFlow Resolver — Resolution Report",
        thread_ts=thread_ts,
        blocks=resolution_report_blocks(resolution),
    )
