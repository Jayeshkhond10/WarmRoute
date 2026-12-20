"""HMAC-signed opaque QR payload generation & constant-time verification.

Security guarantee:
  QR codes encode ONLY an opaque delivery identifier and HMAC signature:
    ``WR1.<DELIVERY_ID>.<SIGNATURE>``
  Zero beneficiary names, contact info, addresses, or private shelter details
  are ever embedded in a QR code.
"""

from __future__ import annotations

import hashlib
import hmac

from common.config import get_settings


def _sign(delivery_id: str, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), delivery_id.encode("utf-8"), hashlib.sha256).hexdigest()
    return digest[:16].upper()


def generate_qr_payload(delivery_id: str, secret: str | None = None) -> str:
    """Return a signed opaque token safe to encode into a physical or digital QR code."""
    key = secret if secret is not None else get_settings().qr_secret
    sig = _sign(delivery_id, key)
    return f"WR1.{delivery_id}.{sig}"


def verify_qr_payload(delivery_id: str, token: str, secret: str | None = None) -> bool:
    """Verify a scanned QR payload matches the expected delivery ID using constant-time compare."""
    if not token or not isinstance(token, str):
        return False
    parts = token.strip().split(".")
    if len(parts) != 3:
        return False
    version, token_delivery_id, provided_sig = parts
    if version != "WR1" or token_delivery_id != delivery_id:
        return False
    key = secret if secret is not None else get_settings().qr_secret
    expected_sig = _sign(delivery_id, key)
    return hmac.compare_digest(provided_sig.upper(), expected_sig)
