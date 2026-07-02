"""OpsFlow Assistant — End-to-End API tests.

Covers: auth, system status, sops, stats, demo detect/simulate, resolutions
persistence, and Slack URL verification handshake.
"""
import os
import json
import time
import uuid

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
# Fallback to frontend/.env if env var not exported
if not BASE_URL:
    try:
        with open("/app/frontend/.env") as f:
            for line in f:
                if line.startswith("REACT_APP_BACKEND_URL"):
                    BASE_URL = line.split("=", 1)[1].strip().strip('"').rstrip("/")
                    break
    except FileNotFoundError:
        pass

ADMIN_EMAIL = "admin@opsflow.io"
ADMIN_PASSWORD = "opsflow123"

SIMULATE_TEXT = (
    "Hi team, shipment delivered but stuck in OFD. "
    "Please check AWB GS1782763693 urgently."
)


# ---------------- Fixtures ----------------
@pytest.fixture(scope="session")
def api():
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    return s


@pytest.fixture(scope="session")
def token(api):
    r = api.post(
        f"{BASE_URL}/api/admin/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
        timeout=15,
    )
    if r.status_code != 200:
        pytest.skip(f"Admin login failed ({r.status_code}): {r.text}")
    return r.json()["access_token"]


@pytest.fixture(scope="session")
def auth_headers(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


# ---------------- Health ----------------
class TestHealth:
    def test_root(self, api):
        r = api.get(f"{BASE_URL}/api/", timeout=10)
        assert r.status_code == 200
        body = r.json()
        assert body.get("service") == "OpsFlow Assistant"
        assert body.get("demo_mode") is True

    def test_health(self, api):
        r = api.get(f"{BASE_URL}/api/health", timeout=10)
        assert r.status_code == 200
        assert r.json().get("status") == "healthy"


# ---------------- Auth ----------------
class TestAuth:
    def test_login_success(self, api):
        r = api.post(
            f"{BASE_URL}/api/admin/login",
            json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
            timeout=15,
        )
        assert r.status_code == 200, r.text
        data = r.json()
        assert "access_token" in data and isinstance(data["access_token"], str)
        assert data.get("token_type") == "bearer"
        assert data["user"]["email"] == ADMIN_EMAIL

    def test_login_invalid(self, api):
        r = api.post(
            f"{BASE_URL}/api/admin/login",
            json={"email": ADMIN_EMAIL, "password": "wrong-password"},
            timeout=15,
        )
        assert r.status_code == 401

    def test_protected_requires_token(self, api):
        r = api.get(f"{BASE_URL}/api/admin/system-status", timeout=10)
        assert r.status_code in (401, 403)

    def test_me_with_token(self, api, auth_headers):
        r = api.get(f"{BASE_URL}/api/admin/me", headers=auth_headers, timeout=10)
        assert r.status_code == 200
        assert r.json().get("email") == ADMIN_EMAIL


# ---------------- System Status / SOPs ----------------
class TestSystemAndSops:
    def test_system_status(self, api, auth_headers):
        r = api.get(
            f"{BASE_URL}/api/admin/system-status", headers=auth_headers, timeout=10
        )
        assert r.status_code == 200
        body = r.json()
        assert body.get("demo_mode") is True
        services = body.get("services") or []
        keys = {s["key"] for s in services}
        assert keys == {"slack", "metabase", "delete_tracking", "update_tracking"}
        for s in services:
            assert s["status"] == "demo"

    def test_sops(self, api, auth_headers):
        r = api.get(f"{BASE_URL}/api/admin/sops", headers=auth_headers, timeout=10)
        assert r.status_code == 200
        body = r.json()
        supported = body.get("supported") or []
        types = [s.get("issue_type") for s in supported]
        assert "delivered_but_stuck_in_ofd" in types
        future_keys = {f.get("key") for f in (body.get("future") or [])}
        assert {"cod", "inventory", "payments", "rider_issues"}.issubset(future_keys)


# ---------------- Detector ----------------
class TestDetect:
    def test_detect_matches(self, api, auth_headers):
        r = api.post(
            f"{BASE_URL}/api/demo/detect",
            headers=auth_headers,
            json={"text": SIMULATE_TEXT},
            timeout=10,
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body.get("matched") is True
        assert body.get("awb") == "GS1782763693"
        assert body.get("issue_type") == "delivered_but_stuck_in_ofd"
        assert body.get("confidence", 0) >= 0.9

    def test_detect_no_match(self, api, auth_headers):
        r = api.post(
            f"{BASE_URL}/api/demo/detect",
            headers=auth_headers,
            json={"text": "Hello, how are you?"},
            timeout=10,
        )
        assert r.status_code == 200
        assert r.json().get("matched") is False


# ---------------- Simulate (E2E) ----------------
class TestSimulate:
    @pytest.fixture(scope="class")
    def simulated(self, auth_headers):
        s = requests.Session()
        r = s.post(
            f"{BASE_URL}/api/demo/simulate",
            headers=auth_headers,
            json={"text": SIMULATE_TEXT},
            timeout=60,
        )
        assert r.status_code == 200, r.text
        return r.json()

    def test_status_and_steps(self, simulated):
        assert simulated.get("status") == "success"
        steps = simulated.get("steps") or []
        names = [s.get("name") for s in steps]
        expected = [
            "Extract AWB",
            "Verify Shipment",
            "Fetch Trip Details",
            "Validate Trip Status",
            "Remove Duplicate Delivered Tracking",
            "Update Tracking",
        ]
        assert names == expected, f"Got steps: {names}"
        for st in steps:
            assert st.get("status") == "success", st

    def test_trip_details(self, simulated):
        trip = simulated.get("trip_details") or {}
        assert (trip.get("trip_status") or "").upper() == "COMPLETED"
        assert int(trip.get("user_id")) == 411

    def test_update_tracking_payload(self, simulated):
        p = simulated.get("update_tracking_payload") or {}
        assert p.get("awb") == "GS1782763693"
        assert p.get("location") == "Bangalore"
        assert int(p.get("userId")) == 411
        assert int(p.get("shipperId")) == 301
        assert p.get("remark") == ""
        assert p.get("shipmentStatus") == "Delivered"
        assert "updateTime" in p and isinstance(p["updateTime"], str)

    def test_report_text(self, simulated):
        report = simulated.get("report_text") or ""
        assert "SUCCESS" in report
        assert "GS1782763693" in report

    def test_resolution_in_recent(self, api, auth_headers, simulated):
        r = api.get(
            f"{BASE_URL}/api/admin/resolutions",
            headers=auth_headers,
            timeout=10,
        )
        assert r.status_code == 200
        rows = r.json()
        assert isinstance(rows, list) and len(rows) >= 1
        ids = [row.get("id") for row in rows]
        assert simulated.get("id") in ids

    def test_stats_reflect_resolution(self, api, auth_headers, simulated):
        r = api.get(f"{BASE_URL}/api/admin/stats", headers=auth_headers, timeout=10)
        assert r.status_code == 200
        s = r.json()
        assert s.get("total", 0) >= 1
        assert s.get("success", 0) >= 1


# ---------------- Slack ----------------
class TestSlack:
    def test_url_verification(self, api):
        challenge = f"chal-{uuid.uuid4()}"
        r = api.post(
            f"{BASE_URL}/api/slack/events",
            json={"type": "url_verification", "challenge": challenge},
            timeout=10,
        )
        assert r.status_code == 200, r.text
        assert r.json().get("challenge") == challenge

    def test_event_callback_ignored_when_no_text(self, api):
        # Event without AWB / keyword should be accepted but not crash
        r = api.post(
            f"{BASE_URL}/api/slack/events",
            json={
                "type": "event_callback",
                "event_id": f"evt-{uuid.uuid4()}",
                "event": {"type": "message", "text": "hi", "channel": "C", "ts": "1.0"},
            },
            timeout=10,
        )
        assert r.status_code == 200
        assert r.json().get("status") in ("ok", "ignored")
