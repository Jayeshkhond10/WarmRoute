"""WarmMatch Engine — Deterministic, explainable winter relief allocation.

Scoring model (weights configurable, must sum to 1.0):
  Priority = wU * U + wN * N + wS * S + wW * W + wD * D

Default formula:
  Priority = 0.30*U + 0.25*N + 0.20*S + 0.15*W + 0.10*D

All sub-scores are normalized to [0, 100]:
  U = Urgency score based on shelter urgency level
  N = Unmet population need normalized across active competing requests
  S = Supply shortage ratio: remaining_deficit / required_qty (with floor safeguard)
  W = Weather severity score (explicitly flagged & neutralized when unverified/stale)
  D = Delivery proximity score based on Haversine distance from nearest matching stock hub
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from common.config import DEFAULT_NEED_FRESH_HOURS, DEFAULT_SCORING_WEIGHTS, DEFAULT_WEATHER_MAX_AGE_HOURS
from common.validation import parse_iso
from .need_fresh import evaluate_freshness
from .route_wise import haversine_km

URGENCY_SCORE_MAP = {
    "CRITICAL": 100.0,
    "HIGH": 75.0,
    "MEDIUM": 45.0,
    "LOW": 20.0,
}


def compute_weather_score(
    weather: dict[str, Any] | None,
    max_age_hours: int = DEFAULT_WEATHER_MAX_AGE_HOURS,
    reference_time: datetime | None = None,
) -> dict[str, Any]:
    """Compute a normalized [0, 100] weather severity score with verification checks."""
    if not weather or not isinstance(weather, dict):
        return {
            "score": 0.0,
            "verified": False,
            "is_stale": True,
            "warning": "No weather data provided; weather factor set to 0 until verified.",
            "temperature_c": None,
            "condition": "Unavailable",
        }

    verified = bool(weather.get("verified", False))
    updated_at = parse_iso(weather.get("updated_at"))
    ref = reference_time or datetime.now(timezone.utc)
    if updated_at is None:
        age_hours = None
        is_stale = True
    else:
        age_hours = round(max(0.0, (ref - updated_at).total_seconds()) / 3600.0, 1)
        is_stale = age_hours > max_age_hours

    temp = weather.get("temperature_c")
    wind_chill = weather.get("wind_chill_c", temp)
    effective_temp = wind_chill if isinstance(wind_chill, (int, float)) else temp

    if not verified:
        return {
            "score": 0.0,
            "verified": False,
            "is_stale": is_stale,
            "age_hours": age_hours,
            "warning": "Weather feed is marked UNVERIFIED; excluded from priority score (0 pts).",
            "temperature_c": temp,
            "condition": weather.get("condition", "Unverified"),
            "source": weather.get("source", ""),
        }

    if not isinstance(effective_temp, (int, float)):
        return {
            "score": 0.0,
            "verified": False,
            "is_stale": True,
            "age_hours": age_hours,
            "warning": "Weather temperature reading is missing; weather factor set to 0.",
            "temperature_c": None,
            "condition": weather.get("condition", "Unknown"),
            "source": weather.get("source", ""),
        }

    # Linear cold-severity scale: >=20°C -> 0, <=0°C -> 100
    raw_score = max(0.0, min(100.0, (20.0 - float(effective_temp)) * 5.0))
    warning = None
    if is_stale:
        # Down-weight stale readings by half and explicitly warn operators.
        raw_score = round(raw_score * 0.5, 1)
        warning = (
            f"Weather data is stale ({age_hours:.1f}h old; max {max_age_hours}h). "
            "Severity contribution reduced by 50% pending refresh."
        )

    return {
        "score": round(raw_score, 1),
        "verified": verified,
        "is_stale": is_stale,
        "age_hours": age_hours,
        "warning": warning,
        "temperature_c": float(temp) if isinstance(temp, (int, float)) else None,
        "wind_chill_c": float(wind_chill) if isinstance(wind_chill, (int, float)) else None,
        "condition": weather.get("condition", ""),
        "source": weather.get("source", ""),
    }


def _proximity_score(distance_km: float | None, max_range_km: float = 35.0) -> float:
    if distance_km is None:
        return 0.0
    if distance_km <= 0.0:
        return 100.0
    return round(max(0.0, min(100.0, (1.0 - (distance_km / max_range_km)) * 100.0)), 1)


def run_warmmatch(
    requests: list[dict[str, Any]],
    shelters: list[dict[str, Any]],
    donations: list[dict[str, Any]],
    collection_points: list[dict[str, Any]],
    weights: dict[str, float] | None = None,
    weather: dict[str, Any] | None = None,
    need_fresh_hours: int = DEFAULT_NEED_FRESH_HOURS,
    weather_max_age_hours: int = DEFAULT_WEATHER_MAX_AGE_HOURS,
    reference_time: datetime | None = None,
) -> dict[str, Any]:
    """Run deterministic WarmMatch allocation planning without mutating inventory.

    Returns explainable ranked recommendations, deferred/rejected entries with explicit
    reasons, weather audit metadata, and summary metrics.
    """
    ref = reference_time or datetime.now(timezone.utc)
    w = dict(DEFAULT_SCORING_WEIGHTS)
    if weights:
        w.update(weights)

    shelter_map = {s["shelter_id"]: s for s in shelters}
    cp_map = {c["cp_id"]: c for c in collection_points}
    weather_eval = compute_weather_score(weather, weather_max_age_hours, reference_time=ref)

    # Copy available stock per donation to guarantee deterministic, non-overlapping virtual matching.
    available_pool: list[dict[str, Any]] = []
    for d in sorted(donations, key=lambda x: (x.get("donation_date", ""), x["donation_id"])):
        avail = int(d.get("available_qty", 0))
        if avail > 0 and d.get("status") not in {"EXHAUSTED", "DELIVERED", "CANCELLED"}:
            available_pool.append(
                {
                    "donation_id": d["donation_id"],
                    "category": d["category"],
                    "item_name": d.get("item_name", d["category"]),
                    "collection_point_id": d["collection_point_id"],
                    "collection_point_name": d.get("collection_point_name", d["collection_point_id"]),
                    "donor_name": d.get("donor_name", ""),
                    "remaining_qty": avail,
                    "donation_date": d.get("donation_date", ""),
                }
            )

    # Compute normalization ceiling for unmet population need across competing open requests.
    eligible_requests: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    max_population_need = 1

    for req in sorted(requests, key=lambda r: r["request_id"]):
        status = req.get("status", "OPEN")
        required = int(req.get("required_qty", 0))
        allocated = int(req.get("allocated_qty", 0))
        fulfilled = int(req.get("fulfilled_qty", 0))
        remaining_need = max(0, required - allocated - fulfilled)

        if status in {"FULFILLED", "CANCELLED"} or remaining_need <= 0:
            continue

        shelter = shelter_map.get(req["shelter_id"])
        if not shelter:
            rejected.append(
                {
                    "request_id": req["request_id"],
                    "shelter_id": req["shelter_id"],
                    "shelter_name": req.get("shelter_name", req["shelter_id"]),
                    "category": req["category"],
                    "remaining_need": remaining_need,
                    "reason_code": "MISSING_SHELTER",
                    "reason": "Shelter profile not found; request cannot be safely routed.",
                }
            )
            continue

        freshness = evaluate_freshness(req, max_age_hours=need_fresh_hours, reference_time=ref)
        if freshness["is_stale"]:
            rejected.append(
                {
                    "request_id": req["request_id"],
                    "shelter_id": req["shelter_id"],
                    "shelter_name": shelter["name"],
                    "category": req["category"],
                    "remaining_need": remaining_need,
                    "urgency": req.get("urgency", "MEDIUM"),
                    "freshness": freshness,
                    "reason_code": "STALE_REQUEST",
                    "reason": f"NeedFresh blocked allocation: {freshness['message']}",
                }
            )
            continue

        people = max(0, int(req.get("people_needing_support", shelter.get("people_needing_support", 0))))
        if people > max_population_need:
            max_population_need = people
        eligible_requests.append(
            {
                "req": req,
                "shelter": shelter,
                "remaining_need": remaining_need,
                "people": people,
                "freshness": freshness,
            }
        )

    # First pass: score every eligible request deterministically.
    scored_entries: list[dict[str, Any]] = []
    for entry in eligible_requests:
        req = entry["req"]
        shelter = entry["shelter"]
        remaining_need = entry["remaining_need"]
        required = max(1, int(req.get("required_qty", 1)))
        category = req["category"]

        # Find nearest matching available donation for proximity scoring
        matching_sources = [
            d for d in available_pool if d["category"] == category and d["remaining_qty"] > 0
        ]
        nearest_dist: float | None = None
        nearest_cp_name = None
        for src in matching_sources:
            cp = cp_map.get(src["collection_point_id"])
            if cp:
                dist = haversine_km(
                    float(cp["lat"]),
                    float(cp["lon"]),
                    float(shelter["lat"]),
                    float(shelter["lon"]),
                )
                if nearest_dist is None or dist < nearest_dist:
                    nearest_dist = dist
                    nearest_cp_name = cp["name"]

        u_score = URGENCY_SCORE_MAP.get(str(req.get("urgency", "MEDIUM")).upper(), 45.0)
        n_score = round(min(100.0, (entry["people"] / float(max_population_need)) * 100.0), 1)
        s_score = round(min(100.0, (remaining_need / float(required)) * 100.0), 1)
        w_score = weather_eval["score"]
        d_score = _proximity_score(nearest_dist)

        total_score = round(
            w["urgency"] * u_score
            + w["need"] * n_score
            + w["shortage"] * s_score
            + w["weather"] * w_score
            + w["proximity"] * d_score,
            2,
        )

        scored_entries.append(
            {
                **entry,
                "category": category,
                "nearest_distance_km": nearest_dist,
                "nearest_cp_name": nearest_cp_name,
                "priority_score": total_score,
                "score_breakdown": {
                    "urgency": {"raw": u_score, "weight": w["urgency"], "weighted": round(w["urgency"] * u_score, 2)},
                    "need": {"raw": n_score, "weight": w["need"], "weighted": round(w["need"] * n_score, 2)},
                    "shortage": {"raw": s_score, "weight": w["shortage"], "weighted": round(w["shortage"] * s_score, 2)},
                    "weather": {"raw": w_score, "weight": w["weather"], "weighted": round(w["weather"] * w_score, 2)},
                    "proximity": {"raw": d_score, "weight": w["proximity"], "weighted": round(w["proximity"] * d_score, 2)},
                },
            }
        )

    # Deterministic tie-breaking: score desc, urgency desc, remaining_need desc, created_at asc, request_id asc
    scored_entries.sort(
        key=lambda e: (
            -e["priority_score"],
            -URGENCY_SCORE_MAP.get(str(e["req"].get("urgency", "MEDIUM")).upper(), 0.0),
            -e["remaining_need"],
            e["req"].get("created_at", ""),
            e["req"]["request_id"],
        )
    )

    recommendations: list[dict[str, Any]] = []
    ranked_requests: list[dict[str, Any]] = []

    for rank, entry in enumerate(scored_entries, start=1):
        req = entry["req"]
        shelter = entry["shelter"]
        category = entry["category"]
        remaining_need = entry["remaining_need"]

        # Candidate donations ranked by shortest distance to shelter, then oldest donation date (FIFO tie-break), then id.
        candidates = [
            d for d in available_pool if d["category"] == category and d["remaining_qty"] > 0
        ]
        if not candidates:
            ranked_requests.append(
                {
                    "rank": rank,
                    "request_id": req["request_id"],
                    "shelter_id": shelter["shelter_id"],
                    "shelter_name": shelter["name"],
                    "category": category,
                    "urgency": req.get("urgency", "MEDIUM"),
                    "people_needing_support": entry["people"],
                    "required_qty": int(req["required_qty"]),
                    "remaining_need": remaining_need,
                    "available_matching_stock": 0,
                    "recommended_qty": 0,
                    "priority_score": entry["priority_score"],
                    "score_breakdown": entry["score_breakdown"],
                    "freshness": entry["freshness"],
                    "status": "DEFERRED_NO_STOCK",
                    "explanation": f"Ranked #{rank} (score {entry['priority_score']}), but no available {category} stock remains to allocate.",
                }
            )
            rejected.append(
                {
                    "request_id": req["request_id"],
                    "shelter_id": shelter["shelter_id"],
                    "shelter_name": shelter["name"],
                    "category": category,
                    "remaining_need": remaining_need,
                    "urgency": req.get("urgency", "MEDIUM"),
                    "priority_score": entry["priority_score"],
                    "reason_code": "INSUFFICIENT_STOCK",
                    "reason": f"No unreserved {category} stock available after serving higher-priority requests.",
                }
            )
            continue

        def _cand_key(d: dict[str, Any]) -> tuple[float, str, str]:
            cp = cp_map.get(d["collection_point_id"])
            dist = (
                haversine_km(float(cp["lat"]), float(cp["lon"]), float(shelter["lat"]), float(shelter["lon"]))
                if cp
                else 9999.0
            )
            return (dist, d["donation_date"], d["donation_id"])

        candidates.sort(key=_cand_key)
        total_avail_before = sum(c["remaining_qty"] for c in candidates)
        needed = remaining_need
        matched_chunks: list[dict[str, Any]] = []

        for cand in candidates:
            if needed <= 0:
                break
            take = min(needed, cand["remaining_qty"])
            if take <= 0:
                continue
            cand["remaining_qty"] -= take
            needed -= take
            cp = cp_map.get(cand["collection_point_id"])
            dist_km = (
                haversine_km(float(cp["lat"]), float(cp["lon"]), float(shelter["lat"]), float(shelter["lon"]))
                if cp
                else None
            )
            chunk = {
                "request_id": req["request_id"],
                "shelter_id": shelter["shelter_id"],
                "shelter_name": shelter["name"],
                "shelter_area": shelter.get("area", ""),
                "donation_id": cand["donation_id"],
                "item_name": cand["item_name"],
                "donor_name": cand["donor_name"],
                "collection_point_id": cand["collection_point_id"],
                "collection_point_name": cand["collection_point_name"],
                "category": category,
                "distance_km": dist_km,
                "recommended_qty": take,
                "priority_score": entry["priority_score"],
                "score_breakdown": entry["score_breakdown"],
                "rank": rank,
                "urgency": req.get("urgency", "MEDIUM"),
                "people_needing_support": entry["people"],
                "freshness": entry["freshness"],
                "partial": (remaining_need - needed) < remaining_need,
            }
            dist_text = f"{dist_km:.1f} km from {cand['collection_point_name']}" if dist_km is not None else cand["collection_point_name"]
            coverage_text = (
                f"partial match ({take} of {remaining_need} needed)"
                if take < remaining_need
                else f"full remaining need ({take} units)"
            )
            chunk["explanation"] = (
                f"Rank #{rank} (score {entry['priority_score']}/100): {req.get('urgency', 'MEDIUM')} urgency, "
                f"{entry['people']} people needing support, {remaining_need}/{req['required_qty']} unmet {category}, "
                f"{dist_text}. Recommended {coverage_text}."
            )
            matched_chunks.append(chunk)
            recommendations.append(chunk)

        total_recommended = remaining_need - needed
        match_status = "RECOMMENDED_FULL" if needed == 0 else "RECOMMENDED_PARTIAL"
        primary_source = matched_chunks[0]
        dist_label = (
            f"{primary_source['distance_km']:.1f} km away"
            if primary_source["distance_km"] is not None
            else "distance unavailable"
        )
        ranked_requests.append(
            {
                "rank": rank,
                "request_id": req["request_id"],
                "shelter_id": shelter["shelter_id"],
                "shelter_name": shelter["name"],
                "category": category,
                "urgency": req.get("urgency", "MEDIUM"),
                "people_needing_support": entry["people"],
                "required_qty": int(req["required_qty"]),
                "remaining_need": remaining_need,
                "available_matching_stock": total_avail_before,
                "recommended_qty": total_recommended,
                "unmet_after_allocation": needed,
                "priority_score": entry["priority_score"],
                "score_breakdown": entry["score_breakdown"],
                "freshness": entry["freshness"],
                "status": match_status,
                "explanation": (
                    f"Prioritized #{rank} with score {entry['priority_score']}/100 "
                    f"(U:{entry['score_breakdown']['urgency']['raw']}, N:{entry['score_breakdown']['need']['raw']}, "
                    f"S:{entry['score_breakdown']['shortage']['raw']}, W:{entry['score_breakdown']['weather']['raw']}, "
                    f"D:{entry['score_breakdown']['proximity']['raw']}). "
                    f"Nearest matching hub is {primary_source['collection_point_name']} ({dist_label})."
                ),
            }
        )
        if needed > 0:
            rejected.append(
                {
                    "request_id": req["request_id"],
                    "shelter_id": shelter["shelter_id"],
                    "shelter_name": shelter["name"],
                    "category": category,
                    "remaining_need": needed,
                    "urgency": req.get("urgency", "MEDIUM"),
                    "priority_score": entry["priority_score"],
                    "reason_code": "PARTIAL_STOCK_SHORTFALL",
                    "reason": (
                        f"Allocated {total_recommended} of {remaining_need} units; "
                        f"{needed} units deferred because available {category} stock was exhausted."
                    ),
                }
            )

    return {
        "computed_at": ref.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "weights": w,
        "weather": weather_eval,
        "need_fresh_hours": need_fresh_hours,
        "summary": {
            "total_evaluated_requests": len(ranked_requests),
            "recommendations_count": len(recommendations),
            "total_recommended_units": sum(r["recommended_qty"] for r in recommendations),
            "deferred_or_rejected_count": len(rejected),
            "stale_blocked_count": sum(1 for x in rejected if x["reason_code"] == "STALE_REQUEST"),
        },
        "ranked_requests": ranked_requests,
        "recommendations": recommendations,
        "deferred_or_rejected": rejected,
    }
