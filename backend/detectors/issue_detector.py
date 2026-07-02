"""Detect supported operational issues from natural Slack messages.

The detector is the *only* place that knows about the wording variations users
type in #bug-reporting. The resolver engine receives a normalised IssueMatch and
should never re-parse raw text.

Future SOPs (COD, Inventory, Payments, Rider Issues) only need new entries in
ISSUE_PATTERNS — no Slack-listener changes required.
"""
from dataclasses import dataclass
from typing import Optional
import re


# Match GS-prefixed AWBs OR generic 8–18 alphanumeric AWB-looking tokens
_AWB_PATTERNS = [
    re.compile(r"\b(GS\d{6,18})\b", re.IGNORECASE),
    re.compile(r"\bAWB[:\s#]*([A-Z0-9]{6,20})\b", re.IGNORECASE),
]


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
            (re.compile(r"shipment\s+delivered\s+but\s+stuck\s+in\s+ofd", re.I), 1.0),
            (re.compile(r"shipment\s+delivered\s+but\s+ofd", re.I), 0.95),
            (re.compile(r"order\s+delivered\s+but\s+still\s+showing\s+ofd", re.I), 0.95),
            (re.compile(r"delivered\s+but\s+ofd", re.I), 0.85),
            (re.compile(r"stuck\s+in\s+ofd", re.I), 0.7),
        ],
    },
}


def extract_awb(text: str) -> Optional[str]:
    """Return the first AWB-looking token in `text`."""
    if not text:
        return None
    for pat in _AWB_PATTERNS:
        m = pat.search(text)
        if m:
            return m.group(1).upper()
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
