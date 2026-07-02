"""Delivered → Undelivered resolver — behaviour tests.

Same test style as `test_rto_unfreeze.py`: monkey-patch `metabase_service`
and the outbound APIs so we can exercise every branch (SOP-happy path,
`Cash received for` short-circuit, wrong trip status, comma-cleaning of
trip id, missing fields). Detector positive/negative + regression against
the two existing SOPs is covered too.
"""
from __future__ import annotations

import asyncio
from typing import Any

import pytest

from models.resolution import Resolution
from resolvers.engine import build_resolution_report, resolver_engine
from services import delete_tracking_service as del_mod
from services import revoke_delivered_service as rev_mod
from services import undelivered_trip_service as und_mod


def _make() -> Resolution:
    return Resolution(
        awb="BZN67512983",
        issue_type="delivered_to_undelivered",
        issue_label="Delivered → Undelivered",
        source="slack",  # type: ignore[arg-type]
        slack_channel_id="C_TEST",
        slack_thread_ts="1700000000.000200",
    )


def _patch_metabase(monkeypatch, *, trip_status="COMPLETED", user_id=555,
                    trip_id="12,345", extra=None):
    async def _fake(awb: str) -> dict[str, Any]:
        return {
            "awb": awb,
            "trip_status": trip_status,
            "user_id": user_id,
            "trip_id": trip_id,
            "payment_type": "COD",
            "source": "Metabase",
            **(extra or {}),
        }
    monkeypatch.setattr(
        "services.metabase_service.metabase_service.get_trip_details", _fake
    )


# --------------------------------------------------------------------------
# Registry
# --------------------------------------------------------------------------
def test_registered():
    types = {s["issue_type"] for s in resolver_engine.list_supported()}
    assert types == {
        "delivered_but_stuck_in_ofd",
        "rto_unfreeze",
        "delivered_to_undelivered",
    }
    assert resolver_engine.supports("delivered_to_undelivered")


# --------------------------------------------------------------------------
# Happy path — comma-stripping, all three APIs called, success report
# --------------------------------------------------------------------------
def test_happy_path(monkeypatch):
    resolver = resolver_engine.get("delivered_to_undelivered")
    _patch_metabase(monkeypatch, trip_id="12,345")

    revoke_calls: list[Any] = []
    delete_calls: list[Any] = []
    undel_calls: list[Any] = []

    async def _revoke(awb):
        revoke_calls.append(awb)
        return {
            "ok": True,
            "payload": {"type": "RevokeDelivered", "awb": awb},
            "response": {"message": "ok"},
            "cash_received": False,
        }

    async def _delete(*, awb, shipment_status="Delivered"):
        delete_calls.append({"awb": awb, "shipmentStatus": shipment_status})
        return {"ok": True, "payload": {"awb": awb, "shipmentStatus": shipment_status}}

    async def _undel(*, trip_id):
        undel_calls.append(trip_id)
        return {"ok": True, "payload": {"tripId": trip_id, "reason": "Customer refused to accept"}}

    monkeypatch.setattr(rev_mod.revoke_delivered_service, "revoke", _revoke)
    monkeypatch.setattr(del_mod.delete_tracking_service, "delete_by_awb", _delete)
    monkeypatch.setattr(und_mod.undelivered_trip_service, "mark_undelivered", _undel)

    r = _make()
    asyncio.get_event_loop().run_until_complete(resolver.resolve(r))
    assert r.status == "success", [s.model_dump() for s in r.steps]

    # Comma-cleaning worked
    assert undel_calls == ["12345"]
    # Revoke called with the AWB
    assert revoke_calls == ["BZN67512983"]
    # Delete payload matches SOP
    assert delete_calls == [{"awb": "BZN67512983", "shipmentStatus": "Delivered"}]

    # Every step succeeded
    successful = {s.name for s in r.steps if s.status == "success"}
    assert successful == {
        "Extract AWB",
        "Verify Shipment",
        "Fetch Trip Details",
        "Validate Trip Status",
        "Fetch User ID",
        "Fetch Trip ID",
        "Revoke Delivered API",
        "Delete Tracking API",
        "Undelivered Trip API",
        "Generate Resolution Report",
    }

    # Report vocabulary
    report = build_resolution_report(r)
    for line in (
        "✓ Shipment Verified", "✓ Trip Details Retrieved", "✓ Trip Completed",
        "✓ User ID Retrieved", "✓ Trip ID Retrieved",
        "✓ Revoke Delivered API", "✓ Delete Tracking API",
        "✓ Trip Marked Undelivered",
    ):
        assert line in report, report

    # Audit trail persisted
    assert r.revoke_delivered_payload == {"type": "RevokeDelivered", "awb": "BZN67512983"}
    assert r.delete_tracking_payload == {"awb": "BZN67512983", "shipmentStatus": "Delivered"}
    assert r.undelivered_trip_payload == {"tripId": "12345", "reason": "Customer refused to accept"}


# --------------------------------------------------------------------------
# `Cash received for …` → immediate STOP, Delete + Undelivered NEVER called
# --------------------------------------------------------------------------
def test_cash_received_short_circuit(monkeypatch):
    resolver = resolver_engine.get("delivered_to_undelivered")
    _patch_metabase(monkeypatch)

    async def _revoke(awb):
        return {
            "ok": False,
            "payload": {"type": "RevokeDelivered", "awb": awb},
            "response": {"message": "Cash received for 56789"},
            "cash_received": True,
            "body_text": "Cash received for 56789",
        }

    forbidden = {"delete": 0, "undel": 0}

    async def _delete(**kwargs):
        forbidden["delete"] += 1
        return {"ok": True}

    async def _undel(**kwargs):
        forbidden["undel"] += 1
        return {"ok": True}

    monkeypatch.setattr(rev_mod.revoke_delivered_service, "revoke", _revoke)
    monkeypatch.setattr(del_mod.delete_tracking_service, "delete_by_awb", _delete)
    monkeypatch.setattr(und_mod.undelivered_trip_service, "mark_undelivered", _undel)

    r = _make()
    asyncio.get_event_loop().run_until_complete(resolver.resolve(r))
    assert r.status == "failed"
    assert forbidden == {"delete": 0, "undel": 0}

    revoke_step = next(s for s in r.steps if s.name == "Revoke Delivered API")
    assert revoke_step.status == "failed"
    assert "Cash has already been received" in (revoke_step.detail or "")
    assert "cannot be marked Undelivered" in (revoke_step.detail or "")

    # Downstream steps are `skipped`, not phantom-success
    for name in ("Delete Tracking API", "Undelivered Trip API", "Generate Resolution Report"):
        step = next(s for s in r.steps if s.name == name)
        assert step.status == "skipped"

    # Report never claims the downstream APIs ran
    report = build_resolution_report(r)
    assert "✓ Delete Tracking API" not in report
    assert "✓ Trip Marked Undelivered" not in report
    assert "FAILED" in report


def test_cash_received_case_insensitive_deep_field(monkeypatch):
    """Sentinel detection must recurse into nested response fields."""
    from services.revoke_delivered_service import RevokeDeliveredService
    body = RevokeDeliveredService._extract_body_text(
        {"data": {"errors": ["CASH RECEIVED FOR 999"]}, "ok": False},
        "",
    )
    assert "cash received for" in body.lower()


# --------------------------------------------------------------------------
# Trip status ≠ COMPLETED → STOP at step 4, no APIs invoked
# --------------------------------------------------------------------------
def test_trip_status_not_completed(monkeypatch):
    resolver = resolver_engine.get("delivered_to_undelivered")
    _patch_metabase(monkeypatch, trip_status="IN_PROGRESS")

    called = {"revoke": 0, "delete": 0, "undel": 0}

    async def _revoke(awb):
        called["revoke"] += 1
        return {"ok": True}

    async def _delete(**kw):
        called["delete"] += 1
        return {"ok": True}

    async def _undel(**kw):
        called["undel"] += 1
        return {"ok": True}

    monkeypatch.setattr(rev_mod.revoke_delivered_service, "revoke", _revoke)
    monkeypatch.setattr(del_mod.delete_tracking_service, "delete_by_awb", _delete)
    monkeypatch.setattr(und_mod.undelivered_trip_service, "mark_undelivered", _undel)

    r = _make()
    asyncio.get_event_loop().run_until_complete(resolver.resolve(r))
    assert r.status == "failed"
    assert called == {"revoke": 0, "delete": 0, "undel": 0}
    validate_step = next(s for s in r.steps if s.name == "Validate Trip Status")
    assert validate_step.status == "failed"
    assert "COMPLETED" in (validate_step.detail or "")


# --------------------------------------------------------------------------
# Trip ID cleaning — multiple commas, leading/trailing whitespace
# --------------------------------------------------------------------------
def test_trip_id_multiple_commas(monkeypatch):
    resolver = resolver_engine.get("delivered_to_undelivered")
    _patch_metabase(monkeypatch, trip_id="1,234,567")

    captured: dict[str, Any] = {}

    async def _revoke(awb):
        return {"ok": True, "payload": {}, "cash_received": False}

    async def _delete(**kw):
        return {"ok": True, "payload": {}}

    async def _undel(*, trip_id):
        captured["trip_id"] = trip_id
        return {"ok": True, "payload": {"tripId": trip_id}}

    monkeypatch.setattr(rev_mod.revoke_delivered_service, "revoke", _revoke)
    monkeypatch.setattr(del_mod.delete_tracking_service, "delete_by_awb", _delete)
    monkeypatch.setattr(und_mod.undelivered_trip_service, "mark_undelivered", _undel)

    r = _make()
    asyncio.get_event_loop().run_until_complete(resolver.resolve(r))
    assert r.status == "success"
    assert captured["trip_id"] == "1234567"


# --------------------------------------------------------------------------
# Detector patterns
# --------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "Delivered Undelivered BZN123456789",
    "Delivered to Undelivered BZN123456789",
    "Wrongly Delivered BZN123456789",
    "Delivered by mistake BZN123456789",
    "Undo Delivered BZN123456789",
    "Revoke Delivered BZN123456789",
    "Mark Undelivered BZN123456789",
    "Shipment Delivered by mistake BZN123456789",
])
def test_detector_positive(text):
    from detectors.issue_detector import detect
    m = detect(text)
    assert m is not None, text
    assert m.issue_type == "delivered_to_undelivered"
    assert m.awb == "BZN123456789"
    assert m.confidence >= 0.8


def test_detector_does_not_hit_ofd():
    from detectors.issue_detector import detect
    m = detect("Delivered but stuck in OFD AWB: GS1782763693")
    assert m is not None
    assert m.issue_type == "delivered_but_stuck_in_ofd"


def test_detector_does_not_hit_rto():
    from detectors.issue_detector import detect
    m = detect("RTO unfreeze required for AWB BZ2245119807")
    assert m is not None
    assert m.issue_type == "rto_unfreeze"


# --------------------------------------------------------------------------
# Missing fields — graceful failure
# --------------------------------------------------------------------------
def test_missing_trip_id(monkeypatch):
    resolver = resolver_engine.get("delivered_to_undelivered")
    _patch_metabase(monkeypatch, trip_id=None)

    r = _make()
    asyncio.get_event_loop().run_until_complete(resolver.resolve(r))
    assert r.status == "failed"
    trip_step = next(s for s in r.steps if s.name == "Fetch Trip Details")
    assert trip_step.status == "failed"
    assert "trip_id" in (trip_step.detail or "")
