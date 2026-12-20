"""RouteWise: Practical geographic grouping for collection points and shelter deliveries.

NOTE: This module implements a deterministic greedy proximity-grouping heuristic
using Haversine great-circle distance. It intentionally does NOT claim globally
optimal TSP/VRP routing.
"""

from __future__ import annotations

import math
from typing import Any


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute straight-line Haversine distance in kilometers between two coordinates."""
    r = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return round(r * c, 2)


def group_delivery_routes(
    collection_points: list[dict[str, Any]],
    shelters: list[dict[str, Any]],
    deliveries: list[dict[str, Any]] | None = None,
    radius_km: float = 10.0,
) -> list[dict[str, Any]]:
    """Group shelters and active deliveries around their nearest collection point hub.

    Inside each hub cluster, stops are ordered deterministically using a nearest-neighbor
    heuristic starting at the collection point.
    """
    cp_map = {cp["cp_id"]: cp for cp in collection_points}
    shelter_map = {s["shelter_id"]: s for s in shelters}

    clusters: dict[str, dict[str, Any]] = {}
    for cp in sorted(collection_points, key=lambda c: c["cp_id"]):
        clusters[cp["cp_id"]] = {
            "collection_point_id": cp["cp_id"],
            "collection_point_name": cp["name"],
            "area": cp.get("area", ""),
            "lat": float(cp["lat"]),
            "lon": float(cp["lon"]),
            "stops": [],
            "estimated_total_distance_km": 0.0,
            "pending_deliveries_count": 0,
            "total_units": 0,
            "method": "Nearest-hub clustering with greedy nearest-neighbor stop order (heuristic, non-optimal)",
        }

    # Count active deliveries per (cp_id, shelter_id)
    active_by_shelter: dict[str, list[dict[str, Any]]] = {}
    for dlv in deliveries or []:
        if dlv.get("status") in {"PENDING", "READY_FOR_PICKUP", "PICKED_UP", "IN_TRANSIT"}:
            active_by_shelter.setdefault(dlv["shelter_id"], []).append(dlv)

    # Assign each shelter to its nearest collection point hub
    for shelter in sorted(shelters, key=lambda s: s["shelter_id"]):
        if not clusters:
            break
        best_cp_id = None
        best_dist = float("inf")
        for cp_id, cluster in clusters.items():
            dist = haversine_km(cluster["lat"], cluster["lon"], float(shelter["lat"]), float(shelter["lon"]))
            if dist < best_dist or (dist == best_dist and (best_cp_id is None or cp_id < best_cp_id)):
                best_dist = dist
                best_cp_id = cp_id
        if best_cp_id is None:
            continue
        dlv_list = active_by_shelter.get(shelter["shelter_id"], [])
        total_units = sum(int(d.get("quantity", 0)) for d in dlv_list)
        within_radius = best_dist <= radius_km
        clusters[best_cp_id]["stops"].append(
            {
                "shelter_id": shelter["shelter_id"],
                "shelter_name": shelter["name"],
                "area": shelter.get("area", ""),
                "lat": float(shelter["lat"]),
                "lon": float(shelter["lon"]),
                "distance_from_hub_km": best_dist,
                "within_batch_radius": within_radius,
                "active_deliveries": len(dlv_list),
                "units": total_units,
            }
        )
        clusters[best_cp_id]["pending_deliveries_count"] += len(dlv_list)
        clusters[best_cp_id]["total_units"] += total_units

    # Order stops inside each cluster using greedy nearest-neighbor from hub
    result: list[dict[str, Any]] = []
    for cp_id in sorted(clusters.keys()):
        cluster = clusters[cp_id]
        unvisited = list(cluster["stops"])
        ordered: list[dict[str, Any]] = []
        curr_lat, curr_lon = cluster["lat"], cluster["lon"]
        total_km = 0.0
        step = 1
        while unvisited:
            unvisited.sort(
                key=lambda st: (haversine_km(curr_lat, curr_lon, st["lat"], st["lon"]), st["shelter_id"])
            )
            nxt = unvisited.pop(0)
            leg_km = haversine_km(curr_lat, curr_lon, nxt["lat"], nxt["lon"])
            total_km += leg_km
            ordered.append({**nxt, "stop_order": step, "leg_distance_km": leg_km})
            curr_lat, curr_lon = nxt["lat"], nxt["lon"]
            step += 1
        cluster["stops"] = ordered
        cluster["estimated_total_distance_km"] = round(total_km, 2)
        cluster["batchable_stops"] = sum(1 for st in ordered if st["within_batch_radius"])
        result.append(cluster)

    return result
