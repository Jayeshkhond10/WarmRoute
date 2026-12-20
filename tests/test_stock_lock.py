"""Concurrency & atomicity tests proving StockLock prevents overselling and double claims."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from common.validation import ConflictError, now_iso


def _setup_stock(store, available_qty: int = 10):
    ts = now_iso()
    store.put_item(
        {
            "PK": "CP#CP-1",
            "SK": "META",
            "GSI1PK": "ENTITY#COLLECTION_POINT",
            "GSI1SK": "CP-1",
            "cp_id": "CP-1",
            "name": "Test Hub",
            "lat": 28.63,
            "lon": 77.22,
        }
    )
    store.put_item(
        {
            "PK": "SHELTER#SH-1",
            "SK": "PROFILE",
            "GSI1PK": "ENTITY#SHELTER",
            "GSI1SK": "Area#SH-1",
            "shelter_id": "SH-1",
            "name": "Shelter One",
            "area": "Area",
            "people_needing_support": 50,
            "lat": 28.64,
            "lon": 77.23,
        }
    )
    store.create_donation_atomic(
        {
            "donation_id": "DON-RACE",
            "category": "Blankets",
            "item_name": "Wool Blankets",
            "quantity": available_qty,
            "available_qty": available_qty,
            "reserved_qty": 0,
            "distributed_qty": 0,
            "donor_name": "Donor",
            "donor_id": "D-1",
            "collection_point_id": "CP-1",
            "collection_point_name": "Test Hub",
            "donation_date": "2026-12-19",
            "status": "AVAILABLE",
        }
    )
    for i in range(10):
        req_id = f"REQ-RACE-{i}"
        store.put_item(
            {
                "PK": f"REQUEST#{req_id}",
                "SK": "META",
                "GSI1PK": "ENTITY#REQUEST",
                "GSI1SK": f"OPEN#CRITICAL#{req_id}",
                "request_id": req_id,
                "shelter_id": "SH-1",
                "shelter_name": "Shelter One",
                "category": "Blankets",
                "required_qty": 10,
                "allocated_qty": 0,
                "fulfilled_qty": 0,
                "urgency": "CRITICAL",
                "status": "OPEN",
                "created_at": ts,
                "last_confirmed_at": ts,
            }
        )


def test_concurrent_reservations_cannot_oversell(clean_store):
    _setup_stock(clean_store, available_qty=10)

    def attempt_reserve(idx: int) -> bool:
        try:
            clean_store.reserve_stock_lock(
                allocation_id=f"ALC-{idx}",
                donation_id="DON-RACE",
                request_id=f"REQ-RACE-{idx}",
                category="Blankets",
                cp_id="CP-1",
                qty=4,
                allocation_item={"allocation_id": f"ALC-{idx}", "created_at": now_iso()},
                is_new_allocation=True,
            )
            return True
        except ConflictError:
            return False

    with ThreadPoolExecutor(max_workers=10) as pool:
        outcomes = list(pool.map(attempt_reserve, range(10)))

    # With 10 units available and each request wanting 4 units, at most 2 can succeed (8 reserved, 2 left).
    assert sum(outcomes) == 2
    donation = clean_store.get_item("DONATION#DON-RACE", "META")
    inventory = clean_store.get_item("INVENTORY#Blankets", "CP#CP-1")
    assert donation["available_qty"] == 2
    assert donation["reserved_qty"] == 8
    assert inventory["available_qty"] == 2
    assert inventory["reserved_qty"] == 8


def test_duplicate_allocation_id_blocked(clean_store):
    _setup_stock(clean_store, available_qty=20)
    clean_store.reserve_stock_lock(
        allocation_id="ALC-DUP",
        donation_id="DON-RACE",
        request_id="REQ-RACE-0",
        category="Blankets",
        cp_id="CP-1",
        qty=5,
        allocation_item={"allocation_id": "ALC-DUP", "created_at": now_iso()},
    )
    with pytest.raises(ConflictError):
        clean_store.reserve_stock_lock(
            allocation_id="ALC-DUP",
            donation_id="DON-RACE",
            request_id="REQ-RACE-1",
            category="Blankets",
            cp_id="CP-1",
            qty=5,
            allocation_item={"allocation_id": "ALC-DUP", "created_at": now_iso()},
        )
    # Inventory must only be decremented once
    assert clean_store.get_item("DONATION#DON-RACE", "META")["available_qty"] == 15


def test_concurrent_volunteer_delivery_claims_only_one_wins(clean_store):
    ts = now_iso()
    clean_store.put_item(
        {
            "PK": "DELIVERY#DEL-RACE",
            "SK": "META",
            "GSI1PK": "ENTITY#DELIVERY",
            "GSI1SK": f"PENDING#{ts}#DEL-RACE",
            "delivery_id": "DEL-RACE",
            "status": "PENDING",
            "volunteer_id": None,
            "volunteer_name": None,
            "updated_at": ts,
        }
    )

    def try_claim(idx: int) -> bool:
        try:
            clean_store.claim_delivery_lock("DEL-RACE", f"VOL-{idx}", f"Volunteer {idx}")
            return True
        except ConflictError:
            return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(try_claim, range(8)))

    assert sum(outcomes) == 1
    dlv = clean_store.get_item("DELIVERY#DEL-RACE", "META")
    assert dlv["status"] == "READY_FOR_PICKUP"
    assert dlv["volunteer_id"].startswith("VOL-")
