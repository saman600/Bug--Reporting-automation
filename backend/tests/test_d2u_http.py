"""HTTP-level tests for the new delivered_to_undelivered SOP."""
from __future__ import annotations

import os
import pytest
import requests

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
ADMIN_EMAIL = "admin@opsflow.io"
ADMIN_PASSWORD = "opsflow123"


@pytest.fixture(scope="module")
def admin_token() -> str:
    r = requests.post(
        f"{BASE_URL}/api/admin/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
        timeout=15,
    )
    assert r.status_code == 200, r.text
    data = r.json()
    token = data.get("access_token") or data.get("token")
    assert token, f"no token in {data}"
    return token


@pytest.fixture(scope="module")
def auth_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


# ---------------------------------------------------------------- SOPs list
def test_admin_sops_supports_all_three(auth_headers):
    r = requests.get(f"{BASE_URL}/api/admin/sops", headers=auth_headers, timeout=15)
    assert r.status_code == 200, r.text
    payload = r.json()
    supported = payload.get("supported", [])
    types = {s.get("issue_type") for s in supported}
    assert {"delivered_but_stuck_in_ofd", "rto_unfreeze",
            "delivered_to_undelivered"}.issubset(types), types

    future = payload.get("future", [])
    future_keys = {s.get("key") if isinstance(s, dict) else s for s in future}
    for expected in ("cod", "inventory", "payments", "rider_issues"):
        assert expected in future_keys, (expected, future_keys)


# ---------------------------------------------------------- system status
def test_system_status_has_new_services(auth_headers):
    r = requests.get(f"{BASE_URL}/api/admin/system-status",
                     headers=auth_headers, timeout=15)
    assert r.status_code == 200, r.text
    data = r.json()
    services = data.get("services") or []
    assert isinstance(services, list), services
    keys = {s.get("key") for s in services}
    for k in ("slack", "metabase", "delete_tracking", "update_tracking",
              "rto_unfreeze", "revoke_delivered", "undelivered_trip"):
        assert k in keys, (k, keys)
    by_key = {s["key"]: s for s in services}
    for k in ("revoke_delivered", "undelivered_trip"):
        assert by_key[k].get("status") == "demo", by_key[k]


# ------------------------------------------------------------ D2U detect
D2U_PHRASES = [
    "Delivered Undelivered BZN123456789",
    "Delivered to Undelivered BZN123456789",
    "Wrongly Delivered BZN123456789",
    "Delivered by mistake BZN123456789",
    "Undo Delivered BZN123456789",
    "Revoke Delivered BZN123456789",
    "Mark Undelivered BZN123456789",
    "Shipment Delivered by mistake BZN123456789",
]


@pytest.mark.parametrize("text", D2U_PHRASES)
def test_detect_d2u(text, auth_headers):
    r = requests.post(f"{BASE_URL}/api/demo/detect",
                      json={"text": text}, headers=auth_headers, timeout=15)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data.get("issue_type") == "delivered_to_undelivered", data
    assert data.get("awb") == "BZN123456789", data
    assert data.get("matched") is True


def test_detect_ofd_regression(auth_headers):
    r = requests.post(f"{BASE_URL}/api/demo/detect",
                      json={"text": "Delivered but stuck in OFD. AWB: GS1782763693"},
                      headers=auth_headers, timeout=15)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data.get("issue_type") == "delivered_but_stuck_in_ofd", data
    assert data.get("awb") == "GS1782763693", data


def test_detect_rto_regression(auth_headers):
    r = requests.post(f"{BASE_URL}/api/demo/detect",
                      json={"text": "RTO unfreeze required for AWB BZ2245119807"},
                      headers=auth_headers, timeout=15)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data.get("issue_type") == "rto_unfreeze", data
    assert data.get("awb") == "BZ2245119807", data


# --------------------------------------------------- URL verification handshake
def test_slack_url_verification():
    r = requests.post(f"{BASE_URL}/api/slack/events",
                      json={"type": "url_verification", "challenge": "x"},
                      timeout=15)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data.get("challenge") == "x", data
