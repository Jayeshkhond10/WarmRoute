"""End-to-end API workflow & RBAC security tests against the Lambda router."""

from __future__ import annotations

import json
import re

import pytest

from handlers.api_router import handler
from proof_of_warmth.qr_service import generate_qr_payload, verify_qr_payload


def _call(
    method: str,
    path: str,
    body=None,
    role: str | None = "admin",
    query: dict | None = None,
    user_id: str | None = None,
    claims: dict | None = None,
):
    headers = {"Content-Type": "application/json"}
    if role and not claims:
        headers["X-Demo-Role"] = role
    event = {
        "requestContext": {"http": {"method": method, "path": path}},
        "rawPath": path,
        "headers": headers,
        "queryStringParameters": query or {},
        "body": json.dumps(body) if body is not None else "",
    }
    if user_id:
        event["headers"]["X-Demo-User-ID"] = user_id
    if claims:
        event["requestContext"]["authorizer"] = {"jwt": {"claims": claims}}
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


def test_evidence_upload_url_ownership_authorization(seeded_store):
    payload = {"filename": "proof.jpg", "content_type": "image/jpeg"}
    key_pattern = re.compile(r"^evidence/DEL-4001/[0-9a-f]{32}-proof\.jpg$")

    # Admin can request an evidence upload URL for DEL-4001.
    status, data = _call("POST", "/api/deliveries/DEL-4001/evidence-url", body=payload, role="admin")
    assert status == 200
    assert data["mode"] == "local_stub"
    assert key_pattern.match(data["object_key"])
    first_key = data["object_key"]

    # Assigned volunteer USR-VOL-001 can request one for DEL-4001 and gets a distinct object key.
    status, data = _call(
        "POST",
        "/api/deliveries/DEL-4001/evidence-url",
        body=payload,
        role="volunteer",
        user_id="USR-VOL-001",
    )
    assert status == 200
    assert key_pattern.match(data["object_key"])
    assert data["object_key"] != first_key

    # A different volunteer ID is rejected for DEL-4001.
    status, err = _call(
        "POST",
        "/api/deliveries/DEL-4001/evidence-url",
        body=payload,
        role="volunteer",
        user_id="USR-VOL-999",
    )
    assert status == 403
    assert err["error"] == "FORBIDDEN"

    # Volunteer is rejected for unassigned delivery DEL-4002.
    status, err = _call(
        "POST",
        "/api/deliveries/DEL-4002/evidence-url",
        body=payload,
        role="volunteer",
        user_id="USR-VOL-001",
    )
    assert status == 403
    assert err["error"] == "FORBIDDEN"

    # Shelter SHL-001 can request one for DEL-4001.
    status, data = _call("POST", "/api/deliveries/DEL-4001/evidence-url", body=payload, role="shelter")
    assert status == 200
    assert key_pattern.match(data["object_key"])

    # Shelter SHL-001 is rejected for delivery DEL-4002 belonging to another shelter.
    status, err = _call("POST", "/api/deliveries/DEL-4002/evidence-url", body=payload, role="shelter")
    assert status == 403
    assert err["error"] == "FORBIDDEN"

    # Donor is rejected.
    status, err = _call("POST", "/api/deliveries/DEL-4001/evidence-url", body=payload, role="donor")
    assert status == 403
    assert err["error"] == "FORBIDDEN"


def test_evidence_upload_presigned_key_matches_signed_key_and_is_unique(monkeypatch):
    from common.aws_services import create_evidence_upload_url

    monkeypatch.setenv("S3_BUCKET", "warmroute-test-bucket")
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    captured_keys = []

    class _FakeS3:
        def generate_presigned_url(self, ClientMethod, Params, ExpiresIn):
            assert ClientMethod == "put_object"
            assert Params["Bucket"] == "warmroute-test-bucket"
            assert Params["ContentType"] == "image/png"
            assert ExpiresIn == 300
            captured_keys.append(Params["Key"])
            return f"https://s3.example/{Params['Key']}?sig=test"

    import boto3

    monkeypatch.setattr(boto3, "client", lambda service, **kw: _FakeS3())

    res1 = create_evidence_upload_url("DEL-4001", "receipt.png", "image/png")
    res2 = create_evidence_upload_url("DEL-4001", "receipt.png", "image/png")

    assert res1["mode"] == "s3_presigned"
    assert res1["object_key"] == captured_keys[0]
    assert res2["object_key"] == captured_keys[1]
    assert res1["object_key"] != res2["object_key"]
    assert re.match(r"^evidence/DEL-4001/[0-9a-f]{32}-receipt\.png$", res1["object_key"])


def test_qr_verify_shelter_ownership_strict_validation(seeded_store):
    qr_token = generate_qr_payload("DEL-4001")

    # Shelter without custom:shelter_id is rejected.
    status, err = _call(
        "POST",
        "/api/deliveries/DEL-4001/verify",
        body={"qr_token": qr_token},
        claims={"sub": "shl-no-id", "name": "Unbound Shelter", "cognito:groups": ["shelter"]},
    )
    assert status == 403
    assert err["error"] == "FORBIDDEN"

    # Shelter with mismatched shelter_id is rejected.
    status, err = _call(
        "POST",
        "/api/deliveries/DEL-4001/verify",
        body={"qr_token": qr_token},
        claims={
            "sub": "shl-other",
            "name": "Other Shelter",
            "cognito:groups": ["shelter"],
            "custom:shelter_id": "SHL-999",
        },
    )
    assert status == 403
    assert err["error"] == "FORBIDDEN"

    # Donor remains forbidden.
    status, err = _call("POST", "/api/deliveries/DEL-4001/verify", body={"qr_token": qr_token}, role="donor")
    assert status == 403
    assert err["error"] == "FORBIDDEN"


@pytest.mark.parametrize(
    "bad_key",
    [
        "evidence/DEL-4002/proof.jpg",
        "evidence/DEL-4001/../DEL-4002/proof.jpg",
        "evidence/DEL-4001/nested/proof.jpg",
        "evidence/DEL-4001/proof.jpg\\..\\secret.png",
        "evidence/DEL-4001/proof.jpg\n",
        "evidence/DEL-4001/proof\x00.png",
        "evidence/DEL-4001/proof%2e%2e.jpg",
        "https://bucket.s3.amazonaws.com/evidence/DEL-4001/proof.jpg",
        "other-prefix/DEL-4001/proof.jpg",
        "evidence/DEL-4001/proof.pdf",
        "evidence/DEL-4001/script.svg",
        "evidence/DEL-4001/bad name.jpg",
        "evidence/DEL-4001/.jpg",
        "evidence/DEL-4001/..jpg",
    ],
)
def test_qr_verify_rejects_invalid_evidence_keys(seeded_store, bad_key):
    qr_token = generate_qr_payload("DEL-4001")
    status, err = _call(
        "POST",
        "/api/deliveries/DEL-4001/verify",
        body={"qr_token": qr_token, "evidence_key": bad_key},
        role="shelter",
    )
    assert status == 400
    assert err["error"] == "VALIDATION_ERROR"


def test_qr_verify_accepts_valid_and_empty_evidence_keys(seeded_store):
    # Case 1: Empty evidence key remains valid (DEL-4001 -> SHL-001).
    qr_token_1 = generate_qr_payload("DEL-4001")
    status, delivered = _call(
        "POST",
        "/api/deliveries/DEL-4001/verify",
        body={"qr_token": qr_token_1, "evidence_key": ""},
        role="shelter",
    )
    assert status == 200
    assert delivered["status"] == "DELIVERED"
    assert delivered["verification"]["evidence_key"] is None

    # Case 2: Valid evidence key for the delivery is accepted (DEL-4002 claimed -> picked up -> verified).
    status, _ = _call("POST", "/api/deliveries/DEL-4002/accept", body={}, role="volunteer", user_id="USR-VOL-001")
    assert status == 200
    status, _ = _call(
        "POST",
        "/api/deliveries/DEL-4002/status",
        body={"status": "PICKED_UP"},
        role="volunteer",
        user_id="USR-VOL-001",
    )
    assert status == 200
    status, upload = _call(
        "POST",
        "/api/deliveries/DEL-4002/evidence-url",
        body={"filename": "handoff.webp", "content_type": "image/webp"},
        role="volunteer",
        user_id="USR-VOL-001",
    )
    assert status == 200
    valid_key = upload["object_key"]

    qr_token_2 = generate_qr_payload("DEL-4002")
    status, delivered2 = _call(
        "POST",
        "/api/deliveries/DEL-4002/verify",
        body={"qr_token": qr_token_2, "evidence_key": valid_key},
        claims={
            "sub": "shl-2",
            "name": "Seva Sadan Lead",
            "cognito:groups": ["shelter"],
            "custom:shelter_id": "SHL-002",
        },
    )
    assert status == 200
    assert delivered2["status"] == "DELIVERED"
    assert delivered2["verification"]["evidence_key"] == valid_key
    assert "http" not in str(delivered2["verification"]["evidence_key"])
