"""Reusable MCP (Model Context Protocol) client.

Transport: Streamable HTTP (spec 2025-03-26 / 2025-06-18).
Auth:      OAuth 2.1 bearer token — auto-refresh via refresh_token grant.

Responsibilities (per project brief):
- connect to MCP server
- manage MCP session (Mcp-Session-Id)
- discover tools (dynamic — nothing hardcoded)
- invoke tools
- return JSON responses
- handle connection failures / timeouts / retries
- refresh access token when it expires (401)

NO business logic lives here. Domain code (e.g. MetabaseService) composes
this client and interprets the tool responses.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any, Optional

import httpx

logger = logging.getLogger(__name__)


class MCPError(RuntimeError):
    """Raised when the MCP server returns an error or is unreachable."""


class MCPClient:
    """Async MCP client over Streamable HTTP with SSE responses."""

    def __init__(
        self,
        server_url: str,
        *,
        access_token: Optional[str] = None,
        refresh_token: Optional[str] = None,
        client_id: Optional[str] = None,
        token_url: Optional[str] = None,
        resource: Optional[str] = None,
        protocol_version: str = "2025-03-26",
        client_name: str = "opsflow-assistant",
        client_version: str = "1.0",
        timeout: float = 30.0,
        max_retries: int = 2,
    ) -> None:
        if not server_url:
            raise ValueError("MCPClient: server_url is required")
        self.server_url = server_url
        self._access_token = access_token
        self._refresh_token = refresh_token
        self._client_id = client_id
        self._token_url = token_url
        self._resource = resource or server_url
        self._protocol_version = protocol_version
        self._client_info = {"name": client_name, "version": client_version}
        self._timeout = timeout
        self._max_retries = max_retries

        self._session_id: Optional[str] = None
        self._initialized = False
        self._tools_cache: Optional[list[dict[str, Any]]] = None
        self._lock = asyncio.Lock()

        self._http = httpx.AsyncClient(timeout=timeout, follow_redirects=True)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    async def ensure_ready(self) -> None:
        """Initialize session + notifications/initialized if not yet done."""
        async with self._lock:
            if self._initialized:
                return
            await self._initialize()
            await self._send_notification("notifications/initialized")
            self._initialized = True

    async def list_tools(self, *, refresh: bool = False) -> list[dict[str, Any]]:
        """Return the list of tool descriptors exposed by the MCP server."""
        await self.ensure_ready()
        if self._tools_cache is not None and not refresh:
            return self._tools_cache
        result = await self._request("tools/list", {})
        tools = result.get("tools", [])
        self._tools_cache = tools
        logger.info(f"[MCP] discovered {len(tools)} tools: {[t.get('name') for t in tools]}")
        return tools

    async def has_tool(self, name: str) -> bool:
        tools = await self.list_tools()
        return any(t.get("name") == name for t in tools)

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Invoke a tool by name. Returns the parsed structured output.

        The MCP `tools/call` result envelope is normalized so callers get the
        useful payload directly:
        - if `structuredContent` is present → return it as-is (dict)
        - else concatenate text blocks from `content` and try JSON-decoding
        - else return the raw result dict
        """
        await self.ensure_ready()
        raw = await self._request("tools/call", {"name": name, "arguments": arguments})

        if raw.get("isError"):
            text = _extract_text(raw.get("content"))
            raise MCPError(f"MCP tool {name!r} returned error: {text or raw}")

        structured = raw.get("structuredContent")
        if isinstance(structured, dict):
            return structured

        text = _extract_text(raw.get("content"))
        if text:
            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict):
                    return parsed
                return {"data": parsed}
            except json.JSONDecodeError:
                return {"text": text}

        return raw

    async def aclose(self) -> None:
        try:
            await self._http.aclose()
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------
    # Internal — MCP protocol
    # ------------------------------------------------------------------
    async def _initialize(self) -> None:
        result = await self._request(
            "initialize",
            {
                "protocolVersion": self._protocol_version,
                "capabilities": {"tools": {}},
                "clientInfo": self._client_info,
            },
            expect_session_header=True,
        )
        server_info = result.get("serverInfo", {})
        logger.info(
            f"[MCP] initialized session={self._session_id} "
            f"server={server_info.get('name')} v={server_info.get('version')}"
        )

    async def _send_notification(self, method: str) -> None:
        """Fire-and-forget JSON-RPC notification (no `id`, no response body)."""
        headers = self._headers()
        payload = {"jsonrpc": "2.0", "method": method}
        try:
            await self._http.post(self.server_url, headers=headers, json=payload)
        except httpx.HTTPError as e:
            logger.warning(f"[MCP] notification {method} failed: {e}")

    async def _request(
        self,
        method: str,
        params: dict[str, Any],
        *,
        expect_session_header: bool = False,
        _retried_auth: bool = False,
    ) -> dict[str, Any]:
        """Send a JSON-RPC request. Handles auth refresh + transient retries."""
        payload = {
            "jsonrpc": "2.0",
            "id": _next_id(),
            "method": method,
            "params": params,
        }
        headers = self._headers()

        last_exc: Optional[Exception] = None
        for attempt in range(self._max_retries + 1):
            try:
                resp = await self._http.post(self.server_url, headers=headers, json=payload)

                # Auth expired → refresh once, then retry
                if resp.status_code == 401 and not _retried_auth:
                    logger.info("[MCP] 401 received — refreshing access token")
                    refreshed = await self._refresh_access_token()
                    if refreshed:
                        return await self._request(
                            method, params,
                            expect_session_header=expect_session_header,
                            _retried_auth=True,
                        )
                    raise MCPError(
                        f"MCP auth failed (401) and token refresh unavailable: {resp.text[:200]}"
                    )

                # Session expired / server restarted → re-initialize once
                if resp.status_code == 404 and self._session_id and method != "initialize":
                    logger.info("[MCP] 404 — session lost, re-initializing")
                    self._session_id = None
                    self._initialized = False
                    await self.ensure_ready()
                    headers = self._headers()
                    continue

                if resp.status_code >= 500:
                    raise MCPError(f"MCP server {resp.status_code}: {resp.text[:200]}")

                if resp.status_code >= 400:
                    raise MCPError(f"MCP HTTP {resp.status_code}: {resp.text[:500]}")

                if expect_session_header:
                    sid = resp.headers.get("mcp-session-id") or resp.headers.get("Mcp-Session-Id")
                    if sid:
                        self._session_id = sid

                result = _parse_response(resp)
                if "error" in result:
                    err = result["error"]
                    raise MCPError(f"MCP error {err.get('code')}: {err.get('message')}")
                return result.get("result", {})

            except (httpx.TimeoutException, httpx.NetworkError) as e:
                last_exc = e
                if attempt < self._max_retries:
                    backoff = 0.5 * (2 ** attempt)
                    logger.warning(f"[MCP] transient error ({e}); retrying in {backoff:.1f}s")
                    await asyncio.sleep(backoff)
                    continue
                raise MCPError(f"MCP transport error: {e}") from e

        if last_exc:
            raise MCPError(f"MCP transport failed: {last_exc}") from last_exc
        raise MCPError("MCP request failed (unknown)")

    def _headers(self) -> dict[str, str]:
        h = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": self._protocol_version,
        }
        if self._access_token:
            h["Authorization"] = f"Bearer {self._access_token}"
        if self._session_id:
            h["Mcp-Session-Id"] = self._session_id
        return h

    # ------------------------------------------------------------------
    # OAuth
    # ------------------------------------------------------------------
    async def _refresh_access_token(self) -> bool:
        if not (self._refresh_token and self._client_id and self._token_url):
            logger.warning("[MCP] cannot refresh — refresh_token/client_id/token_url missing")
            return False
        try:
            resp = await self._http.post(
                self._token_url,
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": self._refresh_token,
                    "client_id": self._client_id,
                    "resource": self._resource,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            resp.raise_for_status()
            body = resp.json()
            self._access_token = body["access_token"]
            if "refresh_token" in body:
                self._refresh_token = body["refresh_token"]
            _persist_tokens(self._access_token, self._refresh_token)
            logger.info("[MCP] access token refreshed")
            return True
        except Exception as e:  # noqa: BLE001
            logger.error(f"[MCP] token refresh failed: {e}")
            return False


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------
_id_counter = 0


def _next_id() -> int:
    global _id_counter
    _id_counter += 1
    return _id_counter


def _parse_response(resp: httpx.Response) -> dict[str, Any]:
    """Parse either application/json or text/event-stream MCP response."""
    ctype = resp.headers.get("content-type", "")
    body = resp.text
    if "text/event-stream" in ctype:
        # Extract the last `data:` line (a single JSON-RPC message)
        data_lines: list[str] = []
        for line in body.splitlines():
            if line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if not data_lines:
            raise MCPError(f"Empty SSE stream: {body[:200]!r}")
        # If multiple messages, prefer the one carrying an `id` (response over notifications)
        for chunk in reversed(data_lines):
            try:
                obj = json.loads(chunk)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict) and ("result" in obj or "error" in obj):
                return obj
        # Fallback to last parseable
        return json.loads(data_lines[-1])

    if "application/json" in ctype:
        return resp.json()

    # Empty/unknown body (e.g. 202 for notifications) → nothing to parse
    if not body.strip():
        return {}
    try:
        return json.loads(body)
    except json.JSONDecodeError as e:
        raise MCPError(f"Unparseable MCP response ({ctype}): {body[:200]!r}") from e


def _extract_text(content: Any) -> str:
    """Concatenate text blocks from an MCP `content` array."""
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for block in content:
        if isinstance(block, dict) and block.get("type") == "text" and "text" in block:
            parts.append(str(block["text"]))
    return "\n".join(parts)


def _persist_tokens(access_token: str, refresh_token: Optional[str]) -> None:
    """Best-effort persistence of refreshed tokens back to backend/.env.

    Non-fatal if the file is not writable — the client will just refresh again
    on the next 401.
    """
    env_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env")
    try:
        if not os.path.exists(env_path):
            return
        with open(env_path, "r", encoding="utf-8") as f:
            lines = f.readlines()

        def _replace(key: str, value: str, lines: list[str]) -> list[str]:
            found = False
            out = []
            for ln in lines:
                if ln.strip().startswith(f"{key}="):
                    out.append(f"{key}={value}\n")
                    found = True
                else:
                    out.append(ln)
            if not found:
                out.append(f"{key}={value}\n")
            return out

        lines = _replace("MCP_ACCESS_TOKEN", access_token, lines)
        if refresh_token:
            lines = _replace("MCP_REFRESH_TOKEN", refresh_token, lines)

        with open(env_path, "w", encoding="utf-8") as f:
            f.writelines(lines)
        # Update process env so subsequent reads see new value
        os.environ["MCP_ACCESS_TOKEN"] = access_token
        if refresh_token:
            os.environ["MCP_REFRESH_TOKEN"] = refresh_token
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[MCP] could not persist refreshed tokens: {e}")


# ----------------------------------------------------------------------
# Module-level singleton (constructed from env by build_default_client)
# ----------------------------------------------------------------------
_client_singleton: Optional[MCPClient] = None


def build_default_client() -> Optional[MCPClient]:
    """Build the shared MCPClient from environment variables. Returns None if
    the server URL is not configured (callers must handle this gracefully).
    """
    global _client_singleton
    if _client_singleton is not None:
        return _client_singleton

    server_url = os.environ.get("MCP_SERVER_URL", "").strip()
    if not server_url:
        logger.warning("[MCP] MCP_SERVER_URL not configured — client disabled")
        return None

    _client_singleton = MCPClient(
        server_url=server_url,
        access_token=os.environ.get("MCP_ACCESS_TOKEN") or None,
        refresh_token=os.environ.get("MCP_REFRESH_TOKEN") or None,
        client_id=os.environ.get("MCP_OAUTH_CLIENT_ID") or None,
        token_url=os.environ.get("MCP_OAUTH_TOKEN_URL") or None,
        resource=os.environ.get("MCP_OAUTH_RESOURCE") or server_url,
        protocol_version=os.environ.get("MCP_PROTOCOL_VERSION", "2025-03-26"),
        timeout=float(os.environ.get("MCP_TIMEOUT", "30")),
        max_retries=int(os.environ.get("MCP_MAX_RETRIES", "2")),
    )
    return _client_singleton
