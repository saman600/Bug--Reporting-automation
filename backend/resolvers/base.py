"""Abstract resolver — every SOP plugs in via this interface.

Adding a new SOP requires:
  1. A new ISSUE_PATTERNS entry in detectors/issue_detector.py.
  2. A new subclass of IssueResolver below.
  3. Registering it in resolvers/engine.py.

The Slack listener does NOT need to change.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional

from models.resolution import Resolution, ResolutionStep


# Progress callback signature: (Resolution) -> None  (sync or async)
ProgressCb = Optional[Callable[[Resolution], Any]]


class IssueResolver(ABC):
    """Base class for all SOP resolvers."""

    #: Unique key. Must match detector's issue_type.
    issue_type: str = ""
    issue_label: str = ""

    @abstractmethod
    async def resolve(
        self,
        resolution: Resolution,
        on_progress: ProgressCb = None,
    ) -> Resolution:
        """Run the SOP. Mutates and returns `resolution`."""
        ...

    # ------------------------------------------------------------------
    # Report content — each resolver defines its own Checks / Actions
    # lines so the Resolution Report reflects the SOP that actually ran.
    #
    # Concrete resolvers override these. The default falls back to a
    # generic derivation from step names so a resolver that forgets to
    # override still produces a sensible report instead of an empty one.
    # ------------------------------------------------------------------
    def checks_performed(self, resolution: Resolution) -> list[str]:
        return [
            f"✓ {s.name}"
            for s in resolution.steps
            if s.status == "success" and s.name not in {
                "Extract AWB",
                "Generate Resolution Report",
            }
        ]

    def actions_performed(self, resolution: Resolution) -> list[str]:  # noqa: ARG002
        return []

    # ------------------------------------------------------------------
    # Step helpers — shared by all concrete resolvers
    # ------------------------------------------------------------------
    @staticmethod
    def _start_step(resolution: Resolution, name: str) -> ResolutionStep:
        step = ResolutionStep(
            name=name,
            status="running",
            started_at=datetime.now(timezone.utc),
        )
        resolution.steps.append(step)
        return step

    @staticmethod
    def _finish_step(
        step: ResolutionStep,
        *,
        status: str = "success",
        detail: Optional[str] = None,
        data: Optional[dict[str, Any]] = None,
    ) -> None:
        step.status = status  # type: ignore[assignment]
        step.detail = detail
        step.data = data
        step.finished_at = datetime.now(timezone.utc)

    @staticmethod
    async def _emit(on_progress: ProgressCb, resolution: Resolution) -> None:
        if on_progress is None:
            return
        result = on_progress(resolution)
        if hasattr(result, "__await__"):
            await result  # type: ignore[misc]
