"""Tests verifying strict DEMO vs. PRODUCTION separation and honest AWS health reporting."""

from __future__ import annotations

import json

import pytest

from common.aws_services import create_evidence_upload_url, get_integration_status
from common.config import DEFAULT_LOCAL_QR_SECRET, get_settings, validate_runtime_config
from common.db import get_store, set_store_for_testing
from common.validation import ConfigurationError, ServiceUnavailableError
from handlers.api_router import handler


def _invoke(method: str, path: str, headers: dict | None = None, query: dict | None = None, claims: dict | None = None):
    event = {
        "requestContext": {"http": {"method": method, "path": path}},
        "rawPath": path,
        "headers": headers or {},
        "queryStringParameters": query or {},
        "body": "",
    }
    if claims:
        event["requestContext"]["authorizer"] = {"jwt": {"claims": claims}}
    resp = handler(event, None)
    return resp["statusCode"], json.loads(resp["body"]) if resp["body"] else {}


def _set_valid_prod_env(monkeypatch, *, table_name="warmroute-prod-main"):
    monkeypatch.setenv("APP_MODE", "PRODUCTION")
    monkeypatch.setenv("ENVIRONMENT", "prod")
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    monkeypatch.setenv("DB_BACKEND", "dynamodb")
    monkeypatch.setenv("DYNAMODB_TABLE", table_name)
    monkeypatch.setenv("AUTH_MODE", "cognito")
    monkeypatch.setenv("COGNITO_USER_POOL_ID", "ap-south-1_TestPool1")
    monkeypatch.setenv("COGNITO_CLIENT_ID", "testclientid1234567890")
    monkeypatch.setenv(
        "QR_SIGNING_SECRET_ARN",
        "arn:aws:secretsmanager:ap-south-1:123456789012:secret:warmroute-prod-qr-signing-secret-AbCdEf",
    )
    monkeypatch.delenv("QR_SIGNING_SECRET", raising=False)
    monkeypatch.setenv("DEMO_MODE", "false")
    monkeypatch.setenv("SEED_DEMO_DATA", "false")
    monkeypatch.delenv("S3_BUCKET", raising=False)
    monkeypatch.delenv("SNS_TOPIC_ARN", raising=False)


def test_production_rejects_demo_and_memory_configuration(monkeypatch):
    monkeypatch.setenv("APP_MODE", "PRODUCTION")
    monkeypatch.setenv("DB_BACKEND", "memory")
    monkeypatch.setenv("AUTH_MODE", "demo")
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.setenv("SEED_DEMO_DATA", "true")
    monkeypatch.setenv("DYNAMODB_TABLE", "")
    monkeypatch.setenv("COGNITO_USER_POOL_ID", "")
    monkeypatch.setenv("COGNITO_CLIENT_ID", "")
    monkeypatch.delenv("QR_SIGNING_SECRET_ARN", raising=False)
    monkeypatch.setenv("QR_SIGNING_SECRET", DEFAULT_LOCAL_QR_SECRET)

    issues = validate_runtime_config(get_settings())
    assert len(issues) >= 7
    assert any("QR_SIGNING_SECRET_ARN" in i for i in issues)
    assert any("Plaintext QR_SIGNING_SECRET" in i for i in issues)

    set_store_for_testing(None)
    try:
        with pytest.raises(ConfigurationError):
            get_store()
    finally:
        set_store_for_testing(None)

    status_code, payload = _invoke("GET", "/health")
    assert status_code == 503
    assert payload["status"] == "unavailable"


def test_production_rejects_demo_role_headers(monkeypatch):
    _set_valid_prod_env(monkeypatch)
    code1, _ = _invoke("GET", "/api/dashboard", headers={"X-Demo-Role": "admin"})
    code2, _ = _invoke("GET", "/api/dashboard", headers={"Authorization": "Bearer demo:admin"})
    assert code1 == 401
    assert code2 == 401


def test_production_s3_missing_bucket_fails_closed(monkeypatch):
    _set_valid_prod_env(monkeypatch)
    with pytest.raises(ServiceUnavailableError):
        create_evidence_upload_url("DEL-100", "proof.jpg", "image/jpeg")


def test_production_integration_status_never_fakes_connected_on_failure(monkeypatch):
    _set_valid_prod_env(monkeypatch)
    monkeypatch.setenv("S3_BUCKET", "missing-bucket-name")
    monkeypatch.setenv("SNS_TOPIC_ARN", "arn:aws:sns:ap-south-1:123456789012:missing")

    # Without probing, services are strictly 'configured' — NOT 'connected'.
    unprobed = get_integration_status(probe_live=False)
    assert unprobed["app_mode"] == "PRODUCTION"
    assert unprobed["demo_mode"] is False
    assert unprobed["services"]["dynamodb"]["status"] == "configured"
    assert unprobed["services"]["cognito"]["status"] == "configured"
    assert unprobed["overall_status"] == "configured"

    # When probes fail (monkeypatched), services must report 'unavailable' — NEVER 'connected'.
    def boom(*args, **kwargs):
        raise RuntimeError("Network unreachable")

    monkeypatch.setattr("common.aws_services._probe_dynamodb", lambda *a: ("unavailable", "DynamoDB unreachable"))
    monkeypatch.setattr("common.aws_services._probe_cognito", lambda *a: ("unavailable", "Cognito unreachable"))

    monkeypatch.setattr("common.aws_services._probe_sns", lambda *a: ("unavailable", "SNS unreachable"))

    failed = get_integration_status(probe_live=True)
    assert failed["services"]["dynamodb"]["status"] == "unavailable"
    assert failed["services"]["cognito"]["status"] == "unavailable"
    # S3 is configured but deliberately not live-probed (least-privilege mode).
    assert failed["services"]["s3"]["status"] == "configured"
    assert failed["overall_status"] == "unavailable"


def test_demo_mode_status_is_explicitly_labeled(monkeypatch):
    monkeypatch.setenv("APP_MODE", "DEMO")
    monkeypatch.setenv("DB_BACKEND", "memory")
    monkeypatch.setenv("AUTH_MODE", "demo")
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.setenv("SEED_DEMO_DATA", "false")
    monkeypatch.delenv("S3_BUCKET", raising=False)
    monkeypatch.delenv("SNS_TOPIC_ARN", raising=False)

    status = get_integration_status(probe_live=False)
    assert status["app_mode"] == "DEMO"
    assert status["demo_mode"] is True
    assert status["overall_status"] == "demo"
    assert status["services"]["dynamodb"]["status"] == "local_demo"
    assert status["services"]["cognito"]["status"] == "local_demo"


def test_production_with_empty_moto_dynamodb_has_no_sample_data_and_honest_weather(monkeypatch):
    boto3 = pytest.importorskip("boto3")
    moto = pytest.importorskip("moto")

    with moto.mock_aws():
        _set_valid_prod_env(monkeypatch, table_name="warmroute-prod-empty")
        ddb = boto3.client("dynamodb", region_name="ap-south-1")
        ddb.create_table(
            TableName="warmroute-prod-empty",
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

        set_store_for_testing(None)
        try:
            claims = {
                "sub": "cognito-admin-123",
                "email": "lead@ngo.org",
                "name": "Lead Coordinator",
                "cognito:groups": ["admin"],
            }
            code, dash = _invoke("GET", "/api/dashboard", claims=claims)
            assert code == 200
            assert dash["app_mode"] == "PRODUCTION"
            assert dash["demo_mode"] is False
            # Zero sample data may appear in production!
            assert dash["metrics"]["total_donations_count"] == 0
            assert dash["metrics"]["total_shelters"] == 0
            assert dash["metrics"]["open_requests_count"] == 0
            assert dash["weather"]["verified"] is False
            assert dash["weather"]["temperature_c"] is None

            # Verify live DynamoDB probe reports 'connected' while unconfigured S3/SNS report 'unverified'.
            probed = get_integration_status(probe_live=True)
            assert probed["services"]["dynamodb"]["status"] == "connected"
            assert probed["services"]["s3"]["status"] == "unverified"
            assert probed["services"]["sns"]["status"] == "unverified"
        finally:
            set_store_for_testing(None)
