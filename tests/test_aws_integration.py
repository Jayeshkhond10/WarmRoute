"""AWS integration tests using Moto-mocked DynamoDB, S3, and SNS."""

from __future__ import annotations

import pytest

boto3 = pytest.importorskip("boto3")
moto = pytest.importorskip("moto")


@moto.mock_aws
def test_dynamodb_store_stocklock_and_gsis(monkeypatch):
    from common.db import DynamoDBStore
    from common.validation import ConflictError, now_iso

    region = "ap-south-1"
    table_name = "warmroute-test-main"
    ddb = boto3.client("dynamodb", region_name=region)
    ddb.create_table(
        TableName=table_name,
        BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[
            {"AttributeName": "PK", "AttributeType": "S"},
            {"AttributeName": "SK", "AttributeType": "S"},
            {"AttributeName": "GSI1PK", "AttributeType": "S"},
            {"AttributeName": "GSI1SK", "AttributeType": "S"},
            {"AttributeName": "GSI2PK", "AttributeType": "S"},
            {"AttributeName": "GSI2SK", "AttributeType": "S"},
        ],
        KeySchema=[
            {"AttributeName": "PK", "KeyType": "HASH"},
            {"AttributeName": "SK", "KeyType": "RANGE"},
        ],
        GlobalSecondaryIndexes=[
            {
                "IndexName": "GSI1",
                "KeySchema": [
                    {"AttributeName": "GSI1PK", "KeyType": "HASH"},
                    {"AttributeName": "GSI1SK", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            },
            {
                "IndexName": "GSI2",
                "KeySchema": [
                    {"AttributeName": "GSI2PK", "KeyType": "HASH"},
                    {"AttributeName": "GSI2SK", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            },
        ],
    )

    store = DynamoDBStore(table_name=table_name, region_name=region)
    store.create_donation_atomic(
        {
            "donation_id": "DON-DDB-1",
            "category": "Blankets",
            "item_name": "Heavy Blanket",
            "quantity": 20,
            "available_qty": 20,
            "reserved_qty": 0,
            "distributed_qty": 0,
            "donor_name": "Test",
            "donor_id": "D-1",
            "collection_point_id": "CP-1",
            "collection_point_name": "Hub",
            "donation_date": "2026-12-19",
            "status": "AVAILABLE",
        }
    )
    ts = now_iso()
    store.put_item(
        {
            "PK": "REQUEST#REQ-DDB-1",
            "SK": "META",
            "GSI1PK": "ENTITY#REQUEST",
            "GSI1SK": "OPEN#CRITICAL#REQ-DDB-1",
            "request_id": "REQ-DDB-1",
            "shelter_id": "SH-1",
            "shelter_name": "Test Shelter",
            "category": "Blankets",
            "required_qty": 25,
            "allocated_qty": 0,
            "fulfilled_qty": 0,
            "urgency": "CRITICAL",
            "status": "OPEN",
            "created_at": ts,
            "last_confirmed_at": ts,
        }
    )

    # First reservation succeeds (12 of 20)
    store.reserve_stock_lock(
        allocation_id="ALC-1",
        donation_id="DON-DDB-1",
        request_id="REQ-DDB-1",
        category="Blankets",
        cp_id="CP-1",
        qty=12,
        allocation_item={"allocation_id": "ALC-1", "created_at": ts},
    )

    # Second reservation requesting 10 fails atomically (only 8 left)
    with pytest.raises(ConflictError):
        store.reserve_stock_lock(
            allocation_id="ALC-2",
            donation_id="DON-DDB-1",
            request_id="REQ-DDB-1",
            category="Blankets",
            cp_id="CP-1",
            qty=10,
            allocation_item={"allocation_id": "ALC-2", "created_at": ts},
        )

    assert int(store.get_item("DONATION#DON-DDB-1", "META")["available_qty"]) == 8
    assert int(store.get_item("INVENTORY#Blankets", "CP#CP-1")["reserved_qty"]) == 12
    assert len(store.query_gsi("GSI1", "ENTITY#DONATION")) == 1
