# OpsFlow Assistant — PRD

## Original problem statement (2026-07-02)
Replace the placeholder Metabase implementation with a real MCP integration.
Architecture required: Slack → Detector → Resolver → MetabaseService → MCP Client → Organization MCP Server → Metabase.
No other subsystem may be modified (UI, Resolver Engine, Detector, Slack workflow, Auth, MongoDB, Dashboard, existing APIs).

## Follow-up problem statement (2026-07-02)
Extend the existing production architecture with a new SOP: **RTO Unfreeze**.
Reuse the ResolverEngine, detector patterns, Metabase MCP client, Slack thread continuity, and Resolution reporting exactly as-is. Do NOT rewrite or redesign anything. Preserve the current OFD resolver end-to-end.

The RTO Unfreeze workflow:
1. Extract AWB
2. Verify Shipment
3. Fetch Trip Details from Metabase (AWB, User ID, Trip Status, Payment Type, Trip ID)
4. Validate Payment Type — if `PREPAID`, reply in the same Slack thread with a PREPAID notice (`cc <@U0AQ8P93Y5R> <@U080759JM39>`), stop the progress card, mark resolution FAILED, DO NOT call the RTO API
5. If `COD`, call the existing RTO Unfreeze API
6. Generate Resolution Report — same look/feel as OFD, but with RTO-specific Checks/Actions

Report generator must become generic — each resolver owns its own Checks & Actions vocabulary.

## Stack (unchanged)
FastAPI · React (CRA/craco) · MongoDB · Slack · Metabase (via MCP) · JWT auth

## Files changed this session (RTO Unfreeze SOP)
- **NEW** `backend/resolvers/rto_unfreeze_resolver.py` — full 7-step SOP mirroring the OFD resolver architecture; PREPAID short-circuit posts in the same Slack thread with the exact spec message + cc mentions and never calls the RTO API.
- **NEW** `backend/services/rto_unfreeze_service.py` — thin HTTP client that follows the same shape as `UpdateTrackingService` / `DeleteTrackingService`; env-driven URL, demo mode when unconfigured.
- **NEW** `backend/tests/test_rto_unfreeze.py` — 10 tests: registry, COD happy path, PREPAID short-circuit (API not called, notice posted in-thread with cc'd users, downstream steps `skipped`), demo-mode PREPAID skips Slack post, missing-trip-fields graceful fail, detector positive/negative, OFD regression.
- **MODIFIED** `backend/resolvers/base.py` — added `checks_performed(resolution)` / `actions_performed(resolution)` hooks so each SOP owns its own Report vocabulary.
- **MODIFIED** `backend/resolvers/delivered_ofd_resolver.py` — moved OFD-specific report lines from `engine.py` onto the resolver (via the new hooks). Zero behavioural change.
- **MODIFIED** `backend/resolvers/engine.py` — registers `RTOUnfreezeResolver`; `build_resolution_report` now delegates Checks/Actions to the concrete resolver — no OFD wording anywhere in shared code.
- **MODIFIED** `backend/services/slack_blocks.py` — `resolution_report_blocks` delegates to the resolver too. Both OFD and RTO render identical UI, different vocabulary.
- **MODIFIED** `backend/services/metabase_service.py` — trip SQL default now also selects `trip_id` and `payment_type`; parser returns them alongside `trip_status` / `user_id`. Backward-compatible for OFD (extra columns are ignored).
- **MODIFIED** `backend/detectors/issue_detector.py` — added `rto_unfreeze` patterns (`rto unfreeze`, `unfreeze rto`, `unfreeze shipment`, `unfreeze awb`, `rto stuck`, `rto … unfreeze`).
- **MODIFIED** `backend/models/resolution.py` — added `rto_unfreeze_payload` field for audit-trail parity with `update_tracking_payload`.
- **MODIFIED** `backend/config.py` — new `RTO_UNFREEZE_API_URL` / `RTO_UNFREEZE_API_KEY` env keys.
- **MODIFIED** `backend/routes/admin_routes.py` — System Status card now reports RTO Unfreeze API health next to Update Tracking / Delete Tracking.
- **MODIFIED** `frontend/src/components/SlackMockPanel.jsx` — added two RTO example prompts to the suggestion chips. No design change.
- **FIX (pre-existing)** removed stray `frontend/src/App.js` template stub that shadowed the real `App.jsx` and prevented the dashboard from compiling.
- **FIX (pre-existing)** `frontend/package.json` / `frontend/src/lib/api.js` — reset to CRA/craco (matches supervisor's `yarn start`), removed `import.meta` reference that crashed the webpack bundle.

## Files intentionally NOT touched (per problem statement)
Dashboard UI colors/styling, ResolutionDetailDialog, StatsGrid, RecentResolutions, SystemStatus, SlackService transport, MCPClient, Slack routes, admin routes (aside from adding one entry to system-status list), DB models (aside from new payload field), authentication, existing OFD resolver logic.

## Env variables added
```
RTO_UNFREEZE_API_URL=<optional — leave empty for demo mode>
RTO_UNFREEZE_API_KEY=<optional bearer token>
```

## Verified
- 10/10 unit tests pass (`backend/tests/test_rto_unfreeze.py`)
- `/api/admin/sops` returns both `delivered_but_stuck_in_ofd` and `rto_unfreeze` under `supported`.
- `/api/admin/system-status` includes the RTO Unfreeze API health card.
- Detector correctly matches RTO phrases with AWB; OFD regression confirmed.
- Dashboard renders both SOPs under **Supported SOPs** — existing design preserved.

## Backlog
- P0 — Wire real endpoints for `RTO_UNFREEZE_API_URL`, `REVOKE_DELIVERED_API_URL`, `UNDELIVERED_TRIP_API_URL` (base URL only — the resolver appends `/V1/trip_undelivered`).
- P1 — Add trip-schema-aware `METABASE_TRIP_SQL` for the org's real Metabase (currently the default SELECT `awb, trip_status, user_id, trip_id, payment_type FROM trips` is a schema-agnostic template).
- P2 — Optionally add a friendlier admin panel view of the PREPAID-notice / Cash-received audit trails.

## Session 3 additions (Delivered → Undelivered SOP)
- **NEW** `backend/resolvers/delivered_to_undelivered_resolver.py` — 10-step SOP (Extract AWB → Verify Shipment → Fetch Trip Details → Validate Trip Status (COMPLETED) → Fetch User ID → Fetch Trip ID (comma-strip) → Revoke Delivered API → Delete Tracking API → Undelivered Trip API → Report).
- **NEW** `backend/services/revoke_delivered_service.py` — POST `{type:"RevokeDelivered", awb}`. Recurses into the response body to detect the SOP sentinel `Cash received for` (case-insensitive) and surfaces `cash_received=True` for a clean short-circuit.
- **NEW** `backend/services/undelivered_trip_service.py` — POST `{UNDELIVERED_TRIP_API_URL}/V1/trip_undelivered` with `{tripId, reason:"Customer refused to accept"}` (reason is SOP-frozen).
- **NEW** `backend/tests/test_delivered_to_undelivered.py` — 15 tests: registry, happy path (comma-strip 12,345 → 12345, all three APIs called, report vocabulary), Cash-received short-circuit (Delete + Undelivered NEVER called, downstream steps `skipped`, report never claims they ran), deep/case-insensitive sentinel detection, trip status != COMPLETED, multi-comma cleanup (1,234,567 → 1234567), 8 detector positives, OFD regression, RTO regression, missing trip_id.
- **MODIFIED** `backend/services/delete_tracking_service.py` — ADDED `delete_by_awb(awb, shipment_status="Delivered")`. The existing `delete_duplicate_delivered(awb, user_id)` used by OFD is unchanged.
- **MODIFIED** `backend/resolvers/engine.py` — one line: registers `DeliveredToUndeliveredResolver`. OFD + RTO registrations untouched.
- **MODIFIED** `backend/detectors/issue_detector.py` — appended `delivered_to_undelivered` pattern block. Existing OFD + RTO pattern blocks untouched.
- **MODIFIED** `backend/config.py` — new env keys `REVOKE_DELIVERED_API_URL/KEY`, `UNDELIVERED_TRIP_API_URL/KEY`. Existing keys untouched.
- **MODIFIED** `backend/models/resolution.py` — added `revoke_delivered_payload`, `undelivered_trip_payload` audit fields.
- **MODIFIED** `backend/routes/admin_routes.py` — appended two `system-status` cards (`revoke_delivered`, `undelivered_trip`). Existing entries untouched.
- **MODIFIED** `frontend/src/components/SlackMockPanel.jsx` — swapped one placeholder suggestion for `"Wrongly delivered — please mark undelivered. AWB: BZN67512983"`. No design change.


## Test credentials
See `/app/memory/test_credentials.md`.
