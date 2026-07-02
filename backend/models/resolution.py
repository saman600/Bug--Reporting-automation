"""Resolution = a single execution of a resolver workflow for an issue."""
from datetime import datetime
from typing import Any, Literal, Optional
import uuid

from pydantic import Field

from .base import BaseDocument, utcnow

ResolutionStatus = Literal["pending", "running", "success", "failed", "cancelled"]


class ResolutionStep(BaseDocument):
    name: str
    status: Literal["pending", "running", "success", "failed", "skipped"] = "pending"
    detail: Optional[str] = None
    data: Optional[dict[str, Any]] = None
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None


class Resolution(BaseDocument):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    awb: str
    issue_type: str = "delivered_but_stuck_in_ofd"
    issue_label: str = "Delivered but Stuck in OFD"

    # Slack context
    slack_channel_id: Optional[str] = None
    slack_channel_name: Optional[str] = None
    slack_thread_ts: Optional[str] = None
    slack_user_id: Optional[str] = None
    slack_user_name: Optional[str] = None

    # Workflow
    status: ResolutionStatus = "pending"
    steps: list[ResolutionStep] = Field(default_factory=list)

    # Source - 'slack' or 'demo' (admin-triggered simulation)
    source: Literal["slack", "demo"] = "slack"
    triggered_by: Optional[str] = None  # display name

    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    completed_at: Optional[datetime] = None

    # Final payloads (kept for audit)
    trip_details: Optional[dict[str, Any]] = None
    delete_tracking_payload: Optional[dict[str, Any]] = None
    update_tracking_payload: Optional[dict[str, Any]] = None
    rto_unfreeze_payload: Optional[dict[str, Any]] = None
    revoke_delivered_payload: Optional[dict[str, Any]] = None
    undelivered_trip_payload: Optional[dict[str, Any]] = None
    report_text: Optional[str] = None
