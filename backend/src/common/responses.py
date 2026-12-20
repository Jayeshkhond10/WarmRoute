"""Standardized API Gateway HTTP response helpers."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

from .config import get_settings
from .validation import WarmRouteError


class _DecimalEncoder(json.JSONEncoder):
    def default(self, obj: Any) -> Any:
        if isinstance(obj, Decimal):
            if obj % 1 == 0:
                return int(obj)
            return float(obj)
        return super().default(obj)


def _cors_headers() -> dict[str, str]:
    settings = get_settings()
    allow_headers = "Content-Type,Authorization"
    if settings.is_demo:
        allow_headers = "Content-Type,Authorization,X-Demo-Role,X-Demo-User-Id,X-Demo-User-Name"
    return {
        "Content-Type": "application/json",
        "Access-Control-Allow-Origin": settings.cors_origin,
        "Access-Control-Allow-Headers": allow_headers,
        "Access-Control-Allow-Methods": "GET,POST,PUT,PATCH,DELETE,OPTIONS",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
    }


def json_response(status_code: int, body: Any) -> dict[str, Any]:
    return {
        "statusCode": status_code,
        "headers": _cors_headers(),
        "body": json.dumps(body, cls=_DecimalEncoder),
    }


def ok(data: Any) -> dict[str, Any]:
    return json_response(200, data)


def created(data: Any) -> dict[str, Any]:
    return json_response(201, data)


def options_response() -> dict[str, Any]:
    return {
        "statusCode": 204,
        "headers": _cors_headers(),
        "body": "",
    }


def error_response(exc: Exception) -> dict[str, Any]:
    if isinstance(exc, WarmRouteError):
        payload: dict[str, Any] = {
            "error": exc.code,
            "message": exc.message,
        }
        if exc.details is not None:
            payload["details"] = exc.details
        return json_response(exc.status_code, payload)
    return json_response(
        500,
        {
            "error": "INTERNAL_ERROR",
            "message": "An unexpected server error occurred",
        },
    )
