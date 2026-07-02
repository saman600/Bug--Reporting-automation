"""HTTP-level regression tests for RTO Unfreeze + OFD regression.

Runs against the public URL from REACT_APP_BACKEND_URL. Focuses on
* /api/admin/login → JWT
* /api/admin/sops   → both SOPs listed
* /api/admin/system-status → rto_unfreeze service present
* /api/demo/detect  → RTO positives + OFD regression
* /api/demo/simulate → step names/order + downstream `skipped` shape
* /api/slack/events url_verification handshake
"""
from __future__ import annotations

import os

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL")
if not BASE_URL:
    # Fallback: read from frontend/.env in-repo to keep tests runnable in CI
    _envfile = "/app/frontend/.env"
    if os.path.exists(_envfile):
        with open(_envfile, "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("REACT_APP_BACKEND_URL="):
                    BASE_URL = line.split("=", 1)[1].strip()
                    break
assert BASE_URL, "REACT_APP_BACKEND_URL not configured"
BASE_URL = BASE_URL.rstrip("/")

ADMIN_EMAIL = "admin@opsflow.io"
ADMIN_PASSWORD = "opsflow123"


@pytest.fixture(scope="module")
def admin_token() -> str:
    r = requests.post(
        f"{BASE_URL}/api/admin/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
        timeout=15,
    )
    assert r.status_code == 200, f"admin login failed: {r.status_code} {r.text}"
    data = r.json()
    assert "access_token" in data, data
    return data["access_token"]


@pytest.fixture(scope="module")
def auth_headers(admin_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {admin_token}"}


# ---------------- Admin: login ----------------
def test_admin_login_returns_token():
    r = requests.post(
        f"{BASE_URL}/api/admin/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
        timeout=15,
    )
    assert r.status_code == 200
    data = r.json()
    assert isinstance(data.get("access_token"), str) and data["access_token"]


# ---------------- Admin: SOPs list ----------------
def test_admin_sops_lists_both_supported(auth_headers):
    r = requests.get(f"{BASE_URL}/api/admin/sops", headers=auth_headers, timeout=15)
    assert r.status_code == 200, r.text
    body = r.json()
    assert "supported" in body and "future" in body, body
    sup_types = {s.get("issue_type") for s in body["supported"]}
    assert "delivered_but_stuck_in_ofd" in sup_types, sup_types
    assert "rto_unfreeze" in sup_types, sup_types
    # future entries use `key` (see admin_routes.list_sops)
    future_keys = {s.get("key") for s in body["future"]}
    for expected in ("cod", "inventory", "payments", "rider_issues"):
        assert expected in future_keys, f"missing '{expected}' in future: {future_keys}"


# ---------------- Admin: system-status ----------------
def test_admin_system_status_has_rto_service(auth_headers):
    r = requests.get(
        f"{BASE_URL}/api/admin/system-status", headers=auth_headers, timeout=15
    )
    assert r.status_code == 200, r.text
    body = r.json()
    services = body.get("services") or []
    assert services, f"no services in response: {body}"
    rto = next((s for s in services if s.get("key") == "rto_unfreeze"
                or s.get("name") == "rto_unfreeze"
                or s.get("id") == "rto_unfreeze"), None)
    assert rto is not None, f"rto_unfreeze not found in services: {services}"
    assert rto.get("status") == "demo", rto
    assert rto.get("label") == "RTO Unfreeze API", rto


# ---------------- Detector: RTO positives ----------------
@pytest.mark.parametrize(
    "text, expected_awb",
    [
        ("RTO unfreeze required for AWB BZ2245119807", "BZ2245119807"),
        ("Please unfreeze RTO for AWB BZN67512983", "BZN67512983"),
    ],
)
def test_demo_detect_rto_positive(text: str, expected_awb: str, auth_headers):
    r = requests.post(
        f"{BASE_URL}/api/demo/detect", json={"text": text}, headers=auth_headers, timeout=15
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body.get("matched") is True, body
    assert body.get("issue_type") == "rto_unfreeze", body
    assert body.get("awb") == expected_awb, body
    conf = body.get("confidence")
    assert isinstance(conf, (int, float)) and conf >= 0.9, body


# ---------------- Detector: OFD regression ----------------
def test_demo_detect_ofd_regression(auth_headers):
    r = requests.post(
        f"{BASE_URL}/api/demo/detect",
        json={"text": "AWB: GS1782763693 — Shipment delivered but stuck in OFD."},
        headers=auth_headers,
        timeout=15,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body.get("matched") is True, body
    assert body.get("issue_type") == "delivered_but_stuck_in_ofd", body
    assert body.get("awb") == "GS1782763693", body


# ---------------- Simulate: RTO step shape (demo mode, no MCP) ----------------
def test_demo_simulate_rto_step_names_and_skipped_downstream(auth_headers):
    r = requests.post(
        f"{BASE_URL}/api/demo/simulate",
        json={"text": "RTO unfreeze required for AWB BZ2245119807"},
        headers=auth_headers,
        timeout=60,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    resolution = body.get("resolution") or body
    assert resolution.get("issue_type") == "rto_unfreeze", resolution

    step_names = [s["name"] for s in resolution.get("steps", [])]
    expected_order = [
        "Extract AWB",
        "Verify Shipment",
        "Fetch Trip Details",
        "Validate Payment Type",
        "Collect Reply",
        "RTO Unfreeze API",
        "Generate Resolution Report",
    ]
    assert step_names == expected_order, step_names

    steps_by_name = {s["name"]: s for s in resolution["steps"]}
    # In demo mode MCP is not configured → Fetch Trip Details must fail
    assert steps_by_name["Fetch Trip Details"]["status"] == "failed", steps_by_name[
        "Fetch Trip Details"
    ]

    # Downstream must be skipped (never phantom-✓)
    for downstream in [
        "Validate Payment Type",
        "Collect Reply",
        "RTO Unfreeze API",
        "Generate Resolution Report",
    ]:
        st = steps_by_name[downstream]["status"]
        assert st == "skipped", f"{downstream} status={st}"

    # Report is generic — must not contain OFD-only phrasing
    report_text = resolution.get("report_text") or ""
    for banned in (
        "Update Payload Composed",
        "Shipment Tracking Updated",
        "Trip Completed",
        "User ID Retrieved",
    ):
        assert banned not in report_text, f"OFD-only phrase '{banned}' leaked into RTO report"


# ---------------- Simulate: OFD does not include RTO-only wording ----------------
def test_demo_simulate_ofd_report_no_rto_wording(auth_headers):
    r = requests.post(
        f"{BASE_URL}/api/demo/simulate",
        json={"text": "AWB: GS1782763693 — Shipment delivered but stuck in OFD."},
        headers=auth_headers,
        timeout=60,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    resolution = body.get("resolution") or body
    assert resolution.get("issue_type") == "delivered_but_stuck_in_ofd", resolution
    report_text = resolution.get("report_text") or ""
    for banned in ("RTO API Executed", "Payment Type Verified", "RTO Unfreeze Payload Composed"):
        assert banned not in report_text, f"RTO-only phrase '{banned}' leaked into OFD report"


# ---------------- Slack URL verification handshake ----------------
def test_slack_url_verification_handshake():
    r = requests.post(
        f"{BASE_URL}/api/slack/events",
        json={"type": "url_verification", "challenge": "x"},
        timeout=15,
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"challenge": "x"}, r.text
