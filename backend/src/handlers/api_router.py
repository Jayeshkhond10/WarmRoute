"""Unified API Gateway Lambda router for WarmRoute.

Supports both API Gateway HTTP API (v2) and REST API (v1) event formats.
Every state-changing and protected endpoint enforces server-side role authorization,
input validation, sanitization, and atomic StockLock DynamoDB transactions.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import PurePosixPath
from typing import Any

from common.auth import AuthUser, authenticate, require_roles
from common.aws_services import (
    ALLOWED_IMAGE_CONTENT_TYPES,
    create_evidence_upload_url,
    get_integration_status,
    publish_notification,
)
from common.config import (
    ALLOWED_DELIVERY_TRANSITIONS,
    DEFAULT_NEED_FRESH_HOURS,
    DEFAULT_WEATHER_MAX_AGE_HOURS,
    VALID_DELIVERY_STATUSES,
    get_settings,
    validate_runtime_config,
)
from common.db import get_store, make_id, strip_keys
from common.responses import created, error_response, json_response, ok, options_response
from common.validation import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ServiceUnavailableError,
    ValidationError,
    now_iso,
    require_category,
    require_float_range,
    require_non_negative_int,
    require_positive_int,
    require_urgency,
    sanitize_filename,
    sanitize_text,
    validate_coordinates,
    validate_scoring_weights,
)
from handlers.freshness_job import run_freshness_check
from proof_of_warmth.qr_service import generate_qr_payload, verify_qr_payload
from warmmatch.engine import compute_weather_score, run_warmmatch
from warmmatch.need_fresh import evaluate_freshness
from warmmatch.route_wise import group_delivery_routes

logger = logging.getLogger("warmroute.api")


_CONTROL_CHARS_ANY_RE = re.compile(r"[\x00-\x1f\x7f]")
_ALLOWED_EVIDENCE_EXTENSIONS = frozenset(ALLOWED_IMAGE_CONTENT_TYPES.values()) | {".jpeg"}


def _validate_evidence_key(delivery_id: str, raw_key: Any) -> str | None:
    """Validate optional S3 evidence object key strictly scoped to ``evidence/{delivery_id}/``."""
    if raw_key is None or raw_key == "":
        return None
    if not isinstance(raw_key, str):
        raise ValidationError("evidence_key must be a string")
    if len(raw_key) > 200:
        raise ValidationError("evidence_key must be at most 200 characters")
    if raw_key != raw_key.strip() or _CONTROL_CHARS_ANY_RE.search(raw_key):
        raise ValidationError("Invalid characters in evidence_key")
    if "\\" in raw_key or "://" in raw_key or "?" in raw_key or "#" in raw_key or "%" in raw_key:
        raise ValidationError("Invalid evidence_key format")

    prefix = f"evidence/{delivery_id}/"
    if not raw_key.startswith(prefix):
        raise ValidationError("evidence_key must belong to this delivery")

    filename = raw_key[len(prefix):]
    if not filename or "/" in filename or ".." in filename:
        raise ValidationError("Invalid evidence_key path")

    sanitized = sanitize_filename(filename)
    if sanitized != filename:
        raise ValidationError("Invalid evidence_key filename")

    ext = PurePosixPath(filename).suffix.lower()
    if ext not in _ALLOWED_EVIDENCE_EXTENSIONS:
        raise ValidationError("Unsupported evidence image file extension")

    return f"{prefix}{filename}"


def _extract_method_and_path(event: dict[str, Any]) -> tuple[str, str]:
    http_ctx = (event.get("requestContext") or {}).get("http") or {}
    method = str(http_ctx.get("method") or event.get("httpMethod") or "GET").upper()
    path = str(http_ctx.get("path") or event.get("rawPath") or event.get("path") or "/")
    # Strip stage prefix if present (e.g. /dev/api/...)
    path = re.sub(r"^/(dev|prod|staging)(?=/api/|/health$)", "", path)
    if len(path) > 1:
        path = path.rstrip("/")
    return method, path


def _parse_body(event: dict[str, Any]) -> dict[str, Any]:
    raw = event.get("body")
    if raw is None or raw == "":
        return {}
    if isinstance(raw, dict):
        return raw
    if event.get("isBase64Encoded"):
        import base64

        raw = base64.b64decode(raw).decode("utf-8")
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValidationError("Request body must be valid JSON") from exc
    if not isinstance(parsed, dict):
        raise ValidationError("Request body must be a JSON object")
    return parsed


def _query_params(event: dict[str, Any]) -> dict[str, str]:
    raw = event.get("queryStringParameters") or {}
    return {str(k): str(v) for k, v in raw.items() if v is not None}


def _enrich_request(raw: dict[str, Any], max_age_hours: int) -> dict[str, Any]:
    item = strip_keys(raw) or {}
    req_qty = int(item.get("required_qty", 0))
    alloc_qty = int(item.get("allocated_qty", 0))
    fulf_qty = int(item.get("fulfilled_qty", 0))
    item["remaining_need"] = max(0, req_qty - alloc_qty - fulf_qty)
    item["freshness"] = evaluate_freshness(item, max_age_hours=max_age_hours)
    return item


def _list_entities(gsi_pk: str, limit: int = 300) -> list[dict[str, Any]]:
    store = get_store()
    rows = store.query_gsi("GSI1", gsi_pk, limit=limit)
    return [strip_keys(r) or {} for r in rows]


def _get_donation_allocations(donation_id: str) -> list[dict[str, Any]]:
    store = get_store()
    rows = store.query_gsi("GSI1", "ENTITY#ALLOCATION", limit=300)
    return [
        strip_keys(r) or {}
        for r in rows
        if r.get("donation_id") == donation_id
    ]


def _filter_deliveries_for_user(deliveries: list[dict[str, Any]], user: AuthUser) -> list[dict[str, Any]]:
    if user.role == "admin":
        return deliveries
    if user.role == "volunteer":
        return [
            d for d in deliveries
            if d.get("status") == "PENDING" or d.get("volunteer_id") == user.user_id
        ]
    if user.role == "shelter":
        if user.shelter_id:
            return [d for d in deliveries if d.get("shelter_id") == user.shelter_id]
        return []
    if user.role == "donor":
        store = get_store()
        donor_donation_ids = {
            d["donation_id"]
            for d in _list_entities("ENTITY#DONATION")
            if d.get("donor_id") == user.user_id
        }
        return [d for d in deliveries if d.get("donation_id") in donor_donation_ids]
    return []


def _handle_dashboard(user: AuthUser) -> dict[str, Any]:
    store = get_store()
    settings_rec = store.get_settings_record()
    threshold = int(settings_rec.get("need_fresh_hours", DEFAULT_NEED_FRESH_HOURS))
    weather_max_age = int(settings_rec.get("weather_max_age_hours", DEFAULT_WEATHER_MAX_AGE_HOURS))

    donations = _list_entities("ENTITY#DONATION")
    inventory = _list_entities("ENTITY#INVENTORY")
    shelters = _list_entities("ENTITY#SHELTER")
    requests = [_enrich_request(r, threshold) for r in store.query_gsi("GSI1", "ENTITY#REQUEST", limit=300)]
    deliveries = _list_entities("ENTITY#DELIVERY")
    audits = [strip_keys(a) or {} for a in store.query_gsi("GSI1", "ENTITY#AUDIT", scan_forward=False, limit=12)]

    open_requests = [r for r in requests if r.get("status") not in {"FULFILLED", "CANCELLED"} and r["remaining_need"] > 0]
    urgent_requests = [r for r in open_requests if r.get("urgency") in {"CRITICAL", "HIGH"}]
    stale_requests = [r for r in open_requests if r["freshness"]["is_stale"]]
    shelters_requesting = {r["shelter_id"] for r in open_requests}

    total_donated = sum(int(d.get("quantity", 0)) for d in donations)
    total_available = sum(int(d.get("available_qty", 0)) for d in donations)
    total_reserved = sum(int(d.get("reserved_qty", 0)) for d in donations)
    total_distributed = sum(int(d.get("distributed_qty", 0)) for d in donations)

    active_deliveries = [d for d in deliveries if d.get("status") in {"PENDING", "READY_FOR_PICKUP", "PICKED_UP", "IN_TRANSIT"}]
    completed_deliveries = [d for d in deliveries if d.get("status") == "DELIVERED"]

    # Aggregate inventory by category
    cat_summary: dict[str, dict[str, Any]] = {}
    for bucket in inventory:
        cat = bucket["category"]
        entry = cat_summary.setdefault(
            cat,
            {"category": cat, "total_qty": 0, "available_qty": 0, "reserved_qty": 0, "distributed_qty": 0},
        )
        entry["total_qty"] += int(bucket.get("total_qty", 0))
        entry["available_qty"] += int(bucket.get("available_qty", 0))
        entry["reserved_qty"] += int(bucket.get("reserved_qty", 0))
        entry["distributed_qty"] += int(bucket.get("distributed_qty", 0))

    # Demand vs supply per category
    demand_by_cat: dict[str, int] = {}
    for req in open_requests:
        cat = req["category"]
        demand_by_cat[cat] = demand_by_cat.get(cat, 0) + req["remaining_need"]
    for cat, entry in cat_summary.items():
        entry["unmet_demand"] = demand_by_cat.get(cat, 0)
    for cat, demand in demand_by_cat.items():
        if cat not in cat_summary:
            cat_summary[cat] = {
                "category": cat,
                "total_qty": 0,
                "available_qty": 0,
                "reserved_qty": 0,
                "distributed_qty": 0,
                "unmet_demand": demand,
            }

    urgency_rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    priority_requests = sorted(
        open_requests,
        key=lambda r: (urgency_rank.get(r.get("urgency", "LOW"), 9), -r["remaining_need"]),
    )[:6]

    weather_eval = compute_weather_score(settings_rec.get("weather"), max_age_hours=weather_max_age)

    if user.role == "admin":
        scoped_audits = audits
    elif user.role == "shelter" and user.shelter_id:
        shelter_req_ids = {r["request_id"] for r in requests if r.get("shelter_id") == user.shelter_id}
        scoped_audits = [
            a for a in audits
            if a.get("target_id") in shelter_req_ids or a.get("actor_id") == user.user_id
        ][:8]
    else:
        scoped_audits = [a for a in audits if a.get("actor_id") == user.user_id][:8]

    runtime = get_settings()
    return ok(
        {
            "app_mode": runtime.app_mode,
            "demo_mode": runtime.is_demo,
            "role": user.role,
            "metrics": {
                "total_donations_count": len(donations),
                "total_donated_units": total_donated,
                "available_inventory_units": total_available,
                "reserved_inventory_units": total_reserved,
                "distributed_units": total_distributed,
                "total_shelters": len(shelters),
                "shelters_requesting_support": len(shelters_requesting),
                "open_requests_count": len(open_requests),
                "urgent_requests_count": len(urgent_requests),
                "stale_requests_count": len(stale_requests),
                "active_deliveries_count": len(active_deliveries),
                "completed_deliveries_count": len(completed_deliveries),
            },
            "weather": weather_eval,
            "inventory_summary": sorted(cat_summary.values(), key=lambda x: x["category"]),
            "priority_requests": priority_requests,
            "recent_activities": scoped_audits,
            "distribution_stats": {
                "fulfillment_rate_pct": round(
                    (total_distributed / max(1, total_donated)) * 100.0, 1
                ),
                "utilization_rate_pct": round(
                    ((total_reserved + total_distributed) / max(1, total_donated)) * 100.0, 1
                ),
            },
        }
    )


def _handle_donations(method: str, path: str, body: dict[str, Any], params: dict[str, str], user: AuthUser) -> dict[str, Any]:
    store = get_store()
    # GET /api/donations
    if method == "GET" and path == "/api/donations":
        items = _list_entities("ENTITY#DONATION")
        if user.role == "donor":
            # Donors track their own donations primarily, plus clear visibility
            items = [d for d in items if d.get("donor_id") == user.user_id]
        category = params.get("category", "").strip()
        status = params.get("status", "").strip().upper()
        search = params.get("search", "").strip().lower()
        if category and category != "ALL":
            items = [d for d in items if d.get("category") == category]
        if status and status != "ALL":
            items = [d for d in items if d.get("status") == status]
        if search:
            items = [
                d
                for d in items
                if search in str(d.get("donation_id", "")).lower()
                or search in str(d.get("item_name", "")).lower()
                or search in str(d.get("donor_name", "")).lower()
                or search in str(d.get("collection_point_name", "")).lower()
            ]
        items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return ok({"items": items, "app_mode": get_settings().app_mode, "demo_mode": get_settings().is_demo})

    # POST /api/donations
    if method == "POST" and path == "/api/donations":
        require_roles(user, ("donor", "admin"))
        category = require_category(body.get("category"))
        item_name = sanitize_text(body.get("item_name"), "item_name", max_length=120)
        qty = require_positive_int(body.get("quantity"), "quantity", 1, 100_000)
        cp_id = sanitize_text(body.get("collection_point_id"), "collection_point_id", max_length=40)
        cp_raw = store.get_item(f"CP#{cp_id}", "META")
        if not cp_raw:
            raise ValidationError(f"Unknown collection point: {cp_id}")
        cp = strip_keys(cp_raw) or {}
        donor_name = sanitize_text(
            body.get("donor_name") or user.organization or user.name,
            "donor_name",
            max_length=120,
        )
        donation_date = sanitize_text(body.get("donation_date") or now_iso()[:10], "donation_date", max_length=20)
        notes = sanitize_text(body.get("notes", ""), "notes", max_length=400, required=False)

        donation_id = make_id("DON")
        donation_record = {
            "donation_id": donation_id,
            "category": category,
            "item_name": item_name,
            "quantity": qty,
            "available_qty": qty,
            "reserved_qty": 0,
            "distributed_qty": 0,
            "donor_name": donor_name,
            "donor_id": user.user_id,
            "collection_point_id": cp_id,
            "collection_point_name": cp["name"],
            "donation_date": donation_date,
            "status": "AVAILABLE",
            "notes": notes,
            "is_demo_data": get_settings().is_demo,
        }
        saved = store.create_donation_atomic(donation_record)
        store.write_audit(
            "DONATION_REGISTERED",
            user.user_id,
            user.name,
            user.role,
            "DONATION",
            donation_id,
            f"Registered {qty} {category} ({item_name}) at {cp['name']}",
        )
        return created(saved)

    match = re.match(r"^/api/donations/([A-Z0-9-]+)$", path)
    if match:
        donation_id = match.group(1)
        raw = store.get_item(f"DONATION#{donation_id}", "META")
        if not raw:
            raise NotFoundError(f"Donation {donation_id} not found")
        donation = strip_keys(raw) or {}

        if method == "GET":
            if user.role == "donor" and donation.get("donor_id") != user.user_id:
                raise ForbiddenError("Donors can only view their own donation records")
            allocs = _get_donation_allocations(donation_id)
            return ok({**donation, "allocation_history": allocs})

        if method == "PUT":
            require_roles(user, ("donor", "admin"))
            if user.role == "donor" and donation.get("donor_id") != user.user_id:
                raise ForbiddenError("You can only edit your own donations")
            if user.role == "donor" and (int(donation.get("reserved_qty", 0)) > 0 or int(donation.get("distributed_qty", 0)) > 0):
                raise ForbiddenError("Donations with reserved or distributed stock can only be modified by an NGO administrator")

            updates: dict[str, Any] = {}
            if "item_name" in body:
                updates["item_name"] = sanitize_text(body["item_name"], "item_name", max_length=120)
            if "donor_name" in body:
                updates["donor_name"] = sanitize_text(body["donor_name"], "donor_name", max_length=120)
            if "notes" in body:
                updates["notes"] = sanitize_text(body["notes"], "notes", max_length=400, required=False)

            qty_delta = 0
            if "quantity" in body:
                new_qty = require_positive_int(body["quantity"], "quantity", 1, 100_000)
                committed = int(donation.get("reserved_qty", 0)) + int(donation.get("distributed_qty", 0))
                if new_qty < committed:
                    raise ConflictError(
                        f"Cannot set quantity to {new_qty}; {committed} units are already reserved or distributed."
                    )
                qty_delta = new_qty - int(donation["quantity"])

            saved = store.adjust_donation_stock_atomic(donation, qty_delta, updates)
            store.write_audit(
                "DONATION_UPDATED",
                user.user_id,
                user.name,
                user.role,
                "DONATION",
                donation_id,
                f"Updated donation {donation_id} (qty delta: {qty_delta:+d})",
            )
            return ok(saved)

    raise NotFoundError("Donation route not found")


def _handle_collection_points(method: str, path: str, body: dict[str, Any], user: AuthUser) -> dict[str, Any]:
    store = get_store()
    if method == "GET" and path == "/api/collection-points":
        cps = _list_entities("ENTITY#COLLECTION_POINT")
        inventory = _list_entities("ENTITY#INVENTORY")
        by_cp: dict[str, dict[str, int]] = {}
        for inv in inventory:
            cp_id = inv["collection_point_id"]
            totals = by_cp.setdefault(cp_id, {"available_units": 0, "reserved_units": 0, "distributed_units": 0})
            totals["available_units"] += int(inv.get("available_qty", 0))
            totals["reserved_units"] += int(inv.get("reserved_qty", 0))
            totals["distributed_units"] += int(inv.get("distributed_qty", 0))
        enriched = [{**cp, **by_cp.get(cp["cp_id"], {"available_units": 0, "reserved_units": 0, "distributed_units": 0})} for cp in cps]
        return ok({"items": enriched})

    if method == "POST" and path == "/api/collection-points":
        require_roles(user, ("admin",))
        cp_id = make_id("CP")
        lat, lon = validate_coordinates(body.get("lat"), body.get("lon"))
        cp = {
            "cp_id": cp_id,
            "name": sanitize_text(body.get("name"), "name", max_length=120),
            "address": sanitize_text(body.get("address"), "address", max_length=220),
            "area": sanitize_text(body.get("area"), "area", max_length=80),
            "contact_person": sanitize_text(body.get("contact_person", ""), "contact_person", max_length=100, required=False),
            "contact_phone": sanitize_text(body.get("contact_phone", ""), "contact_phone", max_length=40, required=False),
            "operating_hours": sanitize_text(body.get("operating_hours", "09:00 – 18:00"), "operating_hours", max_length=60, required=False),
            "capacity": require_positive_int(body.get("capacity", 500), "capacity", 1, 100_000),
            "lat": lat,
            "lon": lon,
            "status": "ACTIVE",
            "created_at": now_iso(),
        }
        store.put_item(
            {
                "PK": f"CP#{cp_id}",
                "SK": "META",
                "GSI1PK": "ENTITY#COLLECTION_POINT",
                "GSI1SK": cp_id,
                "entity_type": "COLLECTION_POINT",
                **cp,
            },
            condition_absent=True,
        )
        store.write_audit("CP_CREATED", user.user_id, user.name, user.role, "COLLECTION_POINT", cp_id, f"Created collection point {cp['name']}")
        return created(cp)

    match = re.match(r"^/api/collection-points/([A-Z0-9-]+)$", path)
    if match and method == "PUT":
        require_roles(user, ("admin",))
        cp_id = match.group(1)
        raw = store.get_item(f"CP#{cp_id}", "META")
        if not raw:
            raise NotFoundError(f"Collection point {cp_id} not found")
        if "name" in body:
            raw["name"] = sanitize_text(body["name"], "name", max_length=120)
        if "address" in body:
            raw["address"] = sanitize_text(body["address"], "address", max_length=220)
        if "area" in body:
            raw["area"] = sanitize_text(body["area"], "area", max_length=80)
        if "contact_person" in body:
            raw["contact_person"] = sanitize_text(body["contact_person"], "contact_person", max_length=100, required=False)
        if "contact_phone" in body:
            raw["contact_phone"] = sanitize_text(body["contact_phone"], "contact_phone", max_length=40, required=False)
        if "operating_hours" in body:
            raw["operating_hours"] = sanitize_text(body["operating_hours"], "operating_hours", max_length=60, required=False)
        if "capacity" in body:
            raw["capacity"] = require_positive_int(body["capacity"], "capacity", 1, 100_000)
        if "status" in body:
            st = sanitize_text(body["status"], "status", max_length=20).upper()
            if st not in {"ACTIVE", "INACTIVE"}:
                raise ValidationError("status must be ACTIVE or INACTIVE")
            raw["status"] = st
        if "lat" in body and "lon" in body:
            raw["lat"], raw["lon"] = validate_coordinates(body["lat"], body["lon"])
        store.put_item(raw)
        return ok(strip_keys(raw) or {})

    raise NotFoundError("Collection point route not found")


def _handle_shelters(method: str, path: str, body: dict[str, Any], user: AuthUser) -> dict[str, Any]:
    store = get_store()
    settings_rec = store.get_settings_record()
    threshold = int(settings_rec.get("need_fresh_hours", DEFAULT_NEED_FRESH_HOURS))

    if method == "GET" and path == "/api/shelters":
        shelters = _list_entities("ENTITY#SHELTER")
        reqs = [_enrich_request(r, threshold) for r in store.query_gsi("GSI1", "ENTITY#REQUEST", limit=300)]
        by_shelter: dict[str, list[dict[str, Any]]] = {}
        for req in reqs:
            by_shelter.setdefault(req["shelter_id"], []).append(req)
        enriched = []
        for s in shelters:
            s_reqs = by_shelter.get(s["shelter_id"], [])
            open_reqs = [r for r in s_reqs if r["status"] not in {"FULFILLED", "CANCELLED"} and r["remaining_need"] > 0]
            enriched.append(
                {
                    **s,
                    "open_requests_count": len(open_reqs),
                    "stale_requests_count": sum(1 for r in open_reqs if r["freshness"]["is_stale"]),
                    "requests": s_reqs,
                }
            )
        return ok({"items": enriched})

    if method == "POST" and path == "/api/shelters":
        require_roles(user, ("admin", "shelter"))
        shelter_id = make_id("SHL")
        lat, lon = validate_coordinates(body.get("lat", 28.6139), body.get("lon", 77.2090))
        people = require_positive_int(body.get("people_needing_support"), "people_needing_support", 1, 50_000)
        capacity = require_positive_int(body.get("capacity", max(people, 50)), "capacity", 1, 50_000)
        shelter = {
            "shelter_id": shelter_id,
            "name": sanitize_text(body.get("name"), "name", max_length=120),
            "address": sanitize_text(body.get("address"), "address", max_length=240),
            "area": sanitize_text(body.get("area"), "area", max_length=80),
            "contact_name": sanitize_text(body.get("contact_name", user.name), "contact_name", max_length=100),
            "contact_phone": sanitize_text(body.get("contact_phone", ""), "contact_phone", max_length=40, required=False),
            "people_needing_support": people,
            "capacity": capacity,
            "current_supplies": {},
            "verification_status": "VERIFIED" if user.role == "admin" else "PENDING_REVIEW",
            "lat": lat,
            "lon": lon,
            "created_at": now_iso(),
            "updated_at": now_iso(),
        }
        store.put_item(
            {
                "PK": f"SHELTER#{shelter_id}",
                "SK": "PROFILE",
                "GSI1PK": "ENTITY#SHELTER",
                "GSI1SK": f"{shelter['area']}#{shelter_id}",
                "entity_type": "SHELTER",
                **shelter,
            },
            condition_absent=True,
        )
        store.write_audit("SHELTER_REGISTERED", user.user_id, user.name, user.role, "SHELTER", shelter_id, f"Registered shelter {shelter['name']}")
        return created(shelter)

    match = re.match(r"^/api/shelters/([A-Z0-9-]+)$", path)
    if match and method == "PUT":
        require_roles(user, ("admin", "shelter"))
        shelter_id = match.group(1)
        if user.role == "shelter" and user.shelter_id and user.shelter_id != shelter_id:
            raise ForbiddenError("Shelters can only update their own profile")
        raw = store.get_item(f"SHELTER#{shelter_id}", "PROFILE")
        if not raw:
            raise NotFoundError(f"Shelter {shelter_id} not found")
        if "name" in body:
            raw["name"] = sanitize_text(body["name"], "name", max_length=120)
        if "address" in body:
            raw["address"] = sanitize_text(body["address"], "address", max_length=240)
        if "area" in body:
            raw["area"] = sanitize_text(body["area"], "area", max_length=80)
            raw["GSI1SK"] = f"{raw['area']}#{shelter_id}"
        if "people_needing_support" in body:
            raw["people_needing_support"] = require_positive_int(body["people_needing_support"], "people_needing_support", 1, 50_000)
        if "contact_phone" in body:
            raw["contact_phone"] = sanitize_text(body["contact_phone"], "contact_phone", max_length=40, required=False)
        if "verification_status" in body and user.role == "admin":
            st = sanitize_text(body["verification_status"], "verification_status", max_length=30).upper()
            if st not in {"VERIFIED", "PENDING_REVIEW", "SUSPENDED"}:
                raise ValidationError("Invalid verification_status")
            raw["verification_status"] = st
        raw["updated_at"] = now_iso()
        store.put_item(raw)
        return ok(strip_keys(raw) or {})

    raise NotFoundError("Shelter route not found")


def _handle_requests(method: str, path: str, body: dict[str, Any], params: dict[str, str], user: AuthUser) -> dict[str, Any]:
    store = get_store()
    settings_rec = store.get_settings_record()
    threshold = int(settings_rec.get("need_fresh_hours", DEFAULT_NEED_FRESH_HOURS))

    if method == "GET" and path == "/api/requests":
        items = [_enrich_request(r, threshold) for r in store.query_gsi("GSI1", "ENTITY#REQUEST", limit=300)]
        shelter_id = params.get("shelter_id", "").strip()
        if shelter_id:
            items = [r for r in items if r.get("shelter_id") == shelter_id]
        status = params.get("status", "").strip().upper()
        if status and status != "ALL":
            items = [r for r in items if r.get("status") == status]
        items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return ok({"items": items, "need_fresh_hours": threshold})

    if method == "POST" and path == "/api/requests":
        require_roles(user, ("shelter", "admin"))
        shelter_id = sanitize_text(body.get("shelter_id") or user.shelter_id or "", "shelter_id", max_length=40)
        if user.role == "shelter" and user.shelter_id and user.shelter_id != shelter_id:
            raise ForbiddenError("Shelters can only submit requests for their own shelter")
        shelter_raw = store.get_item(f"SHELTER#{shelter_id}", "PROFILE")
        if not shelter_raw:
            raise ValidationError(f"Unknown shelter: {shelter_id}")
        shelter = strip_keys(shelter_raw) or {}

        category = require_category(body.get("category"))
        required_qty = require_positive_int(body.get("required_qty"), "required_qty", 1, 100_000)
        current_stock = require_non_negative_int(body.get("current_stock", 0), "current_stock", 100_000)
        people = require_positive_int(
            body.get("people_needing_support", shelter.get("people_needing_support", 1)),
            "people_needing_support",
            1,
            50_000,
        )
        urgency = require_urgency(body.get("urgency", "MEDIUM"))
        notes = sanitize_text(body.get("notes", ""), "notes", max_length=400, required=False)
        ts = now_iso()
        req_id = make_id("REQ")
        req = {
            "request_id": req_id,
            "shelter_id": shelter_id,
            "shelter_name": shelter["name"],
            "category": category,
            "required_qty": required_qty,
            "current_stock": current_stock,
            "allocated_qty": 0,
            "fulfilled_qty": 0,
            "people_needing_support": people,
            "urgency": urgency,
            "status": "OPEN",
            "notes": notes,
            "needs_reconfirmation": False,
            "created_at": ts,
            "last_confirmed_at": ts,
            "updated_at": ts,
        }
        store.put_item(
            {
                "PK": f"REQUEST#{req_id}",
                "SK": "META",
                "GSI1PK": "ENTITY#REQUEST",
                "GSI1SK": f"OPEN#{urgency}#{req_id}",
                "GSI2PK": f"SHELTER#{shelter_id}",
                "GSI2SK": f"REQUEST#{ts}#{req_id}",
                "entity_type": "REQUEST",
                **req,
            },
            condition_absent=True,
        )
        store.write_audit(
            "REQUEST_SUBMITTED",
            user.user_id,
            user.name,
            user.role,
            "REQUEST",
            req_id,
            f"{shelter['name']} requested {required_qty} {category} ({urgency})",
        )
        if urgency == "CRITICAL":
            publish_notification(
                subject=f"CRITICAL Shelter Request: {shelter['name']} needs {required_qty} {category}",
                message=f"Request {req_id} submitted by {shelter['name']} for {people} people. Run WarmMatch to prioritize.",
            )
        return created(_enrich_request(req, threshold))

    match_reconfirm = re.match(r"^/api/requests/([A-Z0-9-]+)/reconfirm$", path)
    if match_reconfirm and method == "POST":
        require_roles(user, ("shelter", "admin"))
        req_id = match_reconfirm.group(1)
        raw = store.get_item(f"REQUEST#{req_id}", "META")
        if not raw:
            raise NotFoundError(f"Request {req_id} not found")
        if user.role == "shelter" and user.shelter_id and raw.get("shelter_id") != user.shelter_id:
            raise ForbiddenError("You can only reconfirm your own shelter's requests")
        ts = now_iso()
        if "required_qty" in body:
            new_req = require_positive_int(body["required_qty"], "required_qty", 1, 100_000)
            committed = int(raw.get("allocated_qty", 0)) + int(raw.get("fulfilled_qty", 0))
            if new_req < committed:
                raise ConflictError(f"required_qty cannot be lower than already allocated/fulfilled ({committed})")
            raw["required_qty"] = new_req
        if "urgency" in body:
            raw["urgency"] = require_urgency(body["urgency"])
        raw["last_confirmed_at"] = ts
        raw["needs_reconfirmation"] = False
        raw["updated_at"] = ts
        raw["GSI1SK"] = f"{raw['status']}#{raw['urgency']}#{req_id}"
        store.put_item(raw)
        store.write_audit(
            "REQUEST_RECONFIRMED",
            user.user_id,
            user.name,
            user.role,
            "REQUEST",
            req_id,
            f"NeedFresh reconfirmation completed for {raw.get('shelter_name')}",
        )
        return ok(_enrich_request(raw, threshold))

    match_req = re.match(r"^/api/requests/([A-Z0-9-]+)$", path)
    if match_req and method == "PUT":
        require_roles(user, ("shelter", "admin"))
        req_id = match_req.group(1)
        raw = store.get_item(f"REQUEST#{req_id}", "META")
        if not raw:
            raise NotFoundError(f"Request {req_id} not found")
        if user.role == "shelter" and user.shelter_id and raw.get("shelter_id") != user.shelter_id:
            raise ForbiddenError("You can only update your own shelter's requests")
        if "required_qty" in body:
            new_req = require_positive_int(body["required_qty"], "required_qty", 1, 100_000)
            committed = int(raw.get("allocated_qty", 0)) + int(raw.get("fulfilled_qty", 0))
            if new_req < committed:
                raise ConflictError(f"required_qty cannot be less than allocated/fulfilled ({committed})")
            raw["required_qty"] = new_req
        if "current_stock" in body:
            raw["current_stock"] = require_non_negative_int(body["current_stock"], "current_stock", 100_000)
        if "people_needing_support" in body:
            raw["people_needing_support"] = require_positive_int(body["people_needing_support"], "people_needing_support", 1, 50_000)
        if "urgency" in body:
            raw["urgency"] = require_urgency(body["urgency"])
        if "notes" in body:
            raw["notes"] = sanitize_text(body["notes"], "notes", max_length=400, required=False)
        ts = now_iso()
        raw["last_confirmed_at"] = ts
        raw["needs_reconfirmation"] = False
        raw["updated_at"] = ts
        raw["GSI1SK"] = f"{raw['status']}#{raw['urgency']}#{req_id}"
        store.put_item(raw)
        store.write_audit("REQUEST_UPDATED", user.user_id, user.name, user.role, "REQUEST", req_id, f"Updated request {req_id}")
        return ok(_enrich_request(raw, threshold))

    raise NotFoundError("Request route not found")


def _handle_warmmatch(method: str, path: str, body: dict[str, Any], user: AuthUser) -> dict[str, Any]:
    store = get_store()

    if method == "POST" and path == "/api/needfresh/run":
        require_roles(user, ("admin",))
        result = run_freshness_check()
        return ok(result)

    if method == "POST" and path == "/api/warmmatch/run":
        require_roles(user, ("admin",))
        settings_rec = store.get_settings_record()
        weights = settings_rec.get("weights")
        if "weights" in body and body["weights"]:
            weights = validate_scoring_weights(body["weights"])
        threshold = int(settings_rec.get("need_fresh_hours", DEFAULT_NEED_FRESH_HOURS))
        weather_max_age = int(settings_rec.get("weather_max_age_hours", DEFAULT_WEATHER_MAX_AGE_HOURS))
        weather = settings_rec.get("weather")

        requests = _list_entities("ENTITY#REQUEST")
        shelters = _list_entities("ENTITY#SHELTER")
        donations = _list_entities("ENTITY#DONATION")
        cps = _list_entities("ENTITY#COLLECTION_POINT")

        result = run_warmmatch(
            requests=requests,
            shelters=shelters,
            donations=donations,
            collection_points=cps,
            weights=weights,
            weather=weather,
            need_fresh_hours=threshold,
            weather_max_age_hours=weather_max_age,
        )
        store.write_audit(
            "WARMMATCH_RUN",
            user.user_id,
            user.name,
            user.role,
            "WARMMATCH",
            "ENGINE",
            f"Evaluated {result['summary']['total_evaluated_requests']} requests; generated {result['summary']['recommendations_count']} recommendations ({result['summary']['total_recommended_units']} units).",
        )
        return ok(result)

    if method == "GET" and path == "/api/allocations":
        require_roles(user, ("admin", "shelter", "donor"))
        allocs = _list_entities("ENTITY#ALLOCATION")
        if user.role == "shelter" and user.shelter_id:
            allocs = [a for a in allocs if a.get("shelter_id") == user.shelter_id]
        elif user.role == "donor":
            donor_dons = {
                d["donation_id"] for d in _list_entities("ENTITY#DONATION") if d.get("donor_id") == user.user_id
            }
            allocs = [a for a in allocs if a.get("donation_id") in donor_dons]
        allocs.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return ok({"items": allocs})

    if method == "POST" and path == "/api/allocations/approve":
        require_roles(user, ("admin",))
        request_id = sanitize_text(body.get("request_id"), "request_id", max_length=40)
        donation_id = sanitize_text(body.get("donation_id"), "donation_id", max_length=40)
        qty = require_positive_int(body.get("quantity"), "quantity", 1, 100_000)
        priority_score = require_float_range(body.get("priority_score", 0.0), "priority_score", 0.0, 100.0)
        explanation = sanitize_text(body.get("explanation", "Approved by NGO administrator"), "explanation", max_length=500, required=False)

        req_raw = store.get_item(f"REQUEST#{request_id}", "META")
        don_raw = store.get_item(f"DONATION#{donation_id}", "META")
        if not req_raw:
            raise NotFoundError(f"Request {request_id} not found")
        if not don_raw:
            raise NotFoundError(f"Donation {donation_id} not found")
        if req_raw["category"] != don_raw["category"]:
            raise ValidationError(
                f"Category mismatch: donation is {don_raw['category']} but request needs {req_raw['category']}"
            )

        settings_rec = store.get_settings_record()
        freshness = evaluate_freshness(req_raw, max_age_hours=int(settings_rec.get("need_fresh_hours", DEFAULT_NEED_FRESH_HOURS)))
        if freshness["is_stale"]:
            raise ConflictError(f"NeedFresh guard blocked approval: {freshness['message']}")

        alloc_id = make_id("ALC")
        delivery_id = make_id("DEL")
        ts = now_iso()
        alloc_item = {
            "allocation_id": alloc_id,
            "request_id": request_id,
            "shelter_id": req_raw["shelter_id"],
            "shelter_name": req_raw["shelter_name"],
            "donation_id": donation_id,
            "collection_point_id": don_raw["collection_point_id"],
            "collection_point_name": don_raw["collection_point_name"],
            "category": don_raw["category"],
            "allocated_qty": qty,
            "priority_score": round(priority_score, 2),
            "explanation": explanation,
            "approved_by": user.name,
            "delivery_id": delivery_id,
            "created_at": ts,
        }

        # Atomic StockLock reservation — revalidates donation + inventory + request remaining need!
        store.reserve_stock_lock(
            allocation_id=alloc_id,
            donation_id=donation_id,
            request_id=request_id,
            category=don_raw["category"],
            cp_id=don_raw["collection_point_id"],
            qty=qty,
            allocation_item=alloc_item,
            is_new_allocation=True,
        )

        # Create ready-to-assign delivery task with privacy-preserving Proof of Warmth QR token
        delivery_item = {
            "PK": f"DELIVERY#{delivery_id}",
            "SK": "META",
            "GSI1PK": "ENTITY#DELIVERY",
            "GSI1SK": f"PENDING#{ts}#{delivery_id}",
            "entity_type": "DELIVERY",
            "delivery_id": delivery_id,
            "allocation_id": alloc_id,
            "donation_id": donation_id,
            "request_id": request_id,
            "shelter_id": req_raw["shelter_id"],
            "shelter_name": req_raw["shelter_name"],
            "collection_point_id": don_raw["collection_point_id"],
            "collection_point_name": don_raw["collection_point_name"],
            "category": don_raw["category"],
            "quantity": qty,
            "volunteer_id": None,
            "volunteer_name": None,
            "status": "PENDING",
            "qr_token": generate_qr_payload(delivery_id),
            "pickup_at": None,
            "delivered_at": None,
            "verification": None,
            "created_at": ts,
            "updated_at": ts,
        }
        store.put_item(delivery_item, condition_absent=True)
        store.add_delivery_audit(delivery_id, "CREATED", user.name, user.role, f"Created from approved allocation {alloc_id} ({qty} {don_raw['category']})")
        store.write_audit(
            "ALLOCATION_APPROVED",
            user.user_id,
            user.name,
            user.role,
            "ALLOCATION",
            alloc_id,
            f"StockLock reserved {qty} {don_raw['category']} from {donation_id} for {req_raw['shelter_name']} (Delivery {delivery_id})",
        )
        publish_notification(
            subject=f"WarmRoute Allocation Approved: {qty} {don_raw['category']} → {req_raw['shelter_name']}",
            message=f"Delivery {delivery_id} is now open for volunteer pickup at {don_raw['collection_point_name']}.",
        )
        return created({"allocation": alloc_item, "delivery": strip_keys(delivery_item)})

    if method == "POST" and path == "/api/allocations/reject":
        require_roles(user, ("admin",))
        request_id = sanitize_text(body.get("request_id"), "request_id", max_length=40)
        donation_id = sanitize_text(body.get("donation_id", ""), "donation_id", max_length=40, required=False)
        reason = sanitize_text(body.get("reason", "Deferred by NGO administrator"), "reason", max_length=300)
        qty = require_non_negative_int(body.get("quantity", 0), "quantity", 100_000)

        req_raw = store.get_item(f"REQUEST#{request_id}", "META")
        if not req_raw:
            raise NotFoundError(f"Request {request_id} not found")
        alloc_id = make_id("ALC")
        ts = now_iso()
        record = {
            "PK": f"ALLOCATION#{alloc_id}",
            "SK": "META",
            "GSI1PK": "ENTITY#ALLOCATION",
            "GSI1SK": f"REJECTED#{ts}#{alloc_id}",
            "GSI2PK": f"REQUEST#{request_id}",
            "GSI2SK": f"ALLOC#{ts}#{alloc_id}",
            "entity_type": "ALLOCATION",
            "allocation_id": alloc_id,
            "request_id": request_id,
            "shelter_id": req_raw["shelter_id"],
            "shelter_name": req_raw["shelter_name"],
            "donation_id": donation_id or None,
            "category": req_raw["category"],
            "allocated_qty": qty,
            "status": "REJECTED",
            "decision_reason": reason,
            "approved_by": user.name,
            "created_at": ts,
            "updated_at": ts,
        }
        store.put_item(record)
        store.write_audit("ALLOCATION_REJECTED", user.user_id, user.name, user.role, "ALLOCATION", alloc_id, f"Rejected recommendation for {req_raw['shelter_name']}: {reason}")
        return created(strip_keys(record) or {})

    raise NotFoundError("WarmMatch route not found")


def _handle_deliveries(method: str, path: str, body: dict[str, Any], params: dict[str, str], user: AuthUser) -> dict[str, Any]:
    store = get_store()

    if method == "GET" and path == "/api/deliveries":
        items = _list_entities("ENTITY#DELIVERY")
        visible = _filter_deliveries_for_user(items, user)
        status = params.get("status", "").strip().upper()
        if status and status != "ALL":
            visible = [d for d in visible if d.get("status") == status]
        visible.sort(key=lambda x: x.get("updated_at", ""), reverse=True)
        return ok({"items": visible})

    if method == "POST" and path == "/api/deliveries":
        require_roles(user, ("admin",))
        request_id = sanitize_text(body.get("request_id"), "request_id", max_length=40)
        donation_id = sanitize_text(body.get("donation_id"), "donation_id", max_length=40)
        qty = require_positive_int(body.get("quantity"), "quantity", 1, 100_000)
        req_raw = store.get_item(f"REQUEST#{request_id}", "META")
        don_raw = store.get_item(f"DONATION#{donation_id}", "META")
        if not req_raw or not don_raw:
            raise NotFoundError("Request or donation not found")
        if req_raw["category"] != don_raw["category"]:
            raise ValidationError("Donation category must match request category")
        alloc_id = make_id("ALC")
        delivery_id = make_id("DEL")
        ts = now_iso()
        alloc_item = {
            "allocation_id": alloc_id,
            "request_id": request_id,
            "shelter_id": req_raw["shelter_id"],
            "shelter_name": req_raw["shelter_name"],
            "donation_id": donation_id,
            "collection_point_id": don_raw["collection_point_id"],
            "collection_point_name": don_raw["collection_point_name"],
            "category": don_raw["category"],
            "allocated_qty": qty,
            "priority_score": 0.0,
            "explanation": "Manual delivery created by NGO administrator",
            "approved_by": user.name,
            "delivery_id": delivery_id,
            "created_at": ts,
        }
        store.reserve_stock_lock(
            allocation_id=alloc_id,
            donation_id=donation_id,
            request_id=request_id,
            category=don_raw["category"],
            cp_id=don_raw["collection_point_id"],
            qty=qty,
            allocation_item=alloc_item,
            is_new_allocation=True,
        )
        volunteer_id = sanitize_text(body.get("volunteer_id", ""), "volunteer_id", max_length=60, required=False) or None
        volunteer_name = sanitize_text(body.get("volunteer_name", ""), "volunteer_name", max_length=120, required=False) or None
        status = "READY_FOR_PICKUP" if volunteer_id else "PENDING"
        delivery_item = {
            "PK": f"DELIVERY#{delivery_id}",
            "SK": "META",
            "GSI1PK": "ENTITY#DELIVERY",
            "GSI1SK": f"{status}#{ts}#{delivery_id}",
            "entity_type": "DELIVERY",
            "delivery_id": delivery_id,
            "allocation_id": alloc_id,
            "donation_id": donation_id,
            "request_id": request_id,
            "shelter_id": req_raw["shelter_id"],
            "shelter_name": req_raw["shelter_name"],
            "collection_point_id": don_raw["collection_point_id"],
            "collection_point_name": don_raw["collection_point_name"],
            "category": don_raw["category"],
            "quantity": qty,
            "volunteer_id": volunteer_id,
            "volunteer_name": volunteer_name,
            "status": status,
            "qr_token": generate_qr_payload(delivery_id),
            "pickup_at": None,
            "delivered_at": None,
            "verification": None,
            "created_at": ts,
            "updated_at": ts,
        }
        if volunteer_id:
            delivery_item["GSI2PK"] = f"VOLUNTEER#{volunteer_id}"
            delivery_item["GSI2SK"] = f"DELIVERY#{ts}#{delivery_id}"
        store.put_item(delivery_item, condition_absent=True)
        store.add_delivery_audit(delivery_id, "CREATED", user.name, user.role, f"Manual delivery of {qty} {don_raw['category']}")
        store.write_audit("DELIVERY_CREATED", user.user_id, user.name, user.role, "DELIVERY", delivery_id, f"Created delivery {delivery_id} ({qty} {don_raw['category']})")
        return created(strip_keys(delivery_item) or {})

    # Actions on specific delivery
    m_accept = re.match(r"^/api/deliveries/([A-Z0-9-]+)/accept$", path)
    if m_accept and method == "POST":
        require_roles(user, ("volunteer", "admin"))
        delivery_id = m_accept.group(1)
        vol_id = user.user_id
        vol_name = user.name
        if user.role == "admin" and body.get("volunteer_id"):
            vol_id = sanitize_text(body["volunteer_id"], "volunteer_id", max_length=60)
            vol_name = sanitize_text(body.get("volunteer_name", vol_id), "volunteer_name", max_length=120)
        claimed = store.claim_delivery_lock(delivery_id, vol_id, vol_name)
        store.add_delivery_audit(delivery_id, "ASSIGNED", user.name, user.role, f"Assigned to {vol_name}")
        store.write_audit("DELIVERY_ASSIGNED", user.user_id, user.name, user.role, "DELIVERY", delivery_id, f"Assigned delivery {delivery_id} to {vol_name}")
        return ok(claimed)

    m_status = re.match(r"^/api/deliveries/([A-Z0-9-]+)/status$", path)
    if m_status and method == "POST":
        require_roles(user, ("volunteer", "admin"))
        delivery_id = m_status.group(1)
        raw = store.get_item(f"DELIVERY#{delivery_id}", "META")
        if not raw:
            raise NotFoundError(f"Delivery {delivery_id} not found")
        if user.role == "volunteer" and raw.get("volunteer_id") != user.user_id:
            raise ForbiddenError("Only the assigned volunteer or an NGO admin can update delivery status")
        new_status = sanitize_text(body.get("status"), "status", max_length=30).upper()
        if new_status not in VALID_DELIVERY_STATUSES:
            raise ValidationError(f"Invalid status: {new_status}")
        if new_status == "DELIVERED":
            raise ValidationError("Use /verify with Proof of Warmth QR token to complete delivery")
        current = raw["status"]
        if new_status not in ALLOWED_DELIVERY_TRANSITIONS.get(current, set()):
            raise ConflictError(f"Cannot transition delivery from {current} to {new_status}")

        ts = now_iso()
        if new_status == "CANCELLED":
            store.release_stock_lock(
                donation_id=raw["donation_id"],
                request_id=raw["request_id"],
                category=raw["category"],
                cp_id=raw["collection_point_id"],
                qty=int(raw["quantity"]),
                delivery_id=delivery_id,
                allocation_id=raw.get("allocation_id"),
                cancel_reason=sanitize_text(body.get("note", "Delivery cancelled"), "note", max_length=250, required=False),
            )
            store.add_delivery_audit(delivery_id, "CANCELLED", user.name, user.role, sanitize_text(body.get("note", "Stock released back to inventory"), "note", max_length=250, required=False))
            store.write_audit("DELIVERY_CANCELLED", user.user_id, user.name, user.role, "DELIVERY", delivery_id, f"Cancelled delivery {delivery_id} and released {raw['quantity']} units")
            return ok(strip_keys(store.get_item(f"DELIVERY#{delivery_id}", "META")) or {})

        raw["status"] = new_status
        raw["updated_at"] = ts
        raw["GSI1SK"] = f"{new_status}#{ts}#{delivery_id}"
        if new_status == "PICKED_UP":
            raw["pickup_at"] = ts
        store.put_item(raw)
        note = sanitize_text(body.get("note", f"Status updated to {new_status}"), "note", max_length=250, required=False)
        store.add_delivery_audit(delivery_id, new_status, user.name, user.role, note)
        store.write_audit(f"DELIVERY_{new_status}", user.user_id, user.name, user.role, "DELIVERY", delivery_id, note)
        return ok(strip_keys(raw) or {})

    m_verify = re.match(r"^/api/deliveries/([A-Z0-9-]+)/verify$", path)
    if m_verify and method == "POST":
        require_roles(user, ("volunteer", "shelter", "admin"))
        delivery_id = m_verify.group(1)
        raw = store.get_item(f"DELIVERY#{delivery_id}", "META")
        if not raw:
            raise NotFoundError(f"Delivery {delivery_id} not found")
        if user.role == "volunteer" and raw.get("volunteer_id") != user.user_id:
            raise ForbiddenError("Only the assigned volunteer can confirm delivery")
        if user.role == "shelter" and (not user.shelter_id or raw.get("shelter_id") != user.shelter_id):
            raise ForbiddenError("Shelters can only confirm their own incoming deliveries")

        token = sanitize_text(body.get("qr_token"), "qr_token", max_length=120)
        if not verify_qr_payload(delivery_id, token):
            raise ValidationError("Invalid Proof of Warmth QR token for this delivery")

        note = sanitize_text(body.get("note", "Supplies inspected and confirmed received."), "note", max_length=250, required=False)
        evidence_key = _validate_evidence_key(delivery_id, body.get("evidence_key"))
        ts = now_iso()
        verification = {
            "method": "QR_TOKEN",
            "verified_at": ts,
            "verified_by": user.name,
            "recipient_role": user.role,
            "note": note,
            "evidence_key": evidence_key,
        }
        store.commit_delivery_lock(strip_keys(raw) or {}, verification)
        store.add_delivery_audit(delivery_id, "DELIVERED", user.name, user.role, f"Proof of Warmth QR verified: {note}")
        store.write_audit(
            "DELIVERY_VERIFIED",
            user.user_id,
            user.name,
            user.role,
            "DELIVERY",
            delivery_id,
            f"Verified delivery of {raw['quantity']} {raw['category']} to {raw['shelter_name']}",
        )
        publish_notification(
            subject=f"WarmRoute Verified Delivery: {raw['quantity']} {raw['category']} delivered",
            message=f"Proof of Warmth completed for {delivery_id} at {raw['shelter_name']} by {user.name}.",
        )
        return ok(strip_keys(store.get_item(f"DELIVERY#{delivery_id}", "META")) or {})

    m_ev = re.match(r"^/api/deliveries/([A-Z0-9-]+)/evidence-url$", path)
    if m_ev and method == "POST":
        require_roles(user, ("volunteer", "shelter", "admin"))
        delivery_id = m_ev.group(1)
        raw = store.get_item(f"DELIVERY#{delivery_id}", "META")
        if not raw:
            raise NotFoundError(f"Delivery {delivery_id} not found")
        if user.role == "volunteer" and raw.get("volunteer_id") != user.user_id:
            raise ForbiddenError("Only the assigned volunteer can request an evidence upload URL")
        if user.role == "shelter" and (not user.shelter_id or raw.get("shelter_id") != user.shelter_id):
            raise ForbiddenError("Shelters can only request evidence upload URLs for their own deliveries")
        filename = sanitize_text(body.get("filename"), "filename", max_length=120)
        content_type = sanitize_text(body.get("content_type"), "content_type", max_length=60)
        return ok(create_evidence_upload_url(delivery_id, filename, content_type))

    m_get = re.match(r"^/api/deliveries/([A-Z0-9-]+)$", path)
    if m_get and method == "GET":
        delivery_id = m_get.group(1)
        raw = store.get_item(f"DELIVERY#{delivery_id}", "META")
        if not raw:
            raise NotFoundError(f"Delivery {delivery_id} not found")
        clean = strip_keys(raw) or {}
        if not _filter_deliveries_for_user([clean], user):
            raise ForbiddenError("You do not have permission to view this delivery")
        audit_rows = [
            strip_keys(a) or {}
            for a in store.query_pk(f"DELIVERY#{delivery_id}", "AUDIT#", scan_forward=True)
        ]
        return ok({**clean, "audit_history": audit_rows})

    raise NotFoundError("Delivery route not found")


def _handle_reports_and_settings(method: str, path: str, body: dict[str, Any], params: dict[str, str], user: AuthUser) -> dict[str, Any]:
    store = get_store()

    if method == "GET" and path == "/api/inventory":
        items = _list_entities("ENTITY#INVENTORY")
        items.sort(key=lambda x: (x["category"], x["collection_point_id"]))
        return ok({"items": items})

    if method == "GET" and path == "/api/routewise":
        cps = _list_entities("ENTITY#COLLECTION_POINT")
        shelters = _list_entities("ENTITY#SHELTER")
        deliveries = _list_entities("ENTITY#DELIVERY")
        radius = require_float_range(params.get("radius_km", 10.0), "radius_km", 1.0, 100.0)
        clusters = group_delivery_routes(cps, shelters, deliveries, radius_km=radius)
        return ok({"radius_km": radius, "clusters": clusters})

    if method == "GET" and path == "/api/audit-logs":
        require_roles(user, ("admin",))
        limit = require_positive_int(params.get("limit", 50), "limit", 1, 200)
        rows = [strip_keys(a) or {} for a in store.query_gsi("GSI1", "ENTITY#AUDIT", scan_forward=False, limit=limit)]
        return ok({"items": rows})

    if method == "GET" and path == "/api/reports/summary":
        donations = _list_entities("ENTITY#DONATION")
        requests = _list_entities("ENTITY#REQUEST")
        deliveries = _list_entities("ENTITY#DELIVERY")
        shelters = _list_entities("ENTITY#SHELTER")

        by_cat: dict[str, dict[str, Any]] = {}
        for d in donations:
            cat = d["category"]
            row = by_cat.setdefault(
                cat, {"category": cat, "donated": 0, "available": 0, "reserved": 0, "distributed": 0, "requested": 0, "fulfilled": 0}
            )
            row["donated"] += int(d.get("quantity", 0))
            row["available"] += int(d.get("available_qty", 0))
            row["reserved"] += int(d.get("reserved_qty", 0))
            row["distributed"] += int(d.get("distributed_qty", 0))
        for r in requests:
            cat = r["category"]
            row = by_cat.setdefault(
                cat, {"category": cat, "donated": 0, "available": 0, "reserved": 0, "distributed": 0, "requested": 0, "fulfilled": 0}
            )
            row["requested"] += int(r.get("required_qty", 0))
            row["fulfilled"] += int(r.get("fulfilled_qty", 0))

        shelter_impact = []
        for s in shelters:
            s_dlv = [d for d in deliveries if d.get("shelter_id") == s["shelter_id"] and d.get("status") == "DELIVERED"]
            s_req = [r for r in requests if r.get("shelter_id") == s["shelter_id"]]
            shelter_impact.append(
                {
                    "shelter_id": s["shelter_id"],
                    "shelter_name": s["name"],
                    "area": s["area"],
                    "people_needing_support": int(s.get("people_needing_support", 0)),
                    "total_requested": sum(int(r.get("required_qty", 0)) for r in s_req),
                    "total_delivered": sum(int(d.get("quantity", 0)) for d in s_dlv),
                    "verified_deliveries": len(s_dlv),
                }
            )

        runtime = get_settings()
        return ok(
            {
                "app_mode": runtime.app_mode,
                "demo_mode": runtime.is_demo,
                "category_breakdown": sorted(by_cat.values(), key=lambda x: x["category"]),
                "shelter_impact": sorted(shelter_impact, key=lambda x: -x["people_needing_support"]),
                "totals": {
                    "donated_units": sum(int(d.get("quantity", 0)) for d in donations),
                    "distributed_units": sum(int(d.get("distributed_qty", 0)) for d in donations),
                    "reserved_units": sum(int(d.get("reserved_qty", 0)) for d in donations),
                    "available_units": sum(int(d.get("available_qty", 0)) for d in donations),
                    "verified_deliveries": sum(1 for d in deliveries if d.get("status") == "DELIVERED"),
                    "people_covered_by_active_shelters": sum(int(s.get("people_needing_support", 0)) for s in shelters),
                },
            }
        )

    if method == "GET" and path == "/api/settings":
        rec = store.get_settings_record()
        weather_eval = compute_weather_score(
            rec.get("weather"),
            max_age_hours=int(rec.get("weather_max_age_hours", DEFAULT_WEATHER_MAX_AGE_HOURS)),
        )
        probe_live = params.get("probe", "").strip().lower() in {"1", "true", "yes"}
        return ok({**rec, "weather_evaluation": weather_eval, "integrations": get_integration_status(probe_live=probe_live)})

    if method == "PUT" and path == "/api/settings":
        require_roles(user, ("admin",))
        updates: dict[str, Any] = {}
        if "weights" in body:
            updates["weights"] = validate_scoring_weights(body["weights"])
        if "need_fresh_hours" in body:
            updates["need_fresh_hours"] = require_positive_int(body["need_fresh_hours"], "need_fresh_hours", 1, 720)
        if "weather_max_age_hours" in body:
            updates["weather_max_age_hours"] = require_positive_int(body["weather_max_age_hours"], "weather_max_age_hours", 1, 168)
        if "weather" in body and isinstance(body["weather"], dict):
            w = body["weather"]
            temp_val = w.get("temperature_c")
            min_val = w.get("min_temp_c", temp_val)
            chill_val = w.get("wind_chill_c", temp_val)
            updates["weather"] = {
                "city": sanitize_text(w.get("city", ""), "weather.city", max_length=80, required=bool(w.get("verified", False))),
                "temperature_c": require_float_range(temp_val, "weather.temperature_c", -40.0, 50.0) if temp_val not in (None, "") else None,
                "min_temp_c": require_float_range(min_val, "weather.min_temp_c", -40.0, 50.0) if min_val not in (None, "") else None,
                "wind_chill_c": require_float_range(chill_val, "weather.wind_chill_c", -50.0, 50.0) if chill_val not in (None, "") else None,
                "condition": sanitize_text(w.get("condition", ""), "weather.condition", max_length=80, required=False),
                "source": sanitize_text(w.get("source", ""), "weather.source", max_length=120, required=bool(w.get("verified", False))),
                "verified": bool(w.get("verified", False)),
                "updated_at": now_iso() if temp_val not in (None, "") else None,
            }
        saved = store.save_settings_record(updates)
        store.write_audit("SETTINGS_UPDATED", user.user_id, user.name, user.role, "SETTINGS", "SYSTEM", "Updated WarmMatch configuration / weather parameters")
        return ok(saved)

    raise NotFoundError("Route not found")


def _is_aws_connectivity_error(exc: Exception) -> bool:
    name = type(exc).__name__
    module = type(exc).__module__ or ""
    if "botocore" in module or name in {"ClientError", "BotoCoreError", "EndpointConnectionError", "NoCredentialsError", "PartialCredentialsError"}:
        return True
    return False


def _extract_request_id(event: dict[str, Any], context: Any) -> str | None:
    """Safely extract a correlation/request ID from API Gateway event or Lambda context."""
    request_ctx = event.get("requestContext")
    if isinstance(request_ctx, dict):
        req_id = request_ctx.get("requestId")
        if isinstance(req_id, str) and req_id.strip():
            return req_id.strip()[:64]
    lambda_req_id = getattr(context, "aws_request_id", None)
    if isinstance(lambda_req_id, str) and lambda_req_id.strip():
        return lambda_req_id.strip()[:64]
    return None


def handler(event: dict[str, Any], context: Any = None) -> dict[str, Any]:
    """Primary AWS Lambda entrypoint behind Amazon API Gateway."""
    method, path = _extract_method_and_path(event)
    if method == "OPTIONS":
        return options_response()

    try:
        params = _query_params(event)
        runtime = get_settings()

        # Public operational health & integration metadata (no secrets exposed)
        if method == "GET" and path == "/health":
            issues = validate_runtime_config(runtime)
            if runtime.is_production and issues:
                return json_response(
                    503,
                    {
                        "status": "unavailable",
                        "service": "warmroute-api",
                        "app_mode": runtime.app_mode,
                        "message": "Production configuration is incomplete or invalid.",
                        "issues": issues,
                        "timestamp": now_iso(),
                    },
                )
            return ok(
                {
                    "status": "ok",
                    "service": "warmroute-api",
                    "app_mode": runtime.app_mode,
                    "demo_mode": runtime.is_demo,
                    "timestamp": now_iso(),
                }
            )
        if method == "GET" and path == "/api/system/status":
            probe_live = params.get("probe", "").strip().lower() in {"1", "true", "yes"}
            status_payload = get_integration_status(probe_live=probe_live)
            return ok(status_payload)

        user = authenticate(event)
        body = _parse_body(event) if method in {"POST", "PUT", "PATCH"} else {}

        if method == "GET" and path == "/api/auth/me":
            return ok(
                {
                    "user": user.to_dict(),
                    "app_mode": runtime.app_mode,
                    "demo_mode": runtime.is_demo,
                    "auth_mode": runtime.auth_mode,
                }
            )
        if method == "GET" and path == "/api/dashboard":
            return _handle_dashboard(user)
        if path.startswith("/api/donations"):
            return _handle_donations(method, path, body, params, user)
        if path.startswith("/api/collection-points"):
            return _handle_collection_points(method, path, body, user)
        if path.startswith("/api/shelters"):
            return _handle_shelters(method, path, body, user)
        if path.startswith("/api/requests"):
            return _handle_requests(method, path, body, params, user)
        if path.startswith("/api/warmmatch") or path.startswith("/api/allocations") or path.startswith("/api/needfresh"):
            return _handle_warmmatch(method, path, body, user)
        if path.startswith("/api/deliveries"):
            return _handle_deliveries(method, path, body, params, user)
        if path in {"/api/inventory", "/api/routewise", "/api/audit-logs", "/api/reports/summary", "/api/settings"}:
            return _handle_reports_and_settings(method, path, body, params, user)

        raise NotFoundError(f"Endpoint not found: {method} {path}")
    except Exception as exc:
        request_id = _extract_request_id(event, context)
        exc_type = type(exc).__name__
        if _is_aws_connectivity_error(exc):
            if request_id:
                logger.error(
                    "AWS backend failure for %s %s (exception=%s, request_id=%s)",
                    method,
                    path,
                    exc_type,
                    request_id,
                )
            else:
                logger.error(
                    "AWS backend failure for %s %s (exception=%s)",
                    method,
                    path,
                    exc_type,
                )
            return error_response(
                ServiceUnavailableError(
                    "Unable to reach the configured AWS data service. Please verify AWS connectivity and try again."
                )
            )
        if not hasattr(exc, "status_code"):
            if request_id:
                logger.error(
                    "Unhandled internal error for %s %s (exception=%s, request_id=%s)",
                    method,
                    path,
                    exc_type,
                    request_id,
                )
            else:
                logger.error(
                    "Unhandled internal error for %s %s (exception=%s)",
                    method,
                    path,
                    exc_type,
                )
        return error_response(exc)
