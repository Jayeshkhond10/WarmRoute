"""NeedFresh: Shelter request freshness evaluation and reconfirmation flagging."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from common.config import DEFAULT_NEED_FRESH_HOURS
from common.validation import parse_iso


def evaluate_freshness(
    request_item: dict[str, Any],
    max_age_hours: int = DEFAULT_NEED_FRESH_HOURS,
    reference_time: datetime | None = None,
) -> dict[str, Any]:
    """Classify a shelter request's freshness deterministically.

    Returns freshness status: ``FRESH``, ``AGING``, or ``STALE``.
    """
    ref = reference_time or datetime.now(timezone.utc)
    last_confirmed_raw = request_item.get("last_confirmed_at") or request_item.get("created_at")
    last_confirmed = parse_iso(last_confirmed_raw)
    if last_confirmed is None:
        return {
            "status": "STALE",
            "age_hours": None,
            "is_stale": True,
            "needs_reconfirmation": True,
            "message": "Missing confirmation timestamp; reconfirmation required before allocation.",
        }

    age_seconds = max(0.0, (ref - last_confirmed).total_seconds())
    age_hours = round(age_seconds / 3600.0, 1)

    if age_hours > max_age_hours or bool(request_item.get("needs_reconfirmation")):
        return {
            "status": "STALE",
            "age_hours": age_hours,
            "is_stale": True,
            "needs_reconfirmation": True,
            "message": f"Last confirmed {age_hours:.1f}h ago (threshold {max_age_hours}h). Reconfirmation required.",
        }
    if age_hours > max_age_hours * 0.65:
        return {
            "status": "AGING",
            "age_hours": age_hours,
            "is_stale": False,
            "needs_reconfirmation": False,
            "message": f"Last confirmed {age_hours:.1f}h ago. Approaching reconfirmation threshold ({max_age_hours}h).",
        }
    return {
        "status": "FRESH",
        "age_hours": age_hours,
        "is_stale": False,
        "needs_reconfirmation": False,
        "message": f"Confirmed {age_hours:.1f}h ago (within {max_age_hours}h window).",
    }
