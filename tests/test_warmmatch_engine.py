"""Unit tests for WarmMatch Engine, NeedFresh, and RouteWise."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from warmmatch.engine import compute_weather_score, run_warmmatch
from warmmatch.need_fresh import evaluate_freshness
from warmmatch.route_wise import group_delivery_routes, haversine_km


REF_TIME = datetime(2026, 12, 19, 12, 0, 0, tzinfo=timezone.utc)


def _iso(hours_ago: float) -> str:
    return (REF_TIME - timedelta(hours=hours_ago)).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _base_fixtures():
    cps = [
        {"cp_id": "CP-A", "name": "Central Hub", "area": "Central", "lat": 28.63, "lon": 77.22},
        {"cp_id": "CP-B", "name": "Outer Hub", "area": "West", "lat": 28.72, "lon": 77.08},
    ]
    shelters = [
        {"shelter_id": "S-1", "name": "North Shelter", "area": "North", "people_needing_support": 200, "lat": 28.64, "lon": 77.23},
        {"shelter_id": "S-2", "name": "East Shelter", "area": "East", "people_needing_support": 80, "lat": 28.65, "lon": 77.31},
        {"shelter_id": "S-3", "name": "West Shelter", "area": "West", "people_needing_support": 120, "lat": 28.73, "lon": 77.09},
    ]
    weather = {
        "temperature_c": 4.0,
        "wind_chill_c": 2.0,
        "condition": "Cold Wave",
        "source": "Verified Test Feed",
        "verified": True,
        "updated_at": _iso(1),
    }
    return cps, shelters, weather


def test_priority_calculation_and_determinism():
    cps, shelters, weather = _base_fixtures()
    donations = [
        {
            "donation_id": "D-1",
            "category": "Blankets",
            "item_name": "Wool Blankets",
            "collection_point_id": "CP-A",
            "collection_point_name": "Central Hub",
            "available_qty": 150,
            "donation_date": "2026-12-18",
            "status": "AVAILABLE",
        }
    ]
    requests = [
        {
            "request_id": "R-1",
            "shelter_id": "S-1",
            "category": "Blankets",
            "required_qty": 100,
            "allocated_qty": 0,
            "fulfilled_qty": 0,
            "people_needing_support": 200,
            "urgency": "CRITICAL",
            "status": "OPEN",
            "created_at": _iso(5),
            "last_confirmed_at": _iso(2),
        },
        {
            "request_id": "R-2",
            "shelter_id": "S-2",
            "category": "Blankets",
            "required_qty": 100,
            "allocated_qty": 0,
            "fulfilled_qty": 0,
            "people_needing_support": 80,
            "urgency": "LOW",
            "status": "OPEN",
            "created_at": _iso(4),
            "last_confirmed_at": _iso(2),
        },
    ]

    run1 = run_warmmatch(requests, shelters, donations, cps, weather=weather, reference_time=REF_TIME)
    run2 = run_warmmatch(requests, shelters, donations, cps, weather=weather, reference_time=REF_TIME)

    assert run1 == run2, "WarmMatch must be completely deterministic for identical inputs"
    assert run1["ranked_requests"][0]["request_id"] == "R-1"
    assert run1["ranked_requests"][0]["priority_score"] > run1["ranked_requests"][1]["priority_score"]

    # Verify weighted sum matches formula exactly
    r1_bd = run1["ranked_requests"][0]["score_breakdown"]
    manual_score = round(sum(f["weighted"] for f in r1_bd.values()), 2)
    assert abs(manual_score - run1["ranked_requests"][0]["priority_score"]) <= 0.02


def test_partial_allocation_and_no_oversell():
    cps, shelters, weather = _base_fixtures()
    donations = [
        {
            "donation_id": "D-1",
            "category": "Blankets",
            "item_name": "Fleece Blankets",
            "collection_point_id": "CP-A",
            "collection_point_name": "Central Hub",
            "available_qty": 70,
            "donation_date": "2026-12-18",
            "status": "AVAILABLE",
        }
    ]
    requests = [
        {
            "request_id": "R-1",
            "shelter_id": "S-1",
            "category": "Blankets",
            "required_qty": 50,
            "allocated_qty": 0,
            "fulfilled_qty": 0,
            "people_needing_support": 200,
            "urgency": "CRITICAL",
            "status": "OPEN",
            "created_at": _iso(6),
            "last_confirmed_at": _iso(1),
        },
        {
            "request_id": "R-2",
            "shelter_id": "S-2",
            "category": "Blankets",
            "required_qty": 60,
            "allocated_qty": 0,
            "fulfilled_qty": 0,
            "people_needing_support": 80,
            "urgency": "HIGH",
            "status": "OPEN",
            "created_at": _iso(4),
            "last_confirmed_at": _iso(1),
        },
    ]

    result = run_warmmatch(requests, shelters, donations, cps, weather=weather, reference_time=REF_TIME)
    total_allocated = sum(r["recommended_qty"] for r in result["recommendations"])
    assert total_allocated == 70, "Must never allocate more than available stock"

    r1_rec = next(r for r in result["recommendations"] if r["request_id"] == "R-1")
    r2_rec = next(r for r in result["recommendations"] if r["request_id"] == "R-2")
    assert r1_rec["recommended_qty"] == 50
    assert r2_rec["recommended_qty"] == 20
    assert r2_rec["partial"] is True

    deferred = [d for d in result["deferred_or_rejected"] if d["request_id"] == "R-2"]
    assert len(deferred) == 1
    assert deferred[0]["reason_code"] == "PARTIAL_STOCK_SHORTFALL"
    assert deferred[0]["remaining_need"] == 40


def test_category_matching_and_insufficient_stock():
    cps, shelters, weather = _base_fixtures()
    donations = [
        {
            "donation_id": "D-JCK",
            "category": "Jackets",
            "item_name": "Parkas",
            "collection_point_id": "CP-A",
            "collection_point_name": "Central Hub",
            "available_qty": 100,
            "donation_date": "2026-12-18",
            "status": "AVAILABLE",
        }
    ]
    requests = [
        {
            "request_id": "R-BLK",
            "shelter_id": "S-1",
            "category": "Blankets",
            "required_qty": 40,
            "allocated_qty": 0,
            "fulfilled_qty": 0,
            "people_needing_support": 200,
            "urgency": "CRITICAL",
            "status": "OPEN",
            "created_at": _iso(2),
            "last_confirmed_at": _iso(1),
        }
    ]

    result = run_warmmatch(requests, shelters, donations, cps, weather=weather, reference_time=REF_TIME)
    assert result["recommendations"] == []
    assert result["deferred_or_rejected"][0]["reason_code"] == "INSUFFICIENT_STOCK"


def test_stale_request_blocked_by_needfresh():
    cps, shelters, weather = _base_fixtures()
    donations = [
        {
            "donation_id": "D-1",
            "category": "Blankets",
            "item_name": "Wool",
            "collection_point_id": "CP-A",
            "collection_point_name": "Central Hub",
            "available_qty": 50,
            "donation_date": "2026-12-18",
            "status": "AVAILABLE",
        }
    ]
    stale_req = {
        "request_id": "R-STALE",
        "shelter_id": "S-1",
        "category": "Blankets",
        "required_qty": 30,
        "allocated_qty": 0,
        "fulfilled_qty": 0,
        "people_needing_support": 200,
        "urgency": "CRITICAL",
        "status": "OPEN",
        "created_at": _iso(96),
        "last_confirmed_at": _iso(72),
    }

    freshness = evaluate_freshness(stale_req, max_age_hours=48, reference_time=REF_TIME)
    assert freshness["is_stale"] is True
    assert freshness["status"] == "STALE"

    result = run_warmmatch([stale_req], shelters, donations, cps, weather=weather, need_fresh_hours=48, reference_time=REF_TIME)
    assert result["recommendations"] == []
    assert result["deferred_or_rejected"][0]["reason_code"] == "STALE_REQUEST"


def test_unverified_and_stale_weather_flagged():
    unverified = compute_weather_score(
        {"temperature_c": -5.0, "verified": False, "updated_at": _iso(1)},
        reference_time=REF_TIME,
    )
    assert unverified["score"] == 0.0
    assert "UNVERIFIED" in unverified["warning"]

    stale = compute_weather_score(
        {"temperature_c": 0.0, "wind_chill_c": 0.0, "verified": True, "updated_at": _iso(30)},
        max_age_hours=12,
        reference_time=REF_TIME,
    )
    assert stale["is_stale"] is True
    assert stale["score"] == 50.0  # halved from 100
    assert "stale" in stale["warning"].lower()


def test_routewise_clustering_and_haversine():
    cps, shelters, _ = _base_fixtures()
    assert haversine_km(28.63, 77.22, 28.63, 77.22) == 0.0
    clusters = group_delivery_routes(cps, shelters, deliveries=[], radius_km=10.0)
    assert len(clusters) == 2
    west_cluster = next(c for c in clusters if c["collection_point_id"] == "CP-B")
    stop_ids = [s["shelter_id"] for s in west_cluster["stops"]]
    assert "S-3" in stop_ids
