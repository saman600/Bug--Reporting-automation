"""Detect supported operational issues from natural Slack messages.

The detector is the *only* place that knows about the wording variations users
type in #bug-reporting. The resolver engine receives a normalised IssueMatch and
should never re-parse raw text.

Future SOPs (COD, Inventory, Payments, Rider Issues) only need new entries in
ISSUE_PATTERNS — no Slack-listener changes required.

AWB extraction is centralised in `extract_awb()` / `AWB_REGEX`. Every part of
the codebase that needs to identify an AWB (detector, resolvers, admin,
CLI helpers) MUST import from this module — no per-resolver regexes.
"""
from dataclasses import dataclass
from typing import Optional
import re


# ---------------------------------------------------------------------------
# Centralised AWB pattern.
#
# Production Blitz AWBs observed live via Metabase:
#     GS…       (legacy)
#     BZ…, BZN…, BZNYB…, BZN67…    (current Blitz series)
#     NKB…, NVB…, MBN…              (partner / warehouse series)
# The pattern intentionally captures ANY 2–6 letter prefix followed by 4–20
# alphanumerics — this catches every Blitz shipment series without needing a
# code change when a new prefix is introduced.
#
# We also accept an explicit "AWB: <token>" style typed by ops in Slack.
# ---------------------------------------------------------------------------
_AWB_TOKEN = r"[A-Z]{2,6}[A-Z0-9]{4,20}"

AWB_REGEX = re.compile(rf"\b({_AWB_TOKEN})\b", re.IGNORECASE)
_AWB_LABELLED = re.compile(rf"\bAWB[:\s#\-]*([A-Z0-9]{{6,26}})\b", re.IGNORECASE)

# Words that superficially match the AWB shape but are never AWBs. Extend as
# false positives are observed — kept small to stay high-precision.
_AWB_BLOCKLIST = {
    "SHIPMENT", "TRACKING", "DELIVERED", "PENDING", "COMPLETED", "OFD",
    "AGEING", "AGING", "STATUS", "UPDATE", "REPORT", "BLITZ", "SLACK",
    "MESSAGE", "ORDER", "REPLY", "CHANNEL", "CANCELLED", "SUCCESS", "FAILED",
    "OPSFLOW", "RESOLVER", "METABASE", "URGENT",
}


@dataclass
class IssueMatch:
    issue_type: str
    issue_label: str
    awb: str
    matched_phrase: str
    confidence: float  # 0.0 - 1.0


# Each pattern is a tuple: (regex, weight). The detector keeps the highest-
# scoring match if multiple SOP rules fire on the same message.
ISSUE_PATTERNS: dict[str, dict] = {
    "delivered_but_stuck_in_ofd": {
        "label": "Delivered but Stuck in OFD",
        "patterns": [
            (re.compile(r"delivered\s+but\s+stuck\s+in\s+ageing", re.I), 1.0),
            (re.compile(r"delivered\s+but\s+showing\s+ofd", re.I), 1.0),
            (re.compile(r"delivered\s+but\s+still\s+showing\s+ofd", re.I), 1.0),
            (re.compile(r"shipment\s+delivered\s+but\s+stuck\s+in\s+ofd", re.I), 1.0),
            (re.compile(r"shipment\s+delivered\s+but\s+ofd", re.I), 0.95),
            (re.compile(r"order\s+delivered\s+but\s+still\s+showing\s+ofd", re.I), 0.95),
            (re.compile(r"delivered\s+but\s+ofd", re.I), 0.85),
            (re.compile(r"stuck\s+in\s+ofd", re.I), 0.7),
            # Catch-all: "delivered … ofd" within a reasonable window
            (re.compile(r"delivered\b.{0,60}?\bofd\b", re.I | re.S), 0.6),
        ],
    },
    "rto_unfreeze": {
        "label": "RTO Unfreeze",
        "patterns": [
            (re.compile(r"\brto\s+unfreeze\b", re.I), 1.0),
            (re.compile(r"\bunfreeze\s+rto\b", re.I), 1.0),
            (re.compile(r"\bunfreeze\s+the\s+rto\b", re.I), 1.0),
            (re.compile(r"\brto\s+shipment\s+unfreeze\b", re.I), 1.0),
            (re.compile(r"\bplease\s+unfreeze\s+rto\b", re.I), 1.0),
            (re.compile(r"\brto\s+freeze\s+release\b", re.I), 0.9),
            (re.compile(r"\bunfreeze\s+shipment\b", re.I), 0.8),
            (re.compile(r"\bunfreeze\s+awb\b", re.I), 0.8),
            (re.compile(r"\brto\s+stuck\b", re.I), 0.7),
            (re.compile(r"\brto\b.{0,40}?\bunfreeze\b", re.I | re.S), 0.75),
        ],
    },
    "delivered_to_undelivered": {
        "label": "Delivered → Undelivered",
        "patterns": [
            (re.compile(r"\bdelivered\s+to\s+undelivered\b", re.I), 1.0),
            (re.compile(r"\bdelivered\s+undelivered\b", re.I), 1.0),
            (re.compile(r"\bwrongly\s+delivered\b", re.I), 1.0),
            (re.compile(r"\bshipment\s+delivered\s+by\s+mistake\b", re.I), 1.0),
            (re.compile(r"\bdelivered\s+by\s+mistake\b", re.I), 0.95),
            (re.compile(r"\bundo\s+delivered\b", re.I), 0.95),
            (re.compile(r"\brevoke\s+delivered\b", re.I), 0.95),
            (re.compile(r"\bmark\s+undelivered\b", re.I), 0.95),
            (re.compile(r"\bmark\s+as\s+undelivered\b", re.I), 0.95),
            (re.compile(r"\bmove\s+delivered\s+to\s+undelivered\b", re.I), 0.95),
            (re.compile(r"\bdelivered\b.{0,30}?\bundelivered\b", re.I | re.S), 0.8),
        ],
    },
}


def _is_valid_awb(token: str) -> bool:
    """Reject block-listed words and tokens without at least one digit
    (real AWBs always contain digits; pure-alpha tokens like SHIPMENT slip
    through the outer regex otherwise).
    """
    if not token:
        return False
    up = token.upper()
    if up in _AWB_BLOCKLIST:
        return False
    return any(ch.isdigit() for ch in up)


def extract_awb(text: str) -> Optional[str]:
    """Return the first AWB-looking token in `text` (upper-cased), or None.

    Order:
      1. Explicit "AWB: <token>" wins.
      2. Otherwise the first bare AWB-shaped token that passes validation.
    """
    if not text:
        return None
    m = _AWB_LABELLED.search(text)
    if m and _is_valid_awb(m.group(1)):
        return m.group(1).upper()
    for m in AWB_REGEX.finditer(text):
        token = m.group(1)
        if _is_valid_awb(token):
            return token.upper()
    return None


def detect(text: str) -> Optional[IssueMatch]:
    """Return the best IssueMatch for `text`, or None.

    Rules:
    - We require BOTH an issue keyword AND an AWB to fire.
    - The highest-confidence pattern wins.
    """
    if not text:
        return None
    awb = extract_awb(text)
    if not awb:
        return None

    best: Optional[IssueMatch] = None
    for issue_type, spec in ISSUE_PATTERNS.items():
        for regex, weight in spec["patterns"]:
            m = regex.search(text)
            if m and (best is None or weight > best.confidence):
                best = IssueMatch(
                    issue_type=issue_type,
                    issue_label=spec["label"],
                    awb=awb,
                    matched_phrase=m.group(0),
                    confidence=weight,
                )
    return best
