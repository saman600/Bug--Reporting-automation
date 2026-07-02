"""ResolverEngine — registry + dispatcher for all SOP resolvers.

Adding a new SOP:
    1. Create a subclass of IssueResolver.
    2. Add an instance to `_REGISTRY` below.
That's it. No Slack handler changes required.
"""
from __future__ import annotations

import logging
from typing import Optional

from detectors.issue_detector import IssueMatch
from models.resolution import Resolution
from services.resolution_service import resolution_service

from .base import IssueResolver, ProgressCb
from .delivered_ofd_resolver import DeliveredButOFDResolver

logger = logging.getLogger(__name__)


class ResolverEngine:
    def __init__(self) -> None:
        self._registry: dict[str, IssueResolver] = {}
        self._register(DeliveredButOFDResolver())

    # ---------- registration ----------
    def _register(self, resolver: IssueResolver) -> None:
        self._registry[resolver.issue_type] = resolver
        logger.info(f"[ENGINE] registered resolver: {resolver.issue_type}")

    def supports(self, issue_type: str) -> bool:
        return issue_type in self._registry

    def list_supported(self) -> list[dict[str, str]]:
        return [
            {"issue_type": r.issue_type, "label": r.issue_label}
            for r in self._registry.values()
        ]

    def get(self, issue_type: str) -> Optional[IssueResolver]:
        return self._registry.get(issue_type)

    # ---------- execution ----------
    async def run(
        self,
        *,
        match: IssueMatch,
        source: str = "slack",
        slack_channel_id: Optional[str] = None,
        slack_channel_name: Optional[str] = None,
        slack_thread_ts: Optional[str] = None,
        slack_user_id: Optional[str] = None,
        slack_user_name: Optional[str] = None,
        triggered_by: Optional[str] = None,
        on_progress: ProgressCb = None,
    ) -> Resolution:
        resolver = self.get(match.issue_type)
        if not resolver:
            raise ValueError(f"No resolver registered for {match.issue_type!r}")

        resolution = Resolution(
            awb=match.awb,
            issue_type=match.issue_type,
            issue_label=match.issue_label,
            source=source,  # type: ignore[arg-type]
            slack_channel_id=slack_channel_id,
            slack_channel_name=slack_channel_name,
            slack_thread_ts=slack_thread_ts,
            slack_user_id=slack_user_id,
            slack_user_name=slack_user_name,
            triggered_by=triggered_by or slack_user_name,
        )
        await resolution_service.create(resolution)

        async def _persist_progress(r: Resolution) -> None:
            await resolution_service.save_full(r)
            if on_progress is not None:
                result = on_progress(r)
                if hasattr(result, "__await__"):
                    await result  # type: ignore[misc]

        try:
            await resolver.resolve(resolution, on_progress=_persist_progress)
        except Exception as e:  # noqa: BLE001
            logger.error(f"[ENGINE] resolver crashed: {e}", exc_info=True)
            resolution.status = "failed"

        resolution.report_text = build_resolution_report(resolution)
        await resolution_service.save_full(resolution)
        return resolution


def build_resolution_report(r: Resolution) -> str:
    """Plain-text Resolution Report (matches the spec exactly)."""
    lines = [
        "────────────────────────",
        "Resolution Report",
        "",
        f"Shipment: {r.awb}",
        f"Issue: {r.issue_label}",
        "",
        "Checks Performed",
    ]
    checks_done = []
    if any(s.name == "Verify Shipment" and s.status == "success" for s in r.steps):
        checks_done.append("✓ Shipment Verified")
    if any(
        s.name == "Validate Trip Status" and s.status == "success" for s in r.steps
    ):
        checks_done.append("✓ Trip Completed")
    if any(s.name == "Fetch Trip Details" and s.status == "success" for s in r.steps):
        checks_done.append("✓ User ID Retrieved")
    lines += checks_done or ["—"]

    lines += ["", "Actions Performed"]
    actions_done = []
    if any(
        s.name == "Remove Duplicate Delivered Tracking" and s.status == "success"
        for s in r.steps
    ):
        actions_done.append("✓ Duplicate Delivered Tracking Removed")
    if any(s.name == "Update Tracking" and s.status == "success" for s in r.steps):
        actions_done.append("✓ Shipment Tracking Updated")
    lines += actions_done or ["—"]

    lines += [
        "",
        f"Status: {'SUCCESS' if r.status == 'success' else r.status.upper()}",
        "────────────────────────",
    ]
    return "\n".join(lines)


resolver_engine = ResolverEngine()
