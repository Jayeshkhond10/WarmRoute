"""AWS service integrations (S3 presigned evidence uploads, SNS alerts, honest health probes)."""

from __future__ import annotations

import logging
from typing import Any

from .config import get_settings, validate_runtime_config
from .validation import ServiceUnavailableError, ValidationError, now_iso, sanitize_filename

logger = logging.getLogger("warmroute.aws")

ALLOWED_IMAGE_CONTENT_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}


def publish_notification(subject: str, message: str, metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    """Send an operational alert via Amazon SNS (or record locally only in DEMO mode)."""
    settings = get_settings()
    if not settings.sns_topic_arn:
        if settings.is_production:
            logger.warning("SNS topic ARN is not configured in PRODUCTION; notification not dispatched: %s", subject)
            return {
                "channel": "sns",
                "sent": False,
                "error": "Amazon SNS topic is not configured",
                "timestamp": now_iso(),
            }
        logger.info("Local demo notification (SNS not configured): %s — %s", subject, message)
        return {
            "channel": "local_log",
            "sent": True,
            "subject": subject,
            "timestamp": now_iso(),
        }
    try:
        import boto3

        sns = boto3.client("sns", region_name=settings.aws_region)
        attrs = {}
        if metadata:
            for k, v in list(metadata.items())[:5]:
                attrs[str(k)] = {"DataType": "String", "StringValue": str(v)}
        resp = sns.publish(
            TopicArn=settings.sns_topic_arn,
            Subject=subject[:95],
            Message=message,
            MessageAttributes=attrs,
        )
        return {
            "channel": "sns",
            "sent": True,
            "message_id": resp.get("MessageId"),
            "timestamp": now_iso(),
        }
    except Exception as exc:
        logger.warning("SNS publish failed: %s", exc)
        return {
            "channel": "sns",
            "sent": False,
            "error": "Notification dispatch failed",
            "timestamp": now_iso(),
        }


def create_evidence_upload_url(delivery_id: str, filename: str, content_type: str) -> dict[str, Any]:
    """Generate a safe presigned S3 PUT URL for delivery evidence photos."""
    if content_type not in ALLOWED_IMAGE_CONTENT_TYPES:
        raise ValidationError("Only JPEG, PNG, or WebP images are accepted for delivery evidence.")
    safe_name = sanitize_filename(filename)
    key = f"evidence/{delivery_id}/{safe_name}"
    settings = get_settings()

    if not settings.s3_bucket:
        if settings.is_production:
            raise ServiceUnavailableError(
                "Amazon S3 evidence bucket is not configured. Photo evidence upload is currently unavailable."
            )
        return {
            "mode": "local_stub",
            "object_key": key,
            "upload_url": None,
            "message": "S3 bucket is not configured in local demo mode. Evidence metadata will be recorded without uploading binary bytes.",
        }

    try:
        import boto3

        s3 = boto3.client("s3", region_name=settings.aws_region)
        presigned = s3.generate_presigned_url(
            ClientMethod="put_object",
            Params={
                "Bucket": settings.s3_bucket,
                "Key": key,
                "ContentType": content_type,
            },
            ExpiresIn=300,
        )
        return {
            "mode": "s3_presigned",
            "object_key": key,
            "upload_url": presigned,
            "expires_in_seconds": 300,
        }
    except Exception as exc:
        logger.warning("S3 presigned URL generation failed: %s", exc)
        raise ServiceUnavailableError("Failed to generate Amazon S3 upload URL. Verify bucket configuration and IAM permissions.") from exc


def _probe_error_label(exc: Exception) -> str:
    code = None
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        code = response.get("Error", {}).get("Code")
    if code:
        return f"AWS error: {code}"
    return type(exc).__name__


def _probe_dynamodb(table_name: str, region: str) -> tuple[str, str]:
    try:
        import boto3

        client = boto3.client("dynamodb", region_name=region)
        resp = client.describe_table(TableName=table_name)
        table_status = resp.get("Table", {}).get("TableStatus", "UNKNOWN")
        if table_status == "ACTIVE":
            return "connected", f"Table '{table_name}' is ACTIVE"
        return "configured", f"Table '{table_name}' status: {table_status}"
    except Exception as exc:
        logger.warning("DynamoDB health probe failed: %s", exc)
        return "unavailable", f"DynamoDB unreachable ({_probe_error_label(exc)})"


def _probe_cognito(user_pool_id: str, region: str) -> tuple[str, str]:
    try:
        import boto3

        client = boto3.client("cognito-idp", region_name=region)
        resp = client.describe_user_pool(UserPoolId=user_pool_id)
        pool_name = resp.get("UserPool", {}).get("Name", user_pool_id)
        return "connected", f"User Pool '{pool_name}' reachable"
    except Exception as exc:
        logger.warning("Cognito health probe failed: %s", exc)
        return "unavailable", f"Cognito unreachable ({_probe_error_label(exc)})"


def _probe_s3(bucket: str, region: str) -> tuple[str, str]:
    try:
        import boto3

        client = boto3.client("s3", region_name=region)
        client.head_bucket(Bucket=bucket)
        return "connected", f"Bucket '{bucket}' accessible"
    except Exception as exc:
        logger.warning("S3 health probe failed: %s", exc)
        return "unavailable", f"S3 bucket unreachable ({_probe_error_label(exc)})"


def _probe_sns(topic_arn: str, region: str) -> tuple[str, str]:
    try:
        import boto3

        client = boto3.client("sns", region_name=region)
        client.get_topic_attributes(TopicArn=topic_arn)
        return "connected", "SNS topic reachable"
    except Exception as exc:
        logger.warning("SNS health probe failed: %s", exc)
        return "unavailable", f"SNS topic unreachable ({_probe_error_label(exc)})"


def get_integration_status(probe_live: bool = False) -> dict[str, Any]:
    """Report actual runtime environment mode and honest AWS service health (no secrets).

    Service statuses strictly distinguish:
      - ``connected``:   Configured AND verified via live read-only AWS API probe.
      - ``configured``:  Configured in environment, not yet verified by a live probe.
      - ``unavailable``: Configured, but live probe failed (or required in production and missing).
      - ``unverified``:  Optional/unconfigured resource in production (cannot claim active).
      - ``local_demo``:  Running locally in explicit DEMO mode (InMemoryStore / demo auth).
    """
    settings = get_settings()
    config_issues = validate_runtime_config(settings)
    is_prod = settings.is_production

    # DynamoDB
    if settings.db_backend == "dynamodb" and settings.table_name:
        if probe_live:
            ddb_status, ddb_detail = _probe_dynamodb(settings.table_name, settings.aws_region)
        else:
            ddb_status, ddb_detail = "configured", f"Table '{settings.table_name}' configured (not yet probed)"
        ddb_mode = "Amazon DynamoDB"
    elif is_prod:
        ddb_status, ddb_detail = "unavailable", "Required DynamoDB configuration missing in PRODUCTION"
        ddb_mode = "Amazon DynamoDB (Misconfigured)"
    else:
        ddb_status, ddb_detail = "local_demo", "In-memory store with DynamoDB transaction semantics (DEMO)"
        ddb_mode = "Local InMemoryStore (DEMO)"

    # Cognito
    if settings.auth_mode == "cognito" and settings.cognito_user_pool_id and settings.cognito_client_id:
        if probe_live:
            cog_status, cog_detail = _probe_cognito(settings.cognito_user_pool_id, settings.aws_region)
        else:
            cog_status, cog_detail = "configured", "User Pool and App Client configured (not yet probed)"
        cog_mode = "Amazon Cognito JWT"
    elif is_prod:
        cog_status, cog_detail = "unavailable", "Required Cognito configuration missing in PRODUCTION"
        cog_mode = "Amazon Cognito JWT (Misconfigured)"
    else:
        cog_status, cog_detail = "local_demo", "Local role authentication (disabled in PRODUCTION)"
        cog_mode = "Demo Role Auth (DEMO)"

    # S3
    if settings.s3_bucket:
        if probe_live:
            s3_status, s3_detail = _probe_s3(settings.s3_bucket, settings.aws_region)
        else:
            s3_status, s3_detail = "configured", f"Bucket '{settings.s3_bucket}' configured (not yet probed)"
        s3_mode = "Amazon S3 Presigned Uploads"
    elif is_prod:
        s3_status, s3_detail = "unverified", "S3_BUCKET not configured; photo uploads unavailable"
        s3_mode = "Amazon S3 (Not Configured)"
    else:
        s3_status, s3_detail = "local_demo", "Local stub active in DEMO mode"
        s3_mode = "Local Stub (DEMO)"

    # SNS
    if settings.sns_topic_arn:
        if probe_live:
            sns_status, sns_detail = _probe_sns(settings.sns_topic_arn, settings.aws_region)
        else:
            sns_status, sns_detail = "configured", "SNS topic ARN configured (not yet probed)"
        sns_mode = "Amazon SNS Alerts"
    elif is_prod:
        sns_status, sns_detail = "unverified", "SNS_TOPIC_ARN not configured; alerts not dispatched"
        sns_mode = "Amazon SNS (Not Configured)"
    else:
        sns_status, sns_detail = "local_demo", "Notifications logged locally in DEMO mode"
        sns_mode = "Local Log (DEMO)"

    # EventBridge
    if is_prod and settings.db_backend == "dynamodb":
        eb_status, eb_detail = "unverified", "Deployed via SAM schedule (rate: 6 hours); check CloudWatch Logs to verify executions"
        eb_mode = "Amazon EventBridge Schedule"
    elif is_prod:
        eb_status, eb_detail = "unavailable", "DynamoDB backend required for scheduled NeedFresh checks"
        eb_mode = "Amazon EventBridge Schedule"
    else:
        eb_status, eb_detail = "local_demo", "Manual NeedFresh trigger available in Shelters view"
        eb_mode = "Manual Trigger (DEMO)"

    services = {
        "dynamodb": {
            "configured": settings.db_backend == "dynamodb" and bool(settings.table_name),
            "status": ddb_status,
            "mode": ddb_mode,
            "detail": ddb_detail,
            "table_name": settings.table_name if settings.db_backend == "dynamodb" else None,
        },
        "cognito": {
            "configured": settings.auth_mode == "cognito" and bool(settings.cognito_user_pool_id and settings.cognito_client_id),
            "status": cog_status,
            "mode": cog_mode,
            "detail": cog_detail,
        },
        "s3": {
            "configured": bool(settings.s3_bucket),
            "status": s3_status,
            "mode": s3_mode,
            "detail": s3_detail,
        },
        "sns": {
            "configured": bool(settings.sns_topic_arn),
            "status": sns_status,
            "mode": sns_mode,
            "detail": sns_detail,
        },
        "eventbridge": {
            "configured": settings.db_backend == "dynamodb",
            "status": eb_status,
            "mode": eb_mode,
            "detail": eb_detail,
        },
    }

    # Compute overall status honestly without letting an unprobed EventBridge schedule
    # mask a healthy core API or falsely degrade a freshly configured stack.
    core_services = (services["dynamodb"], services["cognito"])
    optional_io = (services["s3"], services["sns"])
    if not is_prod:
        overall_status = "demo"
    elif config_issues or any(s["status"] == "unavailable" for s in core_services):
        overall_status = "unavailable"
    elif any(s["status"] in {"unavailable", "unverified"} for s in optional_io):
        overall_status = "degraded"
    elif all(s["status"] == "connected" for s in core_services):
        overall_status = "healthy"
    else:
        overall_status = "configured"

    return {
        "app_mode": settings.app_mode,
        "environment": settings.env,
        "aws_region": settings.aws_region,
        "demo_mode": settings.is_demo,
        "db_backend": settings.db_backend,
        "auth_mode": settings.auth_mode,
        "config_valid": len(config_issues) == 0,
        "config_issues": config_issues,
        "overall_status": overall_status,
        "probed_live": probe_live,
        "checked_at": now_iso(),
        "services": services,
    }
