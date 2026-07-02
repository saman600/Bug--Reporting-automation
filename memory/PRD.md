# OpsFlow Assistant — PRD

## Original problem statement (2026-07-02)
Replace the placeholder Metabase implementation with a real MCP integration.
Architecture required: Slack → Detector → Resolver → MetabaseService → MCP Client → Organization MCP Server → Metabase.
No other subsystem may be modified (UI, Resolver Engine, Detector, Slack workflow, Auth, MongoDB, Dashboard, existing APIs).

## Stack (unchanged)
FastAPI · React + Vite · MongoDB Atlas · Slack · Metabase (via MCP) · JWT auth

## Files touched this session
- **NEW** `backend/services/mcp_client.py` — reusable async MCP client (Streamable HTTP + SSE, OAuth 2.1 bearer with auto refresh, dynamic tool discovery, session mgmt, retries).
- **MODIFIED** `backend/services/metabase_service.py` — placeholder removed; now calls MCP `execute_sql` tool; exposes generic helpers (`list_tools`, `search_tables`, `read_resources`, `run_sql`, `run_mbql`) for future resolvers.
- **MODIFIED** `backend/.env` — replaced `[Metabase]` block with MCP config (server URL, OAuth token+refresh, protocol version, timeouts, trip-SQL template + database id).
- **MODIFIED** `backend/config.py` — added `extra = "ignore"` on Settings.Config so `MCP_*` env vars don't break pydantic loading (nothing else changed).
- **MODIFIED** `backend/requirements.txt` — appended `httpx==0.27.2`.

## Files intentionally NOT touched
Frontend, Dashboard, Slack routes, MongoDB, Authentication, Resolvers (`delivered_ofd_resolver.py`, `engine.py`, `base.py`), Detector Engine, existing APIs, business logic.

## Verified end-to-end
- OAuth authorization_code flow completed against `https://metabase.blitznow.in/oauth/token` — access + refresh tokens obtained.
- MCP `initialize` handshake successful; session id captured from `Mcp-Session-Id` header.
- Tool discovery returned 6 real tools: `construct_query`, `execute_query`, `execute_sql`, `query`, `read_resource`, `search`.
- `search(term="orders")` returned 12 real Metabase tables; `search(term="trip")` returned 4.
- `execute_sql` executed by the real Metabase engine (proven by receiving a Metabase JDBC error for an intentionally-wrong SQL).
- Demo simulate endpoint runs the full pipeline: detector → shipment → **MetabaseService → MCPClient → MCP server → Metabase** → resolver validation → report. Backend never crashes on MCP misconfig/failure — resolver step reports graceful error.

## Not implemented (per user instruction: "Do not implement any new resolvers yet")
- Domain-specific trip-lookup SQL. The `METABASE_TRIP_SQL` env var holds a schema-agnostic default (`SELECT awb, trip_status, user_id FROM trips WHERE awb='{awb}'`). Set `METABASE_TRIP_DATABASE_ID=<int>` and adjust `METABASE_TRIP_SQL` to match the real schema (e.g. `trip` table on database 9 in the org's Simplee Analytics DB) whenever the first real resolver is wired.

## Backlog / next tasks
- P0 — Configure `METABASE_TRIP_DATABASE_ID` and `METABASE_TRIP_SQL` for real trip lookups (schema-side info needed).
- P1 — Add health-check ping to the MCP server on FastAPI startup (optional).
- P1 — Add unit tests around `MCPClient._parse_response` (SSE, JSON, mixed).
- P2 — Move the OAuth authorization_code helper into a small admin utility so future re-authorizations don't require a manual curl.

## Test credentials
See `/app/memory/test_credentials.md`.
