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
from .delivered_to_undelivered_resolver import DeliveredToUndeliveredResolver
from .rto_unfreeze_resolver import RTOUnfreezeResolver

logger = logging.getLogger(__name__)


class ResolverEngine:
    def __init__(self) -> None:
        self._registry: dict[str, IssueResolver] = {}
        self._register(DeliveredButOFDResolver())
        self._register(RTOUnfreezeResolver())
        self._register(DeliveredToUndeliveredResolver())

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
    """Plain-text Resolution Report.

    Delegates Checks / Actions vocabulary to the concrete resolver so each
    SOP produces a report that matches the workflow it actually ran. Shared
    code has NO SOP-specific branching — new resolvers plug in by overriding
    `checks_performed` / `actions_performed` on `IssueResolver`.
    """
    resolver = resolver_engine.get(r.issue_type)
    if resolver is not None:
        checks = resolver.checks_performed(r)
        actions = resolver.actions_performed(r)
    else:
        # Fallback: keep the report useful even for a stray issue_type
        checks = [f"✓ {s.name}" for s in r.steps if s.status == "success"]
        actions = []

    lines = [
        "────────────────────────",
        "Resolution Report",
        "",
        f"Shipment: {r.awb}",
        f"Issue: {r.issue_label}",
        "",
        "Checks Performed",
    ]
    lines += checks or ["—"]
    lines += ["", "Actions Performed"]
    lines += actions or ["—"]
    lines += [
        "",
        f"Status: {'SUCCESS' if r.status == 'success' else r.status.upper()}",
        "────────────────────────",
    ]
    return "\n".join(lines)


resolver_engine = ResolverEngine()
