"""Environment-driven configuration and fail-closed mode validation for WarmRoute."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


DEFAULT_SCORING_WEIGHTS = {
    "urgency": 0.30,
    "need": 0.25,
    "shortage": 0.20,
    "weather": 0.15,
    "proximity": 0.10,
}

DEFAULT_NEED_FRESH_HOURS = 48
DEFAULT_WEATHER_MAX_AGE_HOURS = 12
DEFAULT_LOCAL_QR_SECRET = "warmroute-local-dev-secret-change-in-prod"
MIN_QR_SECRET_LENGTH = 32
VALID_APP_MODES = ("DEMO", "PRODUCTION")
VALID_CATEGORIES = (
    "Blankets",
    "Jackets",
    "Sweaters",
    "Thermal Wear",
    "Gloves & Caps",
    "Socks",
    "Sleeping Bags",
    "Hygiene & Winter Kits",
)
VALID_ROLES = ("admin", "donor", "shelter", "volunteer")
VALID_URGENCY_LEVELS = ("CRITICAL", "HIGH", "MEDIUM", "LOW")
VALID_DELIVERY_STATUSES = (
    "PENDING",
    "READY_FOR_PICKUP",
    "PICKED_UP",
    "IN_TRANSIT",
    "DELIVERED",
    "CANCELLED",
)

# Allowed delivery state transitions (enforced server-side)
ALLOWED_DELIVERY_TRANSITIONS = {
    "PENDING": {"READY_FOR_PICKUP", "CANCELLED"},
    "READY_FOR_PICKUP": {"PICKED_UP", "CANCELLED"},
    "PICKED_UP": {"IN_TRANSIT", "DELIVERED", "CANCELLED"},
    "IN_TRANSIT": {"DELIVERED", "CANCELLED"},
    "DELIVERED": set(),
    "CANCELLED": set(),
}


def _bool_env(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _resolve_app_mode() -> str:
    explicit = os.getenv("APP_MODE", "").strip().upper()
    if explicit in VALID_APP_MODES:
        return explicit
    # Infer conservatively: any AWS-backed or prod environment defaults to PRODUCTION.
    env = os.getenv("ENVIRONMENT", "dev").strip().lower()
    db_backend = os.getenv("DB_BACKEND", "memory").strip().lower()
    auth_mode = os.getenv("AUTH_MODE", "demo").strip().lower()
    if env == "prod" or db_backend == "dynamodb" or auth_mode == "cognito":
        return "PRODUCTION"
    if _bool_env("DEMO_MODE", False):
        return "DEMO"
    return "PRODUCTION"


@dataclass(frozen=True)
class Settings:
    app_mode: str = field(default_factory=_resolve_app_mode)
    env: str = field(default_factory=lambda: os.getenv("ENVIRONMENT", "dev").strip().lower())
    aws_region: str = field(default_factory=lambda: os.getenv("AWS_REGION", "ap-south-1").strip())
    db_backend: str = field(default_factory=lambda: os.getenv("DB_BACKEND", "memory").strip().lower())
    table_name: str = field(default_factory=lambda: os.getenv("DYNAMODB_TABLE", "").strip())
    auth_mode: str = field(default_factory=lambda: os.getenv("AUTH_MODE", "demo").strip().lower())
    cognito_user_pool_id: str = field(default_factory=lambda: os.getenv("COGNITO_USER_POOL_ID", "").strip())
    cognito_client_id: str = field(default_factory=lambda: os.getenv("COGNITO_CLIENT_ID", "").strip())
    s3_bucket: str = field(default_factory=lambda: os.getenv("S3_BUCKET", "").strip())
    sns_topic_arn: str = field(default_factory=lambda: os.getenv("SNS_TOPIC_ARN", "").strip())
    qr_secret_arn: str = field(default_factory=lambda: os.getenv("QR_SIGNING_SECRET_ARN", "").strip())
    qr_secret: str = field(default_factory=lambda: os.getenv("QR_SIGNING_SECRET", ""))
    cors_origin: str = field(default_factory=lambda: os.getenv("CORS_ORIGIN", "*").strip())
    demo_mode: bool = field(default_factory=lambda: _bool_env("DEMO_MODE", False))
    seed_demo_data: bool = field(default_factory=lambda: _bool_env("SEED_DEMO_DATA", False))

    @property
    def is_production(self) -> bool:
        return self.app_mode == "PRODUCTION"

    @property
    def is_demo(self) -> bool:
        return self.app_mode == "DEMO"


def validate_runtime_config(settings: Settings | None = None) -> list[str]:
    """Return configuration issues; never allows DEMO fallbacks in PRODUCTION."""
    s = settings or get_settings()
    issues: list[str] = []

    if s.is_production:
        if s.demo_mode:
            issues.append("DEMO_MODE cannot be enabled when APP_MODE=PRODUCTION.")
        if s.seed_demo_data:
            issues.append("SEED_DEMO_DATA cannot be enabled when APP_MODE=PRODUCTION.")
        if s.db_backend != "dynamodb":
            issues.append("DB_BACKEND must be 'dynamodb' in PRODUCTION (in-memory store is forbidden).")
        if not s.table_name:
            issues.append("DYNAMODB_TABLE is required in PRODUCTION.")
        if s.auth_mode != "cognito":
            issues.append("AUTH_MODE must be 'cognito' in PRODUCTION (demo authentication is forbidden).")
        if not s.cognito_user_pool_id or not s.cognito_client_id:
            issues.append("COGNITO_USER_POOL_ID and COGNITO_CLIENT_ID are required in PRODUCTION.")
        if not s.qr_secret_arn:
            issues.append("QR_SIGNING_SECRET_ARN is required in PRODUCTION.")
        elif not s.qr_secret_arn.startswith("arn:aws:secretsmanager:"):
            issues.append("QR_SIGNING_SECRET_ARN must be a valid AWS Secrets Manager ARN.")
        if s.qr_secret:
            issues.append("Plaintext QR_SIGNING_SECRET is forbidden in PRODUCTION; use QR_SIGNING_SECRET_ARN.")
    elif s.app_mode not in VALID_APP_MODES:
        issues.append(f"APP_MODE must be DEMO or PRODUCTION (got '{s.app_mode}').")

    return issues


def get_settings() -> Settings:
    return Settings()
