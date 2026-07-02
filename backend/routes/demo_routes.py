"""Demo / simulation routes.

Because the platform runs in DEMO MODE (no real Slack tokens), the admin
dashboard needs a way to *preview* the resolver end-to-end. These endpoints:

  POST /api/demo/detect       → run the detector on raw text
  POST /api/demo/simulate     → full Slack → detect → resolve → report flow
                                (streams progress via Server-Sent Events when
                                 ?stream=true, otherwise returns final JSON)
"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from auth import require_admin
from detectors.issue_detector import detect
from models.resolution import Resolution
from resolvers.engine import build_resolution_report, resolver_engine
from services.resolution_service import resolution_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/demo", tags=["demo"])


class DetectRequest(BaseModel):
    text: str


class SimulateRequest(BaseModel):
    text: str
    user_name: Optional[str] = "Admin Simulation"
    channel_name: Optional[str] = "bug-reporting"


@router.post("/detect")
async def demo_detect(req: DetectRequest, user: dict = Depends(require_admin)):
    m = detect(req.text)
    if not m:
        return {"matched": False}
    return {
        "matched": True,
        "issue_type": m.issue_type,
        "issue_label": m.issue_label,
        "awb": m.awb,
        "matched_phrase": m.matched_phrase,
        "confidence": m.confidence,
    }


@router.post("/simulate")
async def demo_simulate(req: SimulateRequest, user: dict = Depends(require_admin)):
    """Run the whole pipeline and return the resolution + report (non-streaming)."""
    m = detect(req.text)
    if not m:
        raise HTTPException(status_code=400, detail="No supported issue detected in text.")

    resolution = Resolution(
        id=str(uuid.uuid4()),
        awb=m.awb,
        issue_type=m.issue_type,
        issue_label=m.issue_label,
        source="demo",
        slack_channel_name=req.channel_name,
        slack_thread_ts=f"demo-{uuid.uuid4()}",
        slack_user_name=req.user_name,
        triggered_by=user.get("name") or user.get("email"),
    )
    await resolution_service.create(resolution)

    resolver = resolver_engine.get(m.issue_type)
    if resolver is None:
        raise HTTPException(status_code=500, detail="No resolver registered.")

    async def _persist(r):
        await resolution_service.save_full(r)

    try:
        await resolver.resolve(resolution, on_progress=_persist)
    except Exception as e:  # noqa: BLE001
        logger.error(f"[DEMO] resolver crashed: {e}", exc_info=True)
        resolution.status = "failed"

    resolution.report_text = build_resolution_report(resolution)
    await resolution_service.save_full(resolution)
    return resolution.model_dump()


@router.post("/simulate/stream")
async def demo_simulate_stream(req: SimulateRequest, user: dict = Depends(require_admin)):
    """Stream the simulation as Server-Sent Events for live UI updates."""
    m = detect(req.text)
    if not m:
        raise HTTPException(status_code=400, detail="No supported issue detected in text.")

    resolution = Resolution(
        id=str(uuid.uuid4()),
        awb=m.awb,
        issue_type=m.issue_type,
        issue_label=m.issue_label,
        source="demo",
        slack_channel_name=req.channel_name,
        slack_thread_ts=f"demo-{uuid.uuid4()}",
        slack_user_name=req.user_name,
        triggered_by=user.get("name") or user.get("email"),
    )
    await resolution_service.create(resolution)

    queue: asyncio.Queue = asyncio.Queue()
    DONE = object()

    async def _emit(r):
        await resolution_service.save_full(r)
        # Send a snapshot of the resolution
        await queue.put(r.model_dump())

    async def _run():
        resolver = resolver_engine.get(m.issue_type)
        try:
            await resolver.resolve(resolution, on_progress=_emit)
        except Exception as e:  # noqa: BLE001
            logger.error(f"[DEMO-STREAM] resolver crashed: {e}", exc_info=True)
            resolution.status = "failed"
        resolution.report_text = build_resolution_report(resolution)
        await resolution_service.save_full(resolution)
        await queue.put({"final": True, **resolution.model_dump()})
        await queue.put(DONE)

    asyncio.create_task(_run())

    async def _stream():
        while True:
            item = await queue.get()
            if item is DONE:
                yield "event: end\ndata: {}\n\n"
                break
            # Slow each frame slightly so the UI has time to animate
            await asyncio.sleep(0.35)
            yield f"data: {json.dumps(item, default=str)}\n\n"

    return StreamingResponse(
        _stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )
