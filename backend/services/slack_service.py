"""SlackService - thin wrapper around slack_sdk WebClient.

Design goals:
- **Correct SSL trust**: slack_sdk uses stdlib urllib, which falls back to the
  OS trust store. On macOS python.org installs that store is often empty
  (`Install Certificates.command` was never run). We inject an SSLContext
  backed by certifi's bundle so behaviour matches `requests` / `httpx`.
  SSL verification is fully enforced (CERT_REQUIRED, check_hostname=True).
- **Non-blocking optional lookups**: user & channel enrichments are
  best-effort. Any failure (SSL, network, rate limit, Slack outage) MUST
  return None and never abort the resolver pipeline.
- **Async-safe** wrappers around the SDK's blocking calls.
- Graceful 'mock mode' when the bot token is missing.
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
    """SSLContext backed by certifi's Mozilla-curated CA bundle.

    Enforces full verification: check_hostname=True, verify_mode=CERT_REQUIRED
    (both are the defaults of `ssl.create_default_context`).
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
            self._ssl_ctx = _build_ssl_context()
            self.client = WebClient(token=self.bot_token, ssl=self._ssl_ctx)
            self.is_configured = True
            logger.info(
                f"[SLACK] configured with bot token (SSL via certifi {certifi.where()})"
            )
            # Startup SSL self-test: runs the exact same code path used by
            # users_info / chat_postMessage, so failure is caught before
            # the first Slack event is processed. Non-fatal — we only log.
            self._selftest()
        else:
            self._ssl_ctx = None
            self.client = None
            self.is_configured = False
            logger.warning("[SLACK] bot token missing — running in MOCK mode")

    # ---------- signature verification ----------
    def verify_signature(self, timestamp: str, body: str, signature: str) -> bool:
        if not self.signing_secret:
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
            logger.error(f"[SLACK] post failed (Slack API): {e}")
            return None
        except Exception as e:  # noqa: BLE001 — never let Slack take down the pipeline
            logger.error(f"[SLACK] post failed (transport/SSL): {e!r}", exc_info=True)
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
            logger.error(f"[SLACK] update failed (Slack API): {e}")
            return False
        except Exception as e:  # noqa: BLE001
            logger.error(f"[SLACK] update failed (transport/SSL): {e!r}", exc_info=True)
            return False

    # ---------- lookups (OPTIONAL — must never break the pipeline) ----------
    async def get_user_info(self, user_id: str) -> Optional[dict]:
        """Best-effort user lookup. Returns None on ANY failure so the
        detector → resolver → MCP → Slack-reply chain keeps running.
        """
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
            logger.warning(f"[SLACK] users_info soft-fail (Slack API) user={user_id}: {e}")
            return None
        except Exception as e:  # noqa: BLE001 — SSL / network / anything else
            logger.warning(
                f"[SLACK] users_info soft-fail (transport) user={user_id}: {e!r} "
                f"— pipeline will continue without user profile"
            )
            return None

    async def get_channel_info(self, channel_id: str) -> Optional[dict]:
        """Best-effort channel lookup. Returns None on ANY failure."""
        if not self.is_configured:
            return {"id": channel_id, "name": self.bug_channel}
        try:
            resp = await self._run_blocking(self.client.conversations_info, channel=channel_id)
            c = resp["channel"]
            return {"id": c["id"], "name": c["name"]}
        except SlackApiError as e:
            logger.warning(f"[SLACK] channel_info soft-fail (Slack API) channel={channel_id}: {e}")
            return None
        except Exception as e:  # noqa: BLE001
            logger.warning(
                f"[SLACK] channel_info soft-fail (transport) channel={channel_id}: {e!r} "
                f"— pipeline will continue without channel name"
            )
            return None

    # ---------- startup self-test ----------
    def _selftest(self) -> None:
        """Run auth.test synchronously at boot to surface SSL/token problems
        before the first Slack event arrives. Never raises."""
        try:
            resp = self.client.auth_test()
            if resp.get("ok"):
                logger.info(
                    f"[SLACK] SSL + auth OK — bot={resp.get('user')} team={resp.get('team')}"
                )
            else:
                logger.warning(f"[SLACK] auth_test returned not-ok: {resp.data}")
        except ssl.SSLError as e:
            logger.error(
                f"[SLACK] SSL self-test FAILED: {e!r}. "
                "Certifi context is in place but the bundle appears invalid — "
                "run `pip install -U certifi` in the active venv."
            )
        except SlackApiError as e:
            logger.error(f"[SLACK] auth_test rejected by Slack: {e}")
        except Exception as e:  # noqa: BLE001
            logger.error(f"[SLACK] auth_test transport failure: {e!r}")


slack_service = SlackService()
