"""Validation, sanitization, and domain exceptions for WarmRoute."""

from __future__ import annotations

import html
import math
import re
from datetime import datetime, timezone
from typing import Any

from .config import VALID_CATEGORIES, VALID_URGENCY_LEVELS


class WarmRouteError(Exception):
    """Base application error mapped to HTTP status codes."""

    def __init__(self, message: str, status_code: int = 400, code: str = "BAD_REQUEST", details: Any = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.details = details


class ValidationError(WarmRouteError):
    def __init__(self, message: str, details: Any = None):
        super().__init__(message, status_code=400, code="VALIDATION_ERROR", details=details)


class UnauthorizedError(WarmRouteError):
    def __init__(self, message: str = "Authentication required"):
        super().__init__(message, status_code=401, code="UNAUTHORIZED")


class ForbiddenError(WarmRouteError):
    def __init__(self, message: str = "You do not have permission to perform this action"):
        super().__init__(message, status_code=403, code="FORBIDDEN")


class NotFoundError(WarmRouteError):
    def __init__(self, message: str = "Requested resource not found"):
        super().__init__(message, status_code=404, code="NOT_FOUND")


class ConflictError(WarmRouteError):
    def __init__(self, message: str = "Resource conflict or insufficient stock", details: Any = None):
        super().__init__(message, status_code=409, code="CONFLICT", details=details)


class ServiceUnavailableError(WarmRouteError):
    def __init__(self, message: str = "Required backend service is unavailable", details: Any = None):
        super().__init__(message, status_code=503, code="SERVICE_UNAVAILABLE", details=details)


class ConfigurationError(WarmRouteError):
    def __init__(self, message: str = "Server environment configuration is invalid", details: Any = None):
        super().__init__(message, status_code=500, code="CONFIGURATION_ERROR", details=details)


_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SAFE_FILENAME_RE = re.compile(r"[^a-zA-Z0-9._-]")


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso(value: str | None) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def sanitize_text(value: Any, field_name: str, max_length: int = 200, required: bool = True) -> str:
    if value is None:
        if required:
            raise ValidationError(f"{field_name} is required")
        return ""
    if not isinstance(value, str):
        value = str(value)
    cleaned = _CONTROL_CHARS_RE.sub("", value).strip()
    if required and not cleaned:
        raise ValidationError(f"{field_name} is required")
    if len(cleaned) > max_length:
        raise ValidationError(f"{field_name} must be at most {max_length} characters")
    return html.escape(cleaned, quote=False)


def sanitize_filename(filename: str) -> str:
    base = filename.replace("\\", "/").split("/")[-1].strip()
    cleaned = _SAFE_FILENAME_RE.sub("_", base)
    if not cleaned or cleaned in {".", ".."}:
        raise ValidationError("Invalid filename")
    return cleaned[:120]


def require_positive_int(value: Any, field_name: str, min_value: int = 1, max_value: int = 1_000_000) -> int:
    try:
        if isinstance(value, bool):
            raise ValueError("bool is not an int")
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"{field_name} must be a whole number") from exc
    if parsed < min_value or parsed > max_value:
        raise ValidationError(f"{field_name} must be between {min_value} and {max_value}")
    return parsed


def require_non_negative_int(value: Any, field_name: str, max_value: int = 1_000_000) -> int:
    return require_positive_int(value, field_name, min_value=0, max_value=max_value)


def require_float_range(value: Any, field_name: str, min_value: float, max_value: float) -> float:
    try:
        if isinstance(value, bool):
            raise ValueError("bool is not a float")
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"{field_name} must be a valid number") from exc
    if not math.isfinite(parsed) or parsed < min_value or parsed > max_value:
        raise ValidationError(f"{field_name} must be between {min_value} and {max_value}")
    return parsed


def require_category(value: Any) -> str:
    text = sanitize_text(value, "category", max_length=60)
    if text not in VALID_CATEGORIES:
        raise ValidationError(f"category must be one of: {', '.join(VALID_CATEGORIES)}")
    return text


def require_urgency(value: Any) -> str:
    text = sanitize_text(value, "urgency", max_length=20).upper()
    if text not in VALID_URGENCY_LEVELS:
        raise ValidationError(f"urgency must be one of: {', '.join(VALID_URGENCY_LEVELS)}")
    return text


def validate_coordinates(lat: Any, lon: Any) -> tuple[float, float]:
    latitude = require_float_range(lat, "latitude", -90.0, 90.0)
    longitude = require_float_range(lon, "longitude", -180.0, 180.0)
    return round(latitude, 6), round(longitude, 6)


def validate_scoring_weights(weights: dict[str, Any]) -> dict[str, float]:
    if not isinstance(weights, dict):
        raise ValidationError("weights must be an object")
    required_keys = ("urgency", "need", "shortage", "weather", "proximity")
    parsed: dict[str, float] = {}
    for key in required_keys:
        if key not in weights:
            raise ValidationError(f"Missing scoring weight: {key}")
        parsed[key] = round(require_float_range(weights[key], f"weights.{key}", 0.0, 1.0), 4)
    total = sum(parsed.values())
    if abs(total - 1.0) > 0.005:
        raise ValidationError(f"Scoring weights must sum to 1.00 (currently {total:.2f})")
    return parsed
