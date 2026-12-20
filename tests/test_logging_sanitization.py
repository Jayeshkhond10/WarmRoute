"""Tests verifying backend logging never exposes secrets, notification contents, or raw tracebacks."""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

from common.aws_services import (
    _probe_cognito,
    _probe_dynamodb,
    _probe_sns,
    create_evidence_upload_url,
    publish_notification,
)
from common.validation import ServiceUnavailableError
from handlers.api_router import handler


class _FakeAwsClientError(Exception):
    def __init__(self, message: str, code: str = "AccessDeniedException"):
        super().__init__(message)
        self.response = {"Error": {"Code": code, "Message": message}}


def _set_prod_env(monkeypatch):
    monkeypatch.setenv("APP_MODE", "PRODUCTION")
    monkeypatch.setenv("ENVIRONMENT", "prod")
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    monkeypatch.setenv("DB_BACKEND", "dynamodb")
    monkeypatch.setenv("DYNAMODB_TABLE", "warmroute-prod-main")
    monkeypatch.setenv("AUTH_MODE", "cognito")
    monkeypatch.setenv("COGNITO_USER_POOL_ID", "ap-south-1_Pool123")
    monkeypatch.setenv("COGNITO_CLIENT_ID", "client1234567890")
    monkeypatch.setenv(
        "QR_SIGNING_SECRET_ARN",
        "arn:aws:secretsmanager:ap-south-1:123456789012:secret:warmroute-prod-qr-signing-secret-AbCdEf",
    )
    monkeypatch.delenv("QR_SIGNING_SECRET", raising=False)
    monkeypatch.setenv("DEMO_MODE", "false")
    monkeypatch.setenv("SEED_DEMO_DATA", "false")


def test_publish_notification_omits_subject_and_message_in_logs(monkeypatch, caplog):
    secret_subject = "Urgent Alert for Beneficiary Jane Doe"
    secret_message = "Deliver to Phone +91-99999-00000 token=SECRET_QR_TOKEN"

    # DEMO mode without SNS topic
    monkeypatch.setenv("APP_MODE", "DEMO")
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.delenv("SNS_TOPIC_ARN", raising=False)
    with caplog.at_level(logging.INFO, logger="warmroute.aws"):
        caplog.clear()
        res_demo = publish_notification(secret_subject, secret_message)
    assert res_demo["sent"] is True
    assert "Jane Doe" not in caplog.text
    assert "99999" not in caplog.text
    assert "SECRET_QR_TOKEN" not in caplog.text

    # PRODUCTION mode without SNS topic
    _set_prod_env(monkeypatch)
    monkeypatch.delenv("SNS_TOPIC_ARN", raising=False)
    with caplog.at_level(logging.WARNING, logger="warmroute.aws"):
        caplog.clear()
        res_prod = publish_notification(secret_subject, secret_message)
    assert res_prod["sent"] is False
    assert "Jane Doe" not in caplog.text
    assert "99999" not in caplog.text
    assert "SECRET_QR_TOKEN" not in caplog.text


def test_aws_services_sanitize_exception_messages(monkeypatch, caplog):
    _set_prod_env(monkeypatch)
    monkeypatch.setenv("SNS_TOPIC_ARN", "arn:aws:sns:ap-south-1:123456789012:alerts")
    monkeypatch.setenv("S3_BUCKET", "warmroute-prod-evidence")

    secret_detail = "aws_secret_access_key=LEAKED_KEY presigned=https://secret.example/sig"

    class _BoomClient:
        def publish(self, **kwargs):
            raise _FakeAwsClientError(secret_detail, code="AuthorizationError")

        def generate_presigned_url(self, **kwargs):
            raise _FakeAwsClientError(secret_detail, code="AccessDenied")

        def describe_table(self, **kwargs):
            raise _FakeAwsClientError(secret_detail, code="ResourceNotFoundException")

        def describe_user_pool(self, **kwargs):
            raise _FakeAwsClientError(secret_detail, code="AccessDeniedException")

        def get_topic_attributes(self, **kwargs):
            raise _FakeAwsClientError(secret_detail, code="NotFound")

    import boto3

    monkeypatch.setattr(boto3, "client", lambda *a, **kw: _BoomClient())

    with caplog.at_level(logging.WARNING, logger="warmroute.aws"):
        caplog.clear()
        res = publish_notification("Sensitive Subject", "Sensitive Body")
        assert res["sent"] is False
        assert "AWS error: AuthorizationError" in caplog.text

        with pytest.raises(ServiceUnavailableError):
            create_evidence_upload_url("DEL-1", "proof.jpg", "image/jpeg")
        assert "AWS error: AccessDenied" in caplog.text

        assert _probe_dynamodb("warmroute-prod-main", "ap-south-1")[0] == "unavailable"
        assert "AWS error: ResourceNotFoundException" in caplog.text

        assert _probe_cognito("ap-south-1_Pool123", "ap-south-1")[0] == "unavailable"
        assert "AWS error: AccessDeniedException" in caplog.text

        assert _probe_sns("arn:aws:sns:ap-south-1:123456789012:alerts", "ap-south-1")[0] == "unavailable"
        assert "AWS error: NotFound" in caplog.text

    assert "LEAKED_KEY" not in caplog.text
    assert "https://secret.example" not in caplog.text
    assert "Sensitive Subject" not in caplog.text
    assert "Sensitive Body" not in caplog.text


def test_api_router_logs_sanitized_aws_and_unexpected_errors(monkeypatch, caplog):
    _set_prod_env(monkeypatch)
    raw_secret_msg = "token=Bearer_SECRET_JWT aws_key=AKIA_SECRET_VALUE"

    # 1. AWS connectivity error with API Gateway requestId
    def raise_aws_err(_user):
        class BotocoreFakeError(Exception):
            __module__ = "botocore.exceptions"

        raise BotocoreFakeError(raw_secret_msg)

    monkeypatch.setattr("handlers.api_router._handle_dashboard", raise_aws_err)
    event = {
        "requestContext": {
            "http": {"method": "GET", "path": "/api/dashboard"},
            "requestId": "req-abc-123",
            "authorizer": {"jwt": {"claims": {"sub": "u-1", "cognito:groups": ["admin"]}}},
        },
        "rawPath": "/api/dashboard",
        "headers": {},
        "queryStringParameters": {},
        "body": "",
    }
    with caplog.at_level(logging.ERROR, logger="warmroute.api"):
        caplog.clear()
        resp = handler(event, None)

    assert resp["statusCode"] == 503
    assert "GET /api/dashboard" in caplog.text
    assert "BotocoreFakeError" in caplog.text
    assert "request_id=req-abc-123" in caplog.text
    assert raw_secret_msg not in caplog.text
    assert all(rec.exc_info is None for rec in caplog.records)

    # 2. Unexpected internal error with Lambda context aws_request_id (no traceback logged)
    def raise_unexpected(_user):
        raise RuntimeError(raw_secret_msg)

    monkeypatch.setattr("handlers.api_router._handle_dashboard", raise_unexpected)
    ctx = SimpleNamespace(aws_request_id="lambda-req-999")
    with caplog.at_level(logging.ERROR, logger="warmroute.api"):
        caplog.clear()
        resp2 = handler(event | {"requestContext": {"http": {"method": "GET", "path": "/api/dashboard"}, "authorizer": {"jwt": {"claims": {"sub": "u-1", "cognito:groups": ["admin"]}}}}}, ctx)

    assert resp2["statusCode"] == 500
    assert "GET /api/dashboard" in caplog.text
    assert "RuntimeError" in caplog.text
    assert "request_id=lambda-req-999" in caplog.text
    assert raw_secret_msg not in caplog.text
    assert all(rec.exc_info is None for rec in caplog.records)

    # 3. Unexpected error without any request ID
    with caplog.at_level(logging.ERROR, logger="warmroute.api"):
        caplog.clear()
        resp3 = handler(event | {"requestContext": {"http": {"method": "GET", "path": "/api/dashboard"}, "authorizer": {"jwt": {"claims": {"sub": "u-1", "cognito:groups": ["admin"]}}}}}, None)

    assert resp3["statusCode"] == 500
    assert "RuntimeError" in caplog.text
    assert "request_id=" not in caplog.text
    assert raw_secret_msg not in caplog.text
    assert all(rec.exc_info is None for rec in caplog.records)
