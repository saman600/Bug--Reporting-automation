"""SlackService - thin wrapper around slack_sdk WebClient.

Mirrors the engineering patterns from the reference project:
- Signature verification for HTTP events.
- Async-safe wrappers around blocking SDK calls.
- Graceful 'mock mode' when token is missing — every method still resolves
  with a believable payload so the rest of the system never breaks.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import ssl
import time
from typing import Any, Optional

import certifi
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from config import get_settings

logger = logging.getLogger(__name__)


def _build_ssl_context() -> ssl.SSLContext:
    """Return an SSLContext backed by certifi's CA bundle.

    slack_sdk's WebClient uses Python's stdlib http.client, which — unlike
    `requests` / `httpx` — falls back to the OS trust store. On many
    developer machines (notably python.org macOS installs where
    `Install Certificates.command` was never run) that trust store is
    empty, causing CERTIFICATE_VERIFY_FAILED even though `requests` works
    fine from the same interpreter. Passing an explicit certifi-backed
    context makes the SDK behave like requests/httpx.
    """
    return ssl.create_default_context(cafile=certifi.where())


class SlackService:
    def __init__(self) -> None:
        s = get_settings()
        self.bot_token = s.slack_bot_token
        self.signing_secret = s.slack_signing_secret
        self.bug_channel = s.slack_bug_channel
        self.bug_channel_id = s.slack_bug_channel_id

        if self.bot_token:
            self.client = WebClient(token=self.bot_token, ssl=_build_ssl_context())
            self.is_configured = True
            logger.info(
                f"[SLACK] configured with bot token (SSL via certifi {certifi.where()})"
            )
        else:
            self.client = None
            self.is_configured = False
            logger.warning("[SLACK] bot token missing — running in MOCK mode")

    # ---------- signature verification ----------
    def verify_signature(self, timestamp: str, body: str, signature: str) -> bool:
        if not self.signing_secret:
            # If no signing secret configured, we cannot verify — accept in demo.
            logger.warning("[SLACK] no signing secret — skipping verify (demo)")
            return True
        try:
            ts_int = int(timestamp)
        except (TypeError, ValueError):
            return False
        if abs(time.time() - ts_int) > 60 * 5:
            return False
        basestring = f"v0:{timestamp}:{body}".encode()
        expected = "v0=" + hmac.new(
            self.signing_secret.encode(), basestring, hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(expected, signature)

    # ---------- async wrapper ----------
    async def _run_blocking(self, fn, *args, **kwargs):
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, lambda: fn(*args, **kwargs))

    # ---------- posting ----------
    async def post_message(
        self,
        channel_id: str,
        text: str,
        thread_ts: Optional[str] = None,
        blocks: Optional[list[dict[str, Any]]] = None,
    ) -> Optional[dict]:
        if not self.is_configured:
            logger.info(
                f"[SLACK][MOCK] post channel={channel_id} thread={thread_ts} text_len={len(text)}"
            )
            return {"ok": True, "ts": str(time.time()), "channel": channel_id, "mock": True}
        try:
            resp = await self._run_blocking(
                self.client.chat_postMessage,
                channel=channel_id,
                text=text,
                thread_ts=thread_ts,
                blocks=blocks,
            )
            return resp.data if hasattr(resp, "data") else dict(resp)
        except SlackApiError as e:
            logger.error(f"[SLACK] post failed: {e}", exc_info=True)
            return None

    async def update_message(
        self,
        channel_id: str,
        ts: str,
        text: str,
        blocks: Optional[list[dict[str, Any]]] = None,
    ) -> bool:
        if not self.is_configured:
            logger.info(f"[SLACK][MOCK] update channel={channel_id} ts={ts}")
            return True
        try:
            await self._run_blocking(
                self.client.chat_update,
                channel=channel_id,
                ts=ts,
                text=text,
                blocks=blocks,
            )
            return True
        except SlackApiError as e:
            logger.error(f"[SLACK] update failed: {e}", exc_info=True)
            return False

    # ---------- lookups ----------
    async def get_user_info(self, user_id: str) -> Optional[dict]:
        if not self.is_configured:
            return {"id": user_id, "name": "mock_user", "real_name": "Ops User"}
        try:
            resp = await self._run_blocking(self.client.users_info, user=user_id)
            u = resp["user"]
            return {
                "id": u["id"],
                "name": u.get("name"),
                "real_name": u.get("real_name") or u.get("name"),
                "email": u.get("profile", {}).get("email", ""),
            }
        except SlackApiError as e:
            logger.error(f"[SLACK] users_info failed: {e}", exc_info=True)
            return None

    async def get_channel_info(self, channel_id: str) -> Optional[dict]:
        if not self.is_configured:
            return {"id": channel_id, "name": self.bug_channel}
        try:
            resp = await self._run_blocking(self.client.conversations_info, channel=channel_id)
            c = resp["channel"]
            return {"id": c["id"], "name": c["name"]}
        except SlackApiError as e:
            logger.error(f"[SLACK] conversations_info failed: {e}", exc_info=True)
            return None


slack_service = SlackService()
