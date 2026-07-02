"""Slack message + block-kit formatters.

Centralised so resolvers / handlers stay clean.
"""
from __future__ import annotations

from models.resolution import Resolution


def detection_blocks(*, awb: str, issue_label: str, resolution_id: str) -> list[dict]:
    """Initial Slack reply — 'Issue detected. Resolve / Cancel?' card."""
    return [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": "🤖  OpsFlow Assistant", "emoji": True},
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*Issue Detected*\n{issue_label}"},
                {"type": "mrkdwn", "text": f"*Shipment*\n`{awb}`"},
            ],
        },
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": "This issue can be resolved automatically. Click *Resolve* to start.",
                }
            ],
        },
        {
            "type": "actions",
            "block_id": "opsflow_actions",
            "elements": [
                {
                    "type": "button",
                    "style": "primary",
                    "text": {"type": "plain_text", "text": "✅  Resolve", "emoji": True},
                    "action_id": "opsflow_resolve",
                    "value": resolution_id,
                },
                {
                    "type": "button",
                    "style": "danger",
                    "text": {"type": "plain_text", "text": "❌  Cancel", "emoji": True},
                    "action_id": "opsflow_cancel",
                    "value": resolution_id,
                },
            ],
        },
    ]


def step_progress_blocks(resolution: Resolution) -> list[dict]:
    """Live workflow execution card."""
    icons = {
        "success": "✓",
        "failed": "✗",
        "running": "⏳",
        "pending": "•",
        "skipped": "—",
    }
    lines = []
    for i, step in enumerate(resolution.steps, start=1):
        icon = icons.get(step.status, "•")
        line = f"*Step {i}*  {icon}  {step.name}"
        if step.detail:
            line += f"\n        _{step.detail}_"
        lines.append(line)

    body = "\n\n".join(lines) if lines else "_Initialising…_"
    return [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": "OpsFlow Resolver", "emoji": True},
        },
        {"type": "section", "text": {"type": "mrkdwn", "text": body}},
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": f"AWB `{resolution.awb}`  •  Issue: *{resolution.issue_label}*",
                }
            ],
        },
    ]


def resolution_report_blocks(resolution: Resolution) -> list[dict]:
    """Final Resolution Report."""
    status_emoji = "✅" if resolution.status == "success" else "❌"
    status_text = "SUCCESS" if resolution.status == "success" else resolution.status.upper()

    checks = []
    actions = []
    for s in resolution.steps:
        if s.status != "success":
            continue
        if s.name == "Verify Shipment":
            checks.append("✓ Shipment Verified")
        if s.name == "Fetch Trip Details":
            checks.append("✓ User ID Retrieved")
        if s.name == "Validate Trip Status":
            checks.append("✓ Trip Completed")
        if s.name == "Remove Duplicate Delivered Tracking":
            actions.append("✓ Duplicate Delivered Tracking Removed")
        if s.name == "Update Tracking":
            actions.append("✓ Shipment Tracking Updated")

    return [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": f"{status_emoji}  Resolution Report"},
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*Shipment*\n`{resolution.awb}`"},
                {"type": "mrkdwn", "text": f"*Issue*\n{resolution.issue_label}"},
            ],
        },
        {"type": "divider"},
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": "*Checks Performed*\n" + ("\n".join(checks) if checks else "—"),
            },
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": "*Actions Performed*\n" + ("\n".join(actions) if actions else "—"),
            },
        },
        {"type": "divider"},
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"*Status*  •  `{status_text}`"},
        },
    ]
