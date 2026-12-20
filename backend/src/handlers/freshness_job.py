"""Scheduled EventBridge Lambda handler for NeedFresh shelter request freshness checks."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from common.aws_services import publish_notification
from common.config import DEFAULT_NEED_FRESH_HOURS
from common.db import get_store, strip_keys
from common.validation import now_iso
from warmmatch.need_fresh import evaluate_freshness


def run_freshness_check(reference_time: datetime | None = None) -> dict[str, Any]:
    """Scan open/partially allocated requests via GSI1, flag stale ones, and notify via SNS."""
    store = get_store()
    settings_record = store.get_settings_record()
    threshold = int(settings_record.get("need_fresh_hours", DEFAULT_NEED_FRESH_HOURS))
    ref = reference_time or datetime.now(timezone.utc)

    active_requests = [
        *store.query_gsi("GSI1", "ENTITY#REQUEST", "OPEN#"),
        *store.query_gsi("GSI1", "ENTITY#REQUEST", "PARTIALLY_ALLOCATED#"),
        *store.query_gsi("GSI1", "ENTITY#REQUEST", "ALLOCATED#"),
    ]

    newly_flagged: list[dict[str, Any]] = []
    already_stale = 0
    fresh_count = 0

    for raw in active_requests:
        freshness = evaluate_freshness(raw, max_age_hours=threshold, reference_time=ref)
        if freshness["is_stale"]:
            if raw.get("needs_reconfirmation"):
                already_stale += 1
            else:
                raw["needs_reconfirmation"] = True
                raw["freshness_checked_at"] = now_iso()
                raw["updated_at"] = now_iso()
                store.put_item(raw)
                clean = strip_keys(raw) or {}
                newly_flagged.append(
                    {
                        "request_id": clean.get("request_id"),
                        "shelter_name": clean.get("shelter_name"),
                        "category": clean.get("category"),
                        "age_hours": freshness["age_hours"],
                    }
                )
                store.write_audit(
                    action="NEEDFRESH_FLAGGED",
                    actor_id="SYSTEM",
                    actor_name="NeedFresh Scheduler",
                    actor_role="admin",
                    entity_type="REQUEST",
                    entity_id=str(clean.get("request_id")),
                    details=f"Flagged stale request ({freshness['message']})",
                )
        else:
            fresh_count += 1

    notification = None
    if newly_flagged:
        lines = [
            f"- {item['request_id']} ({item['shelter_name']}, {item['category']}): {item['age_hours']}h since confirmation"
            for item in newly_flagged
        ]
        notification = publish_notification(
            subject=f"WarmRoute NeedFresh: {len(newly_flagged)} shelter request(s) need reconfirmation",
            message=(
                f"The following active winter supply requests exceeded the {threshold}h freshness threshold "
                "and are paused from WarmMatch until reconfirmed:\n\n" + "\n".join(lines)
            ),
            metadata={"flagged_count": len(newly_flagged), "threshold_hours": threshold},
        )

    return {
        "checked_at": ref.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "threshold_hours": threshold,
        "total_checked": len(active_requests),
        "fresh_count": fresh_count,
        "newly_flagged_count": len(newly_flagged),
        "already_stale_count": already_stale,
        "newly_flagged": newly_flagged,
        "notification": notification,
    }


def handler(event: dict[str, Any], context: Any = None) -> dict[str, Any]:
    """AWS Lambda entrypoint invoked by EventBridge Scheduler."""
    return run_freshness_check()
