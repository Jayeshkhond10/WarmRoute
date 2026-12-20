"""Authentication and server-side RBAC authorization for WarmRoute."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

from .config import VALID_ROLES, get_settings
from .validation import ForbiddenError, UnauthorizedError


DEMO_USERS = {
    "admin": {
        "user_id": "USR-ADMIN-001",
        "name": "Priya Nair (NGO Coordinator)",
        "email": "coordinator@warmroute.org",
        "role": "admin",
        "organization": "WarmRoute Relief Foundation",
    },
    "donor": {
        "user_id": "USR-DONOR-001",
        "name": "Arjun Mehta (Donor)",
        "email": "arjun.mehta@example.org",
        "role": "donor",
        "organization": "Northside Apparel Drive",
    },
    "shelter": {
        "user_id": "USR-SHELTER-001",
        "name": "Meera Sharma (Shelter Lead)",
        "email": "meera@ashraynight.org",
        "role": "shelter",
        "organization": "Ashray Night Shelter",
        "shelter_id": "SHL-001",
    },
    "volunteer": {
        "user_id": "USR-VOL-001",
        "name": "Rohan Verma (Volunteer)",
        "email": "rohan.v@warmroute.org",
        "role": "volunteer",
        "organization": "City Winter Volunteers",
    },
}


@dataclass(frozen=True)
class AuthUser:
    user_id: str
    email: str
    name: str
    role: str
    organization: str = ""
    shelter_id: str | None = None
    is_demo: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "email": self.email,
            "name": self.name,
            "role": self.role,
            "organization": self.organization,
            "shelter_id": self.shelter_id,
            "is_demo": self.is_demo,
        }


def _normalize_headers(headers: dict[str, Any] | None) -> dict[str, str]:
    if not headers:
        return {}
    return {str(k).lower(): str(v) for k, v in headers.items() if v is not None}


def _extract_cognito_claims(event: dict[str, Any]) -> dict[str, Any] | None:
    request_ctx = event.get("requestContext") or {}
    authorizer = request_ctx.get("authorizer") or {}
    # API Gateway HTTP API (v2) JWT authorizer
    jwt_block = authorizer.get("jwt")
    if isinstance(jwt_block, dict) and isinstance(jwt_block.get("claims"), dict):
        return jwt_block["claims"]
    # API Gateway REST API (v1) Cognito authorizer
    claims = authorizer.get("claims")
    if isinstance(claims, dict):
        return claims
    return None


def _role_from_claims(claims: dict[str, Any]) -> str:
    raw_groups = claims.get("cognito:groups")
    groups: list[str] = []
    if isinstance(raw_groups, list):
        groups = [str(g).strip().lower() for g in raw_groups]
    elif isinstance(raw_groups, str):
        # HTTP API serializes list claims as "[admin]" or comma-separated strings
        cleaned = raw_groups.strip("[] ")
        groups = [part.strip(" '\"").lower() for part in cleaned.split(",") if part.strip()]

    for candidate in ("admin", "shelter", "volunteer", "donor"):
        if candidate in groups:
            return candidate
    custom_role = str(claims.get("custom:role", "")).strip().lower()
    if custom_role in VALID_ROLES:
        return custom_role
    return "donor"


def authenticate(event: dict[str, Any]) -> AuthUser:
    """Authenticate an API Gateway request using Cognito JWT claims or explicit demo mode."""
    settings = get_settings()
    claims = _extract_cognito_claims(event)
    if claims:
        user_id = str(claims.get("sub") or claims.get("username") or "").strip()
        if not user_id:
            raise UnauthorizedError("Invalid identity token claims")
        role = _role_from_claims(claims)
        return AuthUser(
            user_id=user_id,
            email=str(claims.get("email", "")),
            name=str(claims.get("name") or claims.get("cognito:username") or user_id),
            role=role,
            organization=str(claims.get("custom:organization", "")),
            shelter_id=claims.get("custom:shelter_id") or None,
            is_demo=False,
        )

    # Demo mode is strictly disabled in PRODUCTION or whenever AUTH_MODE != 'demo'.
    if settings.is_production or settings.auth_mode != "demo":
        raise UnauthorizedError("Valid Cognito authorization token required")

    headers = _normalize_headers(event.get("headers"))
    requested_role = headers.get("x-demo-role", "").strip().lower()
    if not requested_role:
        auth_header = headers.get("authorization", "")
        if auth_header.lower().startswith("bearer demo:"):
            requested_role = auth_header.split(":", 1)[1].strip().lower()

    if requested_role not in DEMO_USERS:
        raise UnauthorizedError("Authentication required. Provide a valid token or demo role.")

    preset = DEMO_USERS[requested_role]
    custom_user_id = headers.get("x-demo-user-id", "").strip()
    custom_user_name = headers.get("x-demo-user-name", "").strip()
    return AuthUser(
        user_id=custom_user_id or preset["user_id"],
        email=preset["email"],
        name=custom_user_name or preset["name"],
        role=preset["role"],
        organization=preset.get("organization", ""),
        shelter_id=preset.get("shelter_id"),
        is_demo=True,
    )


def require_roles(user: AuthUser, allowed_roles: Iterable[str]) -> None:
    allowed = set(allowed_roles)
    if user.role not in allowed:
        raise ForbiddenError(
            f"Role '{user.role}' is not authorized for this operation. Allowed: {', '.join(sorted(allowed))}"
        )
