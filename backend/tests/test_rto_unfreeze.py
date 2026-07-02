"""RTO Unfreeze resolver — behaviour tests.

Covers what the HTTP-level tests can't reach in demo mode: the trip-details
step needs an MCP-backed Metabase, which is deliberately not stubbed out in
production code (see PRD: `The service NEVER returns mock/demo data.`). We
monkey-patch `metabase_service.get_trip_details` at test time to exercise:

  1. COD success path      → RTO Unfreeze API called, report success.
  2. PREPAID short-circuit → API NOT called, PREPAID notice posted in the
                             same Slack thread, resolution `failed`.
  3. Missing trip fields   → resolver stops with a clean failure and skips
                             every downstream step (no phantom ✓).
  4. Report generation is delegated to the resolver's own
     `checks_performed` / `actions_performed` — no OFD wording leaks into
     an RTO report.

The OFD resolver is untouched here; its own tests still cover its report.
"""
from __future__ import annotations

import asyncio
from typing import Any

import pytest

from models.resolution import Resolution
from resolvers.engine import build_resolution_report, resolver_engine
from services import rto_unfreeze_service as rto_mod
from services import slack_service as slack_mod


def _make_resolution(source: str = "slack") -> Resolution:
    return Resolution(
        awb="BZ2245119807",
        issue_type="rto_unfreeze",
        issue_label="RTO Unfreeze",
        source=source,  # type: ignore[arg-type]
        slack_channel_id="C_TEST",
        slack_thread_ts="1700000000.000100",
    )


# --------------------------------------------------------------------------
# Registry
# --------------------------------------------------------------------------
def test_rto_resolver_registered():
    assert resolver_engine.supports("rto_unfreeze")
    types = {s["issue_type"] for s in resolver_engine.list_supported()}
    # RTO + OFD must both be in the registry; other SOPs may also be present.
    assert {"delivered_but_stuck_in_ofd", "rto_unfreeze"}.issubset(types)


# --------------------------------------------------------------------------
# COD → RTO API success
# --------------------------------------------------------------------------
def test_cod_success_path(monkeypatch):
    resolver = resolver_engine.get("rto_unfreeze")
    assert resolver is not None

    async def _fake_trip(awb: str) -> dict[str, Any]:
        return {
            "awb": awb,
            "trip_status": "IN_PROGRESS",
            "user_id": 411,
            "trip_id": 8891,
            "payment_type": "COD",
            "source": "Metabase",
        }

    unfreeze_calls: list[dict[str, Any]] = []

    async def _fake_unfreeze(payload: dict[str, Any]) -> dict[str, Any]:
        unfreeze_calls.append(payload)
        return {"ok": True, "response": {"unfrozen": True}}

    async def _no_slack(**kwargs):  # noqa: ANN003
        return {"ok": True}

    monkeypatch.setattr(
        "services.metabase_service.metabase_service.get_trip_details", _fake_trip
    )
    monkeypatch.setattr(
        rto_mod.rto_unfreeze_service, "unfreeze", _fake_unfreeze
    )
    monkeypatch.setattr(slack_mod.slack_service, "post_message", _no_slack)

    r = _make_resolution()
    asyncio.get_event_loop().run_until_complete(resolver.resolve(r))

    assert r.status == "success", [s.model_dump() for s in r.steps]
    names_success = {s.name for s in r.steps if s.status == "success"}
    assert names_success == {
        "Extract AWB",
        "Verify Shipment",
        "Fetch Trip Details",
        "Validate Payment Type",
        "Collect Reply",
        "RTO Unfreeze API",
        "Generate Resolution Report",
    }
    # RTO API was called exactly once with the composed payload
    assert len(unfreeze_calls) == 1
    payload = unfreeze_calls[0]
    assert payload["awb"] == "BZ2245119807"
    assert payload["userId"] == 411
    assert payload["tripId"] == 8891
    assert payload["paymentType"] == "COD"
    # Report uses RTO vocabulary (never OFD)
    r.report_text = build_resolution_report(r)
    assert "RTO API Executed" in r.report_text
    assert "Payment Type Verified" in r.report_text
    assert "Update Payload Composed" not in r.report_text  # OFD wording
    assert "Shipment Tracking Updated" not in r.report_text  # OFD wording


# --------------------------------------------------------------------------
# PREPAID → short-circuit, API not called, Slack notice posted in same thread
# --------------------------------------------------------------------------
def test_prepaid_short_circuit(monkeypatch):
    resolver = resolver_engine.get("rto_unfreeze")
    assert resolver is not None

    async def _fake_trip(awb: str) -> dict[str, Any]:
        return {
            "awb": awb,
            "trip_status": "IN_PROGRESS",
            "user_id": 412,
            "trip_id": 8892,
            "payment_type": "PREPAID",
            "source": "Metabase",
        }

    called: dict[str, Any] = {"unfreeze": 0, "slack": []}

    async def _forbidden_unfreeze(payload):  # noqa: ANN001
        called["unfreeze"] += 1
        return {"ok": True}

    async def _capture_slack(**kwargs):  # noqa: ANN003
        called["slack"].append(kwargs)
        return {"ok": True, "ts": "1.0"}

    monkeypatch.setattr(
        "services.metabase_service.metabase_service.get_trip_details", _fake_trip
    )
    monkeypatch.setattr(
        rto_mod.rto_unfreeze_service, "unfreeze", _forbidden_unfreeze
    )
    monkeypatch.setattr(slack_mod.slack_service, "post_message", _capture_slack)

    r = _make_resolution()
    asyncio.get_event_loop().run_until_complete(resolver.resolve(r))

    # Terminal state is failed, API was NOT called
    assert r.status == "failed"
    assert called["unfreeze"] == 0

    # PREPAID notice posted in the SAME thread
    assert len(called["slack"]) == 1
    notice = called["slack"][0]
    assert notice["channel_id"] == "C_TEST"
    assert notice["thread_ts"] == "1700000000.000100"
    assert "PREPAID" in notice["text"]
    # cc mentions in the block payload
    blob = str(notice.get("blocks"))
    assert "<@U0AQ8P93Y5R>" in blob
    assert "<@U080759JM39>" in blob

    # Downstream steps are `skipped`, not phantom-success
    downstream = [
        s for s in r.steps
        if s.name in {"Collect Reply", "RTO Unfreeze API", "Generate Resolution Report"}
    ]
    assert downstream, "downstream steps should exist and be marked skipped"
    for s in downstream:
        assert s.status == "skipped", s.model_dump()

    # Report never claims the API ran
    report = build_resolution_report(r)
    assert "RTO API Executed" not in report
    assert "FAILED" in report


def test_prepaid_no_slack_when_source_is_demo(monkeypatch):
    """Admin dashboard simulations have no real thread → no Slack post."""
    resolver = resolver_engine.get("rto_unfreeze")

    async def _fake_trip(awb):  # noqa: ANN001
        return {
            "awb": awb, "trip_status": "IN_PROGRESS", "user_id": 1, "trip_id": 2,
            "payment_type": "PREPAID", "source": "Metabase",
        }

    slack_posts: list = []

    async def _capture_slack(**kwargs):  # noqa: ANN003
        slack_posts.append(kwargs)
        return {"ok": True}

    monkeypatch.setattr(
        "services.metabase_service.metabase_service.get_trip_details", _fake_trip
    )
    monkeypatch.setattr(slack_mod.slack_service, "post_message", _capture_slack)

    r = _make_resolution(source="demo")
    asyncio.get_event_loop().run_until_complete(resolver.resolve(r))
    assert r.status == "failed"
    assert slack_posts == []  # no thread to reply into


# --------------------------------------------------------------------------
# Metabase returning partial rows → clean failure, no crash
# --------------------------------------------------------------------------
def test_missing_trip_fields(monkeypatch):
    resolver = resolver_engine.get("rto_unfreeze")

    async def _fake_trip(awb):  # noqa: ANN001
        return {
            "awb": awb, "trip_status": "IN_PROGRESS",
            "user_id": None, "trip_id": None, "payment_type": None,
            "source": "Metabase",
        }

    monkeypatch.setattr(
        "services.metabase_service.metabase_service.get_trip_details", _fake_trip
    )

    r = _make_resolution()
    asyncio.get_event_loop().run_until_complete(resolver.resolve(r))
    assert r.status == "failed"
    trip_step = next(s for s in r.steps if s.name == "Fetch Trip Details")
    assert trip_step.status == "failed"
    assert "Missing" in (trip_step.detail or "")


# --------------------------------------------------------------------------
# Detector patterns for RTO
# --------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "RTO unfreeze required for AWB BZ2245119807",
    "Please unfreeze RTO for AWB BZN67512983",
    "Kindly unfreeze the RTO shipment. AWB: GS9981726354",
])
def test_rto_detector_positive(text):
    from detectors.issue_detector import detect
    m = detect(text)
    assert m is not None
    assert m.issue_type == "rto_unfreeze"
    assert m.confidence >= 0.8


def test_rto_detector_negative_no_awb():
    from detectors.issue_detector import detect
    m = detect("Please unfreeze RTO")  # no AWB in message
    assert m is None


def test_ofd_detector_regression():
    from detectors.issue_detector import detect
    m = detect("Shipment delivered but stuck in OFD. AWB: GS1782763693")
    assert m is not None
    assert m.issue_type == "delivered_but_stuck_in_ofd"
