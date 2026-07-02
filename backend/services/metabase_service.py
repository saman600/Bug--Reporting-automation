"""MetabaseService — real Metabase access via MCP.

Architecture (unchanged for callers):

    Resolver → MetabaseService → MCPClient → MCP server → Metabase

Public surface (used by resolvers today):
    - await metabase_service.get_trip_details(awb) -> dict

Additional MCP-backed helpers exposed for future resolvers to compose on
(no new resolvers are wired here — future SOPs will call these):
    - search_tables(term)         → MCP `search`
    - read_resources(uris)        → MCP `read_resource`
    - run_sql(database_id, sql)   → MCP `execute_sql`
    - run_mbql(query)             → MCP `query`
    - list_tools()                → MCP `tools/list`

The service NEVER returns mock/demo data.
On MCP unavailability or misconfiguration, it returns a normalized dict
with `trip_status=None` and an `error` message so the resolver step can
report a graceful failure without crashing FastAPI.
"""
from __future__ import annotations

import logging
import os
from typing import Any, Optional

from services.mcp_client import MCPClient, MCPError, build_default_client

logger = logging.getLogger(__name__)


# ----------------------------------------------------------------------
# Trip-lookup SQL — configurable via env so schema differences don't
# require a code change. The token `{awb}` (single-quoted-safe) is
# substituted at call time. If unset, a sensible default is used which
# every real deployment is expected to override.
# ----------------------------------------------------------------------
_DEFAULT_TRIP_SQL = (
    "SELECT awb, trip_status, user_id, trip_id, payment_type "
    "FROM trips "
    "WHERE awb = '{awb}' "
    "ORDER BY updated_at DESC LIMIT 1"
)


class MetabaseService:
    def __init__(self) -> None:
        self._client: Optional[MCPClient] = build_default_client()
        self._database_id_env = os.environ.get("METABASE_TRIP_DATABASE_ID", "").strip()
        self._trip_sql = os.environ.get("METABASE_TRIP_SQL", _DEFAULT_TRIP_SQL)

        if self._client is None:
            logger.warning("[METABASE] MCP client not built — MCP_SERVER_URL missing")
        else:
            logger.info(f"[METABASE] wired via MCP server={self._client.server_url}")

    # ------------------------------------------------------------------
    # Back-compat surface for the admin dashboard
    # ------------------------------------------------------------------
    @property
    def is_configured(self) -> bool:
        """True when the MCP client is wired (i.e. `MCP_SERVER_URL` is set).

        The admin dashboard uses this flag to render the Metabase connection
        status. It intentionally does not perform a live probe — that would
        make the /system-status endpoint slow. Use `await self.list_tools()`
        for an active health check when needed.
        """
        return self._client is not None

    # ------------------------------------------------------------------
    # Trip lookup (used by DeliveredButOFDResolver — DO NOT change signature)
    # ------------------------------------------------------------------
    async def get_trip_details(self, awb: str) -> dict[str, Any]:
        """Fetch trip details for the given AWB via MCP → Metabase.

        Returns a dict shaped for the existing resolver:
            {awb, trip_status, user_id, source: "Metabase", ...}

        On any failure, returns the same shape with `trip_status=None` and an
        `error` string so the resolver reports a clean failure instead of
        crashing.
        """
        if self._client is None:
            return _err(awb, "MCP client not configured (set MCP_SERVER_URL).")

        database_id = self._resolve_trip_database_id()
        if database_id is None:
            return _err(
                awb,
                "METABASE_TRIP_DATABASE_ID not set and no default database found via MCP.",
            )

        sql = self._trip_sql.format(awb=_sql_escape(awb))
        try:
            payload = await self._client.call_tool(
                "execute_sql",
                {"database_id": database_id, "sql": sql},
            )
        except MCPError as e:
            logger.error(f"[METABASE] execute_sql failed for awb={awb}: {e}")
            return _err(awb, f"MCP execute_sql failed: {e}")
        except Exception as e:  # noqa: BLE001
            logger.exception(f"[METABASE] unexpected error for awb={awb}")
            return _err(awb, f"Unexpected MCP error: {e}")

        return _parse_trip_payload(awb, payload)

    # ------------------------------------------------------------------
    # Generic MCP-backed helpers for future resolvers
    # ------------------------------------------------------------------
    async def list_tools(self) -> list[dict[str, Any]]:
        if self._client is None:
            return []
        return await self._client.list_tools()

    async def search_tables(
        self,
        term: Optional[str] = None,
        *,
        semantic: Optional[str] = None,
    ) -> dict[str, Any]:
        if self._client is None:
            raise MCPError("MCP client not configured")
        return await self._client.call_tool(
            "search",
            {"term_queries": term, "semantic_queries": semantic},
        )

    async def read_resources(self, uris: list[str]) -> dict[str, Any]:
        if self._client is None:
            raise MCPError("MCP client not configured")
        return await self._client.call_tool("read_resource", {"uris": uris})

    async def run_sql(self, database_id: int, sql: str) -> dict[str, Any]:
        if self._client is None:
            raise MCPError("MCP client not configured")
        return await self._client.call_tool(
            "execute_sql",
            {"database_id": int(database_id), "sql": sql},
        )

    async def run_mbql(self, query: dict[str, Any]) -> dict[str, Any]:
        if self._client is None:
            raise MCPError("MCP client not configured")
        return await self._client.call_tool(
            "query",
            {"query": query, "continuation_token": None},
        )

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _resolve_trip_database_id(self) -> Optional[int]:
        if self._database_id_env:
            try:
                return int(self._database_id_env)
            except ValueError:
                logger.warning(
                    f"[METABASE] invalid METABASE_TRIP_DATABASE_ID={self._database_id_env!r}"
                )
        return None


# ----------------------------------------------------------------------
# Response parsing
# ----------------------------------------------------------------------
def _parse_trip_payload(awb: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize a Metabase MCP `execute_sql` / `query` response into the
    trip-details shape the resolver expects.

    Expected payload (from MCP):
        {status: "completed"|"failed", data: {cols: [...], rows: [[...]]},
         row_count: int, running_time: int, error?: str}
    """
    status = (payload.get("status") or "").lower()
    if status == "failed":
        return _err(awb, f"Metabase query failed: {payload.get('error') or 'unknown'}")

    data = payload.get("data") or {}
    cols = data.get("cols") or []
    rows = data.get("rows") or []
    if not rows:
        return {
            "awb": awb,
            "trip_status": None,
            "user_id": None,
            "trip_id": None,
            "payment_type": None,
            "source": "Metabase",
            "row_count": 0,
            "error": f"No trip found for AWB {awb!r}",
        }

    col_names = [(c.get("name") or "").lower() for c in cols]
    first_row = rows[0]
    row_map: dict[str, Any] = {name: val for name, val in zip(col_names, first_row)}

    trip_status = _pick(row_map, ("trip_status", "status", "state"))
    user_id = _pick(row_map, ("user_id", "userid", "user"))
    trip_id = _pick(row_map, ("trip_id", "tripid", "id"))
    payment_type = _pick(
        row_map,
        ("payment_type", "paymenttype", "payment_mode", "paymentmode"),
    )
    if isinstance(user_id, str) and user_id.isdigit():
        user_id = int(user_id)
    if isinstance(trip_id, str) and trip_id.isdigit():
        trip_id = int(trip_id)

    return {
        "awb": awb,
        "trip_status": (str(trip_status).upper() if trip_status is not None else None),
        "user_id": user_id,
        "trip_id": trip_id,
        "payment_type": (str(payment_type).upper() if payment_type is not None else None),
        "source": "Metabase",
        "row_count": payload.get("row_count", len(rows)),
        "raw": row_map,
    }


def _pick(row: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for k in keys:
        if k in row and row[k] is not None:
            return row[k]
    return None


def _sql_escape(v: str) -> str:
    """Escape a value for safe interpolation into a single-quoted SQL literal."""
    return str(v).replace("'", "''")


def _err(awb: str, message: str) -> dict[str, Any]:
    logger.warning(f"[METABASE] {message}")
    return {
        "awb": awb,
        "trip_status": None,
        "user_id": None,
        "trip_id": None,
        "payment_type": None,
        "source": "Metabase",
        "error": message,
    }


# Singleton — imported directly by resolvers as before.
metabase_service = MetabaseService()
