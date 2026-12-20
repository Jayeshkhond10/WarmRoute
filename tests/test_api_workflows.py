"""End-to-end API workflow & RBAC security tests against the Lambda router."""

from __future__ import annotations

import json

from handlers.api_router import handler
from proof_of_warmth.qr_service import generate_qr_payload, verify_qr_payload


def _call(method: str, path: str, body=None, role: str | None = "admin", query: dict | None = None):
    headers = {"Content-Type": "application/json"}
    if role:
        headers["X-Demo-Role"] = role
    event = {
        "requestContext": {"http": {"method": method, "path": path}},
        "rawPath": path,
        "headers": headers,
        "queryStringParameters": query or {},
        "body": json.dumps(body) if body is not None else "",
    }
    resp = handler(event, None)
    return resp["statusCode"], json.loads(resp["body"]) if resp["body"] else {}


def test_unauthenticated_request_rejected(seeded_store):
    status, payload = _call("GET", "/api/dashboard", role=None)
    assert status == 401
    assert payload["error"] == "UNAUTHORIZED"


def test_rbac_blocks_unauthorized_operations(seeded_store):
    # Donor cannot run WarmMatch or approve allocations
    status, _ = _call("POST", "/api/warmmatch/run", body={}, role="donor")
    assert status == 403

    # Volunteer cannot register donations or modify settings
    status, _ = _call("POST", "/api/donations", body={"category": "Blankets", "item_name": "X", "quantity": 5, "collection_point_id": "CP-001"}, role="volunteer")
    assert status == 403
    status, _ = _call("PUT", "/api/settings", body={"need_fresh_hours": 10}, role="volunteer")
    assert status == 403

    # Shelter cannot approve allocations or inspect system audit logs
    status, _ = _call("POST", "/api/allocations/approve", body={"request_id": "REQ-2001", "donation_id": "DON-1001", "quantity": 10}, role="shelter")
    assert status == 403
    status, _ = _call("GET", "/api/audit-logs", role="shelter")
    assert status == 403


def test_full_donation_matching_delivery_and_qr_verification_lifecycle(seeded_store):
    # 1. Donor registers new blankets
    status, don = _call(
        "POST",
        "/api/donations",
        body={
            "category": "Socks",
            "item_name": "Heavy Wool Socks",
            "quantity": 40,
            "collection_point_id": "CP-001",
            "notes": "Thermal pack",
        },
        role="donor",
    )
    assert status == 201
    assert don["available_qty"] == 40
    donation_id = don["donation_id"]

    # 2. Shelter submits matching urgent request
    status, req = _call(
        "POST",
        "/api/requests",
        body={
            "shelter_id": "SHL-001",
            "category": "Socks",
            "required_qty": 30,
            "current_stock": 0,
            "people_needing_support": 185,
            "urgency": "CRITICAL",
        },
        role="shelter",
    )
    assert status == 201
    req_id = req["request_id"]

    # 3. Admin runs WarmMatch and sees our Socks match
    status, match = _call("POST", "/api/warmmatch/run", body={}, role="admin")
    assert status == 200
    rec = next(r for r in match["recommendations"] if r["request_id"] == req_id)
    assert rec["donation_id"] == donation_id
    assert rec["recommended_qty"] == 30

    # 4. Admin approves allocation (StockLock reserves 30, leaves 10 available)
    status, approved = _call(
        "POST",
        "/api/allocations/approve",
        body={
            "request_id": req_id,
            "donation_id": donation_id,
            "quantity": 30,
            "priority_score": rec["priority_score"],
            "explanation": rec["explanation"],
        },
        role="admin",
    )
    assert status == 201
    delivery_id = approved["delivery"]["delivery_id"]
    qr_token = approved["delivery"]["qr_token"]

    # Ensure QR token contains NO private shelter address/phone/name
    assert "Ashray" not in qr_token
    assert "98111" not in qr_token
    assert verify_qr_payload(delivery_id, qr_token) is True
    assert verify_qr_payload(delivery_id, generate_qr_payload("DEL-WRONG")) is False

    # Verify donation inventory consistency
    status, don_after_alloc = _call("GET", f"/api/donations/{donation_id}", role="admin")
    assert don_after_alloc["available_qty"] == 10
    assert don_after_alloc["reserved_qty"] == 30
    assert don_after_alloc["distributed_qty"] == 0

    # 5. Volunteer accepts, picks up, and transitions delivery
    status, accepted = _call("POST", f"/api/deliveries/{delivery_id}/accept", body={}, role="volunteer")
    assert status == 200
    assert accepted["status"] == "READY_FOR_PICKUP"

    # Cannot skip directly to verify without pickup
    status, _ = _call("POST", f"/api/deliveries/{delivery_id}/verify", body={"qr_token": qr_token}, role="volunteer")
    assert status == 409

    status, picked = _call("POST", f"/api/deliveries/{delivery_id}/status", body={"status": "PICKED_UP"}, role="volunteer")
    assert status == 200
    assert picked["status"] == "PICKED_UP"

    # Tampered QR token must fail verification
    status, _ = _call("POST", f"/api/deliveries/{delivery_id}/verify", body={"qr_token": "WR1.FAKE.0000"}, role="shelter")
    assert status == 400

    # 6. Shelter completes Proof of Warmth verification with valid QR token
    status, delivered = _call(
        "POST",
        f"/api/deliveries/{delivery_id}/verify",
        body={"qr_token": qr_token, "note": "Received in full"},
        role="shelter",
    )
    assert status == 200
    assert delivered["status"] == "DELIVERED"

    # Verify stock moved reserved -> distributed
    status, don_final = _call("GET", f"/api/donations/{donation_id}", role="admin")
    assert don_final["available_qty"] == 10
    assert don_final["reserved_qty"] == 0
    assert don_final["distributed_qty"] == 30


def test_stale_request_blocked_on_approve_until_reconfirmed(seeded_store):
    # REQ-2006 is seeded as stale (>48h without reconfirmation)
    status, _ = _call(
        "POST",
        "/api/allocations/approve",
        body={"request_id": "REQ-2006", "donation_id": "DON-1004", "quantity": 10},
        role="admin",
    )
    assert status == 409

    # Admin runs NeedFresh check
    status, nf = _call("POST", "/api/needfresh/run", body={}, role="admin")
    assert status == 200

    # Reconfirm and approve
    status, recf = _call("POST", "/api/requests/REQ-2006/reconfirm", body={}, role="admin")
    assert status == 200
    assert recf["freshness"]["is_stale"] is False

    status, ok_alloc = _call(
        "POST",
        "/api/allocations/approve",
        body={"request_id": "REQ-2006", "donation_id": "DON-1004", "quantity": 10},
        role="admin",
    )
    assert status == 201
    assert ok_alloc["allocation"]["allocated_qty"] == 10
