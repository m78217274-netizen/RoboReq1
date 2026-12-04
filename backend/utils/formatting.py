"""Formatting, ID parsing, and workflow label utilities."""

import re
from datetime import datetime
from decimal import Decimal

WORKFLOW_LABELS = {
    "pending_analysis": "Pending analysis",
    "analysis_completed": "Analysis completed",
    "research_in_progress": "Research in progress",
    "research_completed": "Research completed",
    "comparison_completed": "Comparison completed",
    "consolidation_completed": "Consolidation completed",
    "requisition_generated": "Requisition generated",
    "pending_approval": "Pending approval",
    "approved": "Approved",
    "rejected": "Rejected",
}


def format_code(prefix: str, numeric_id: int, width: int = 3) -> str:
    return f"{prefix}-{int(numeric_id):0{width}d}"


def parse_entity_id(raw_id) -> int | None:
    """Parse either an integer ID (e.g. 12) or a prefixed code (e.g. 'REQ-012' -> 12)."""
    if raw_id is None:
        return None
    if isinstance(raw_id, int):
        return raw_id
    s = str(raw_id).strip()
    if s.isdigit():
        return int(s)
    match = re.search(r"(\d+)$", s)
    return int(match.group(1)) if match else None


def format_pkr(amount, currency: str = "PKR") -> str:
    val = float(amount or 0)
    return f"{currency} {round(val):,}"


def to_float(value, default: float = 0.0) -> float:
    if value is None:
        return default
    if isinstance(value, Decimal):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def format_date_display(dt) -> str:
    if not dt:
        return "—"
    if isinstance(dt, str):
        return dt
    return dt.strftime("%b %d, %Y")


def format_relative_time(dt: datetime | None) -> str:
    if not dt:
        return "Just now"
    now = datetime.utcnow()
    diff = now - dt
    secs = int(diff.total_seconds())
    if secs < 60:
        return "Just now"
    if secs < 3600:
        return f"{secs // 60}m ago"
    if secs < 86400:
        return f"{secs // 3600}h ago"
    if secs < 172800:
        return "Yesterday"
    return dt.strftime("%b %d")


def workflow_label(key: str | None) -> str:
    if not key:
        return "Pending analysis"
    return WORKFLOW_LABELS.get(key, key.replace("_", " ").title())
