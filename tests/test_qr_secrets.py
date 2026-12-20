"""Tests for AWS Secrets Manager QR signing secret retrieval, caching, and fail-closed behavior."""

from __future__ import annotations

import logging
import re

import pytest

from common.aws_services import clear_qr_secret_cache, get_qr_signing_secret
from common.config import DEFAULT_LOCAL_QR_SECRET
from common.validation import ServiceUnavailableError
from proof_of_warmth.qr_service import generate_qr_payload, verify_qr_payload

TEST_SECRET_ARN = "arn:aws:secretsmanager:ap-south-1:123456789012:secret:warmroute-prod-qr-signing-secret-AbCdEf"
TEST_STRONG_SECRET = "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8S9t0U1v2W3x4Y5z6"


class _FakeSecretsError(Exception):
    def __init__(self, message: str, code: str = "AccessDeniedException"):
        super().__init__(message)
        self.response = {"Error": {"Code": code, "Message": message}}


def _set_prod(monkeypatch, *, secret_arn: str | None = TEST_SECRET_ARN):
    clear_qr_secret_cache()
    monkeypatch.setenv("APP_MODE", "PRODUCTION")
    monkeypatch.setenv("ENVIRONMENT", "prod")
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    monkeypatch.setenv("DB_BACKEND", "dynamodb")
    monkeypatch.setenv("DYNAMODB_TABLE", "warmroute-prod-main")
    monkeypatch.setenv("AUTH_MODE", "cognito")
    monkeypatch.setenv("COGNITO_USER_POOL_ID", "ap-south-1_Pool123")
    monkeypatch.setenv("COGNITO_CLIENT_ID", "client1234567890")
    monkeypatch.setenv("DEMO_MODE", "false")
    monkeypatch.setenv("SEED_DEMO_DATA", "false")
    monkeypatch.delenv("QR_SIGNING_SECRET", raising=False)
    if secret_arn is None:
        monkeypatch.delenv("QR_SIGNING_SECRET_ARN", raising=False)
    else:
        monkeypatch.setenv("QR_SIGNING_SECRET_ARN", secret_arn)


def test_secrets_manager_retrieval_caching_and_qr_roundtrip(monkeypatch, caplog):
    _set_prod(monkeypatch)
    calls = {"count": 0}

    class _FakeClient:
        def get_secret_value(self, SecretId):
            assert SecretId == TEST_SECRET_ARN
            calls["count"] += 1
            return {"SecretString": TEST_STRONG_SECRET}

    import boto3

    monkeypatch.setattr(boto3, "client", lambda service, **kw: _FakeClient() if service == "secretsmanager" else None)

    with caplog.at_level(logging.DEBUG, logger="warmroute.aws"):
        token = generate_qr_payload("DEL-101")
        assert re.match(r"^WR1\.DEL-101\.[0-9A-F]{16}$", token)
        assert verify_qr_payload("DEL-101", token) is True
        assert verify_qr_payload("DEL-102", token) is False
        # Repeated calls must reuse cached secret rather than hitting Secrets Manager again.
        assert get_qr_signing_secret() == TEST_STRONG_SECRET

    assert calls["count"] == 1
    assert TEST_STRONG_SECRET not in caplog.text


def test_production_missing_or_invalid_arn_fails_closed(monkeypatch):
    _set_prod(monkeypatch, secret_arn=None)
    with pytest.raises(ServiceUnavailableError):
        get_qr_signing_secret()
    with pytest.raises(ServiceUnavailableError):
        generate_qr_payload("DEL-201")

    _set_prod(monkeypatch, secret_arn="not-a-valid-arn")
    with pytest.raises(ServiceUnavailableError):
        get_qr_signing_secret()


def test_production_retrieval_failure_fails_closed_and_sanitizes_logs(monkeypatch, caplog):
    _set_prod(monkeypatch)
    leaked_msg = f"SecretString={TEST_STRONG_SECRET} aws_secret=RAW_KEY"

    class _FailingClient:
        def get_secret_value(self, SecretId):
            raise _FakeSecretsError(leaked_msg, code="AccessDeniedException")

    import boto3

    monkeypatch.setattr(boto3, "client", lambda *a, **kw: _FailingClient())

    with caplog.at_level(logging.WARNING, logger="warmroute.aws"):
        caplog.clear()
        with pytest.raises(ServiceUnavailableError):
            generate_qr_payload("DEL-301")

    assert "AWS error: AccessDeniedException" in caplog.text
    assert TEST_STRONG_SECRET not in caplog.text
    assert "RAW_KEY" not in caplog.text
    assert "SecretString=" not in caplog.text


@pytest.mark.parametrize(
    "bad_response",
    [
        None,
        "not-a-dict",
        {},
        {"SecretString": None},
        {"SecretString": 12345},
        {"SecretString": "too-short"},
        {"SecretString": "   "},
        {"SecretString": DEFAULT_LOCAL_QR_SECRET},
    ],
)
def test_production_malformed_secret_response_fails_closed(monkeypatch, caplog, bad_response):
    _set_prod(monkeypatch)

    class _BadClient:
        def get_secret_value(self, SecretId):
            return bad_response

    import boto3

    monkeypatch.setattr(boto3, "client", lambda *a, **kw: _BadClient())

    with caplog.at_level(logging.WARNING, logger="warmroute.aws"):
        caplog.clear()
        with pytest.raises(ServiceUnavailableError):
            get_qr_signing_secret()

    assert DEFAULT_LOCAL_QR_SECRET not in caplog.text


def test_demo_mode_works_without_secrets_manager(monkeypatch):
    clear_qr_secret_cache()
    monkeypatch.setenv("APP_MODE", "DEMO")
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.delenv("QR_SIGNING_SECRET_ARN", raising=False)
    monkeypatch.delenv("QR_SIGNING_SECRET", raising=False)

    token = generate_qr_payload("DEL-DEMO-1")
    assert verify_qr_payload("DEL-DEMO-1", token) is True
    assert get_qr_signing_secret() == DEFAULT_LOCAL_QR_SECRET

    # Explicit local override still works in DEMO mode
    monkeypatch.setenv("QR_SIGNING_SECRET", "local-override-secret-value-123456")
    assert get_qr_signing_secret() == "local-override-secret-value-123456"
    assert verify_qr_payload("DEL-DEMO-1", token) is False
