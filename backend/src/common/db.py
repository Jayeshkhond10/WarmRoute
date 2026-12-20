"""DynamoDB repository layer with atomic StockLock conditional transactions.

Single-table design (table: ``warmroute-{env}-main``):
  PK / SK patterns:
    USER#<user_id>          / PROFILE
    DONATION#<donation_id>  / META
    INVENTORY#<category>    / CP#<cp_id>
    SHELTER#<shelter_id>    / PROFILE
    REQUEST#<request_id>    / META
    CP#<cp_id>              / META
    ALLOCATION#<alloc_id>   / META
    DELIVERY#<delivery_id>  / META
    DELIVERY#<delivery_id>  / AUDIT#<timestamp>#<event_id>
    AUDIT#<yyyymmdd>        / <timestamp>#<event_id>
    CONFIG#SYSTEM           / SETTINGS

Secondary Indexes (no full-table scans for common operations):
  GSI1 (GSI1PK, GSI1SK):
    ENTITY#USER             / <role>#<user_id>
    ENTITY#DONATION         / <status>#<donation_date>#<donation_id>
    ENTITY#SHELTER          / <area>#<shelter_id>
    ENTITY#REQUEST          / <status>#<urgency>#<request_id>
    ENTITY#COLLECTION_POINT / <cp_id>
    ENTITY#ALLOCATION       / <status>#<created_at>#<alloc_id>
    ENTITY#DELIVERY         / <status>#<updated_at>#<delivery_id>
    ENTITY#INVENTORY        / <category>#<cp_id>
    ENTITY#AUDIT            / <timestamp>#<event_id>
  GSI2 (GSI2PK, GSI2SK):
    CATEGORY#<category>     / CP#<cp_id>#DON#<donation_id>
    SHELTER#<shelter_id>    / REQUEST#<created_at>#<request_id>
    REQUEST#<request_id>    / ALLOC#<created_at>#<alloc_id>
    VOLUNTEER#<user_id>     / DELIVERY#<updated_at>#<delivery_id>
    DONATION#<donation_id>  / ALLOC#<created_at>#<alloc_id>
"""

from __future__ import annotations

import copy
import threading
import uuid
from decimal import Decimal
from typing import Any

from .config import (
    DEFAULT_NEED_FRESH_HOURS,
    DEFAULT_SCORING_WEIGHTS,
    DEFAULT_WEATHER_MAX_AGE_HOURS,
    get_settings,
    validate_runtime_config,
)
from .validation import ConfigurationError, ConflictError, NotFoundError, ServiceUnavailableError, now_iso


def to_dynamodb(value: Any) -> Any:
    """Convert floats to Decimal recursively for DynamoDB compatibility."""
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, list):
        return [to_dynamodb(v) for v in value]
    if isinstance(value, dict):
        return {k: to_dynamodb(v) for k, v in value.items()}
    return value


def from_dynamodb(value: Any) -> Any:
    """Convert Decimals back to int/float for API JSON responses."""
    if isinstance(value, Decimal):
        return int(value) if value % 1 == 0 else float(value)
    if isinstance(value, list):
        return [from_dynamodb(v) for v in value]
    if isinstance(value, dict):
        return {k: from_dynamodb(v) for k, v in value.items()}
    return value


def strip_keys(item: dict[str, Any] | None) -> dict[str, Any] | None:
    if item is None:
        return None
    internal = {"PK", "SK", "GSI1PK", "GSI1SK", "GSI2PK", "GSI2SK", "entity_type"}
    return {k: from_dynamodb(v) for k, v in item.items() if k not in internal}


def make_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"


class BaseStore:
    """Abstract interface implemented by InMemoryStore and DynamoDBStore."""

    def get_item(self, pk: str, sk: str) -> dict[str, Any] | None:
        raise NotImplementedError

    def put_item(self, item: dict[str, Any], condition_absent: bool = False) -> dict[str, Any]:
        raise NotImplementedError

    def query_pk(self, pk: str, sk_prefix: str = "", scan_forward: bool = True, limit: int = 200) -> list[dict[str, Any]]:
        raise NotImplementedError

    def query_gsi(
        self,
        index_name: str,
        pk_value: str,
        sk_prefix: str = "",
        scan_forward: bool = True,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        raise NotImplementedError

    def transact_write(self, operations: list[dict[str, Any]]) -> None:
        raise NotImplementedError

    def delete_item(self, pk: str, sk: str) -> None:
        raise NotImplementedError

    # --- High-level domain helpers ---

    def get_settings_record(self) -> dict[str, Any]:
        existing = self.get_item("CONFIG#SYSTEM", "SETTINGS")
        if existing:
            return strip_keys(existing) or {}
        settings = get_settings()
        if settings.is_demo:
            weather_default = {
                "city": "Delhi NCR",
                "temperature_c": 4.2,
                "min_temp_c": 2.5,
                "wind_chill_c": 1.1,
                "condition": "Cold Wave Advisory",
                "source": "Local Demonstration Weather Reading",
                "verified": True,
                "updated_at": now_iso(),
            }
        else:
            # In PRODUCTION, never seed fabricated weather measurements.
            weather_default = {
                "city": "",
                "temperature_c": None,
                "min_temp_c": None,
                "wind_chill_c": None,
                "condition": "Not configured",
                "source": "",
                "verified": False,
                "updated_at": None,
            }
        default = {
            "PK": "CONFIG#SYSTEM",
            "SK": "SETTINGS",
            "entity_type": "SETTINGS",
            "weights": dict(DEFAULT_SCORING_WEIGHTS),
            "need_fresh_hours": DEFAULT_NEED_FRESH_HOURS,
            "weather_max_age_hours": DEFAULT_WEATHER_MAX_AGE_HOURS,
            "weather": weather_default,
            "updated_at": now_iso(),
        }
        self.put_item(default)
        return strip_keys(default) or {}

    def save_settings_record(self, updates: dict[str, Any]) -> dict[str, Any]:
        current = self.get_item("CONFIG#SYSTEM", "SETTINGS") or {
            "PK": "CONFIG#SYSTEM",
            "SK": "SETTINGS",
            "entity_type": "SETTINGS",
            "weights": dict(DEFAULT_SCORING_WEIGHTS),
            "need_fresh_hours": DEFAULT_NEED_FRESH_HOURS,
            "weather_max_age_hours": DEFAULT_WEATHER_MAX_AGE_HOURS,
        }
        merged = {**from_dynamodb(current), **updates, "updated_at": now_iso()}
        merged["PK"] = "CONFIG#SYSTEM"
        merged["SK"] = "SETTINGS"
        self.put_item(merged)
        return strip_keys(merged) or {}

    def write_audit(
        self,
        action: str,
        actor_id: str,
        actor_name: str,
        actor_role: str,
        entity_type: str,
        entity_id: str,
        details: str,
    ) -> dict[str, Any]:
        ts = now_iso()
        day = ts[:10].replace("-", "")
        event_id = uuid.uuid4().hex[:8].upper()
        item = {
            "PK": f"AUDIT#{day}",
            "SK": f"{ts}#{event_id}",
            "GSI1PK": "ENTITY#AUDIT",
            "GSI1SK": f"{ts}#{event_id}",
            "entity_type": "AUDIT",
            "audit_id": f"AUD-{event_id}",
            "timestamp": ts,
            "action": action,
            "actor_id": actor_id,
            "actor_name": actor_name,
            "actor_role": actor_role,
            "target_type": entity_type,
            "target_id": entity_id,
            "details": details,
        }
        self.put_item(item)
        return strip_keys(item) or {}

    def add_delivery_audit(
        self,
        delivery_id: str,
        event: str,
        actor_name: str,
        actor_role: str,
        note: str,
    ) -> None:
        ts = now_iso()
        event_id = uuid.uuid4().hex[:6].upper()
        self.put_item(
            {
                "PK": f"DELIVERY#{delivery_id}",
                "SK": f"AUDIT#{ts}#{event_id}",
                "entity_type": "DELIVERY_AUDIT",
                "delivery_id": delivery_id,
                "timestamp": ts,
                "event": event,
                "actor_name": actor_name,
                "actor_role": actor_role,
                "note": note,
            }
        )

    def create_donation_atomic(self, donation: dict[str, Any]) -> dict[str, Any]:
        donation_id = donation["donation_id"]
        category = donation["category"]
        cp_id = donation["collection_point_id"]
        qty = int(donation["quantity"])
        ts = now_iso()

        item = {
            "PK": f"DONATION#{donation_id}",
            "SK": "META",
            "GSI1PK": "ENTITY#DONATION",
            "GSI1SK": f"{donation['status']}#{donation['donation_date']}#{donation_id}",
            "GSI2PK": f"CATEGORY#{category}",
            "GSI2SK": f"CP#{cp_id}#DON#{donation_id}",
            "entity_type": "DONATION",
            **donation,
            "version": 1,
            "created_at": ts,
            "updated_at": ts,
        }
        ops = [
            {
                "op": "put",
                "item": item,
                "condition": "attribute_not_exists",
            },
            {
                "op": "inventory_add",
                "pk": f"INVENTORY#{category}",
                "sk": f"CP#{cp_id}",
                "category": category,
                "collection_point_id": cp_id,
                "collection_point_name": donation.get("collection_point_name", cp_id),
                "total_delta": qty,
                "available_delta": qty,
                "reserved_delta": 0,
                "distributed_delta": 0,
                "updated_at": ts,
            },
        ]
        self.transact_write(ops)
        return strip_keys(item) or {}

    def adjust_donation_stock_atomic(
        self,
        donation: dict[str, Any],
        qty_delta: int,
        updated_fields: dict[str, Any],
    ) -> dict[str, Any]:
        """Atomically adjust donation and inventory counts when editing a donation."""
        donation_id = donation["donation_id"]
        category = donation["category"]
        cp_id = donation["collection_point_id"]
        ts = now_iso()

        new_total = int(donation["quantity"]) + qty_delta
        new_available = int(donation["available_qty"]) + qty_delta
        if new_available < 0:
            raise ConflictError(
                f"Cannot reduce donation below reserved/distributed stock. Available to reduce: {donation['available_qty']}"
            )
        new_status = updated_fields.get("status") or _compute_donation_status(
            new_total, new_available, int(donation["reserved_qty"]), int(donation["distributed_qty"])
        )
        updated = {
            **donation,
            **updated_fields,
            "quantity": new_total,
            "available_qty": new_available,
            "status": new_status,
            "version": int(donation.get("version", 1)) + 1,
            "updated_at": ts,
        }
        ops = [
            {
                "op": "donation_update_versioned",
                "pk": f"DONATION#{donation_id}",
                "sk": "META",
                "expected_version": int(donation.get("version", 1)),
                "item": {
                    "PK": f"DONATION#{donation_id}",
                    "SK": "META",
                    "GSI1PK": "ENTITY#DONATION",
                    "GSI1SK": f"{new_status}#{updated['donation_date']}#{donation_id}",
                    "GSI2PK": f"CATEGORY#{category}",
                    "GSI2SK": f"CP#{cp_id}#DON#{donation_id}",
                    "entity_type": "DONATION",
                    **updated,
                },
            },
        ]
        if qty_delta != 0:
            ops.append(
                {
                    "op": "inventory_add",
                    "pk": f"INVENTORY#{category}",
                    "sk": f"CP#{cp_id}",
                    "category": category,
                    "collection_point_id": cp_id,
                    "collection_point_name": updated.get("collection_point_name", cp_id),
                    "total_delta": qty_delta,
                    "available_delta": qty_delta,
                    "reserved_delta": 0,
                    "distributed_delta": 0,
                    "min_available_check": abs(qty_delta) if qty_delta < 0 else 0,
                    "updated_at": ts,
                }
            )
        self.transact_write(ops)
        return strip_keys(ops[0]["item"]) or {}

    def reserve_stock_lock(
        self,
        allocation_id: str,
        donation_id: str,
        request_id: str,
        category: str,
        cp_id: str,
        qty: int,
        allocation_item: dict[str, Any],
        is_new_allocation: bool = True,
    ) -> None:
        """StockLock: Atomically reserve donation + inventory stock with zero overselling."""
        if qty <= 0:
            raise ConflictError("Reservation quantity must be positive")
        ts = now_iso()

        ops: list[dict[str, Any]] = [
            {
                "op": "stock_reserve",
                "pk": f"DONATION#{donation_id}",
                "sk": "META",
                "qty": qty,
                "updated_at": ts,
            },
            {
                "op": "inventory_reserve",
                "pk": f"INVENTORY#{category}",
                "sk": f"CP#{cp_id}",
                "qty": qty,
                "updated_at": ts,
            },
            {
                "op": "request_allocate",
                "pk": f"REQUEST#{request_id}",
                "sk": "META",
                "qty": qty,
                "updated_at": ts,
            },
            {
                "op": "allocation_approve" if not is_new_allocation else "put",
                "pk": f"ALLOCATION#{allocation_id}",
                "sk": "META",
                "item": {
                    "PK": f"ALLOCATION#{allocation_id}",
                    "SK": "META",
                    "GSI1PK": "ENTITY#ALLOCATION",
                    "GSI1SK": f"APPROVED#{allocation_item.get('created_at', ts)}#{allocation_id}",
                    "GSI2PK": f"REQUEST#{request_id}",
                    "GSI2SK": f"ALLOC#{allocation_item.get('created_at', ts)}#{allocation_id}",
                    "entity_type": "ALLOCATION",
                    **allocation_item,
                    "status": "APPROVED",
                    "updated_at": ts,
                },
                "condition": "attribute_not_exists" if is_new_allocation else "status_recommended",
            },
        ]
        self.transact_write(ops)

    def release_stock_lock(
        self,
        donation_id: str,
        request_id: str,
        category: str,
        cp_id: str,
        qty: int,
        delivery_id: str | None = None,
        allocation_id: str | None = None,
        cancel_reason: str = "Cancelled",
    ) -> None:
        """Atomically release reserved stock back to available inventory."""
        ts = now_iso()
        ops: list[dict[str, Any]] = [
            {
                "op": "stock_release",
                "pk": f"DONATION#{donation_id}",
                "sk": "META",
                "qty": qty,
                "updated_at": ts,
            },
            {
                "op": "inventory_release",
                "pk": f"INVENTORY#{category}",
                "sk": f"CP#{cp_id}",
                "qty": qty,
                "updated_at": ts,
            },
            {
                "op": "request_release",
                "pk": f"REQUEST#{request_id}",
                "sk": "META",
                "qty": qty,
                "updated_at": ts,
            },
        ]
        if allocation_id:
            ops.append(
                {
                    "op": "allocation_set_status",
                    "pk": f"ALLOCATION#{allocation_id}",
                    "sk": "META",
                    "status": "CANCELLED",
                    "expected_not_status": "DELIVERED",
                    "reason": cancel_reason,
                    "updated_at": ts,
                }
            )
        if delivery_id:
            ops.append(
                {
                    "op": "delivery_set_status",
                    "pk": f"DELIVERY#{delivery_id}",
                    "sk": "META",
                    "status": "CANCELLED",
                    "expected_not_statuses": ["DELIVERED", "CANCELLED"],
                    "updated_at": ts,
                }
            )
        self.transact_write(ops)

    def commit_delivery_lock(
        self,
        delivery: dict[str, Any],
        verification_info: dict[str, Any],
    ) -> None:
        """Atomically convert reserved stock to distributed upon verified delivery."""
        ts = now_iso()
        qty = int(delivery["quantity"])
        ops: list[dict[str, Any]] = [
            {
                "op": "stock_distribute",
                "pk": f"DONATION#{delivery['donation_id']}",
                "sk": "META",
                "qty": qty,
                "updated_at": ts,
            },
            {
                "op": "inventory_distribute",
                "pk": f"INVENTORY#{delivery['category']}",
                "sk": f"CP#{delivery['collection_point_id']}",
                "qty": qty,
                "updated_at": ts,
            },
            {
                "op": "request_fulfill",
                "pk": f"REQUEST#{delivery['request_id']}",
                "sk": "META",
                "qty": qty,
                "updated_at": ts,
            },
            {
                "op": "delivery_deliver",
                "pk": f"DELIVERY#{delivery['delivery_id']}",
                "sk": "META",
                "verification": verification_info,
                "delivered_at": ts,
                "updated_at": ts,
            },
        ]
        if delivery.get("allocation_id"):
            ops.append(
                {
                    "op": "allocation_set_status",
                    "pk": f"ALLOCATION#{delivery['allocation_id']}",
                    "sk": "META",
                    "status": "DELIVERED",
                    "expected_not_status": "DELIVERED",
                    "reason": "Proof of Warmth verified",
                    "updated_at": ts,
                }
            )
        self.transact_write(ops)

    def claim_delivery_lock(self, delivery_id: str, volunteer_id: str, volunteer_name: str) -> dict[str, Any]:
        """Conditional write preventing two volunteers from claiming the same delivery."""
        ts = now_iso()
        self.transact_write(
            [
                {
                    "op": "delivery_claim",
                    "pk": f"DELIVERY#{delivery_id}",
                    "sk": "META",
                    "volunteer_id": volunteer_id,
                    "volunteer_name": volunteer_name,
                    "updated_at": ts,
                }
            ]
        )
        return strip_keys(self.get_item(f"DELIVERY#{delivery_id}", "META")) or {}


def _compute_donation_status(total: int, available: int, reserved: int, distributed: int) -> str:
    if total <= 0:
        return "EXHAUSTED"
    if distributed >= total:
        return "DELIVERED"
    if available == 0 and reserved > 0:
        return "RESERVED"
    if reserved > 0 or distributed > 0:
        return "PARTIALLY_ALLOCATED"
    return "AVAILABLE"


def _compute_request_status(required: int, allocated: int, fulfilled: int) -> str:
    if fulfilled >= required:
        return "FULFILLED"
    if allocated + fulfilled >= required:
        return "ALLOCATED"
    if allocated > 0 or fulfilled > 0:
        return "PARTIALLY_ALLOCATED"
    return "OPEN"


class InMemoryStore(BaseStore):
    """Thread-safe store mirroring DynamoDB conditional writes and atomic transactions."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._items: dict[tuple[str, str], dict[str, Any]] = {}

    def get_item(self, pk: str, sk: str) -> dict[str, Any] | None:
        with self._lock:
            item = self._items.get((pk, sk))
            return copy.deepcopy(item) if item is not None else None

    def put_item(self, item: dict[str, Any], condition_absent: bool = False) -> dict[str, Any]:
        key = (item["PK"], item["SK"])
        with self._lock:
            if condition_absent and key in self._items:
                raise ConflictError(f"Item already exists: {key[0]}")
            stored = copy.deepcopy(from_dynamodb(item))
            self._items[key] = stored
            return copy.deepcopy(stored)

    def delete_item(self, pk: str, sk: str) -> None:
        with self._lock:
            self._items.pop((pk, sk), None)

    def query_pk(self, pk: str, sk_prefix: str = "", scan_forward: bool = True, limit: int = 200) -> list[dict[str, Any]]:
        with self._lock:
            matches = [
                copy.deepcopy(v)
                for (ipk, isk), v in self._items.items()
                if ipk == pk and isk.startswith(sk_prefix)
            ]
        matches.sort(key=lambda x: x["SK"], reverse=not scan_forward)
        return matches[:limit]

    def query_gsi(
        self,
        index_name: str,
        pk_value: str,
        sk_prefix: str = "",
        scan_forward: bool = True,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        pk_attr = f"{index_name}PK"
        sk_attr = f"{index_name}SK"
        with self._lock:
            matches = [
                copy.deepcopy(v)
                for v in self._items.values()
                if v.get(pk_attr) == pk_value and str(v.get(sk_attr, "")).startswith(sk_prefix)
            ]
        matches.sort(key=lambda x: str(x.get(sk_attr, "")), reverse=not scan_forward)
        return matches[:limit]

    def transact_write(self, operations: list[dict[str, Any]]) -> None:
        # Execute all checks and mutations under a single re-entrant lock with snapshot rollback.
        with self._lock:
            staged = copy.deepcopy(self._items)
            try:
                for op in operations:
                    kind = op["op"]
                    if kind == "put":
                        item = copy.deepcopy(from_dynamodb(op["item"]))
                        key = (item["PK"], item["SK"])
                        if op.get("condition") == "attribute_not_exists" and key in staged:
                            raise ConflictError(f"Duplicate item rejected by StockLock: {key[0]}")
                        staged[key] = item

                    elif kind == "inventory_add":
                        key = (op["pk"], op["sk"])
                        existing = staged.get(key) or {
                            "PK": op["pk"],
                            "SK": op["sk"],
                            "GSI1PK": "ENTITY#INVENTORY",
                            "GSI1SK": f"{op['category']}#{op['collection_point_id']}",
                            "entity_type": "INVENTORY",
                            "category": op["category"],
                            "collection_point_id": op["collection_point_id"],
                            "collection_point_name": op["collection_point_name"],
                            "total_qty": 0,
                            "available_qty": 0,
                            "reserved_qty": 0,
                            "distributed_qty": 0,
                            "version": 0,
                        }
                        min_avail = int(op.get("min_available_check", 0))
                        if int(existing["available_qty"]) < min_avail:
                            raise ConflictError("Insufficient available inventory for adjustment")
                        existing["total_qty"] = int(existing["total_qty"]) + int(op["total_delta"])
                        existing["available_qty"] = int(existing["available_qty"]) + int(op["available_delta"])
                        existing["reserved_qty"] = int(existing["reserved_qty"]) + int(op["reserved_delta"])
                        existing["distributed_qty"] = int(existing["distributed_qty"]) + int(op["distributed_delta"])
                        existing["version"] = int(existing.get("version", 0)) + 1
                        existing["updated_at"] = op["updated_at"]
                        staged[key] = existing

                    elif kind == "donation_update_versioned":
                        key = (op["pk"], op["sk"])
                        existing = staged.get(key)
                        if not existing:
                            raise NotFoundError("Donation not found")
                        if int(existing.get("version", 1)) != int(op["expected_version"]):
                            raise ConflictError("Donation was modified concurrently; please retry")
                        staged[key] = copy.deepcopy(from_dynamodb(op["item"]))

                    elif kind == "stock_reserve":
                        key = (op["pk"], op["sk"])
                        existing = staged.get(key)
                        if not existing:
                            raise NotFoundError(f"Donation not found: {op['pk']}")
                        qty = int(op["qty"])
                        if int(existing["available_qty"]) < qty:
                            raise ConflictError(
                                f"StockLock blocked oversell: requested {qty}, available {existing['available_qty']} for {existing.get('donation_id')}"
                            )
                        existing["available_qty"] = int(existing["available_qty"]) - qty
                        existing["reserved_qty"] = int(existing["reserved_qty"]) + qty
                        existing["status"] = _compute_donation_status(
                            int(existing["quantity"]),
                            int(existing["available_qty"]),
                            int(existing["reserved_qty"]),
                            int(existing["distributed_qty"]),
                        )
                        existing["GSI1SK"] = f"{existing['status']}#{existing['donation_date']}#{existing['donation_id']}"
                        existing["version"] = int(existing.get("version", 1)) + 1
                        existing["updated_at"] = op["updated_at"]

                    elif kind == "inventory_reserve":
                        key = (op["pk"], op["sk"])
                        existing = staged.get(key)
                        if not existing:
                            raise ConflictError(f"Inventory bucket not found: {op['pk']} / {op['sk']}")
                        qty = int(op["qty"])
                        if int(existing["available_qty"]) < qty:
                            raise ConflictError(
                                f"StockLock blocked inventory oversell: requested {qty}, available {existing['available_qty']}"
                            )
                        existing["available_qty"] = int(existing["available_qty"]) - qty
                        existing["reserved_qty"] = int(existing["reserved_qty"]) + qty
                        existing["version"] = int(existing.get("version", 1)) + 1
                        existing["updated_at"] = op["updated_at"]

                    elif kind == "stock_release":
                        key = (op["pk"], op["sk"])
                        existing = staged.get(key)
                        if not existing:
                            raise NotFoundError("Donation not found")
                        qty = int(op["qty"])
                        if int(existing["reserved_qty"]) < qty:
                            raise ConflictError("Reserved stock is lower than release quantity")
                        existing["reserved_qty"] = int(existing["reserved_qty"]) - qty
                        existing["available_qty"] = int(existing["available_qty"]) + qty
                        existing["status"] = _compute_donation_status(
                            int(existing["quantity"]),
                            int(existing["available_qty"]),
                            int(existing["reserved_qty"]),
                            int(existing["distributed_qty"]),
                        )
                        existing["GSI1SK"] = f"{existing['status']}#{existing['donation_date']}#{existing['donation_id']}"
                        existing["version"] = int(existing.get("version", 1)) + 1
                        existing["updated_at"] = op["updated_at"]

                    elif kind == "inventory_release":
                        key = (op["pk"], op["sk"])
                        existing = staged.get(key)
                        if not existing:
                            raise ConflictError("Inventory bucket not found")
                        qty = int(op["qty"])
                        if int(existing["reserved_qty"]) < qty:
                            raise ConflictError("Reserved inventory is lower than release quantity")
                        existing["reserved_qty"] = int(existing["reserved_qty"]) - qty
                        existing["available_qty"] = int(existing["available_qty"]) + qty
                        existing["version"] = int(existing.get("version", 1)) + 1
                        existing["updated_at"] = op["updated_at"]

                    elif kind == "stock_distribute":
                        key = (op["pk"], op["sk"])
                        existing = staged.get(key)
                        if not existing:
                            raise NotFoundError("Donation not found")
                        qty = int(op["qty"])
                        if int(existing["reserved_qty"]) < qty:
                            raise ConflictError("Reserved stock insufficient to mark delivered")
                        existing["reserved_qty"] = int(existing["reserved_qty"]) - qty
                        existing["distributed_qty"] = int(existing["distributed_qty"]) + qty
                        existing["status"] = _compute_donation_status(
                            int(existing["quantity"]),
                            int(existing["available_qty"]),
                            int(existing["reserved_qty"]),
                            int(existing["distributed_qty"]),
                        )
                        existing["GSI1SK"] = f"{existing['status']}#{existing['donation_date']}#{existing['donation_id']}"
                        existing["version"] = int(existing.get("version", 1)) + 1
                        existing["updated_at"] = op["updated_at"]

                    elif kind == "inventory_distribute":
                        key = (op["pk"], op["sk"])
                        existing = staged.get(key)
                        if not existing:
                            raise ConflictError("Inventory bucket not found")
                        qty = int(op["qty"])
                        if int(existing["reserved_qty"]) < qty:
                            raise ConflictError("Reserved inventory insufficient to mark delivered")
                        existing["reserved_qty"] = int(existing["reserved_qty"]) - qty
                        existing["distributed_qty"] = int(existing["distributed_qty"]) + qty
                        existing["version"] = int(existing.get("version", 1)) + 1
                        existing["updated_at"] = op["updated_at"]

                    elif kind == "request_allocate":
                        key = (op["pk"], op["sk"])
                        existing = staged.get(key)
                        if not existing:
                            raise NotFoundError("Shelter request not found")
                        qty = int(op["qty"])
                        new_alloc = int(existing.get("allocated_qty", 0)) + qty
                        fulfilled = int(existing.get("fulfilled_qty", 0))
                        required = int(existing["required_qty"])
                        if new_alloc + fulfilled > required:
                            raise ConflictError(
                                f"Cannot over-allocate request {existing.get('request_id')}: remaining need is {required - int(existing.get('allocated_qty', 0)) - fulfilled}"
                            )
                        existing["allocated_qty"] = new_alloc
                        existing["status"] = _compute_request_status(required, new_alloc, fulfilled)
                        existing["GSI1SK"] = f"{existing['status']}#{existing['urgency']}#{existing['request_id']}"
                        existing["updated_at"] = op["updated_at"]

                    elif kind == "request_release":
                        key = (op["pk"], op["sk"])
                        existing = staged.get(key)
                        if not existing:
                            raise NotFoundError("Shelter request not found")
                        qty = int(op["qty"])
                        new_alloc = max(0, int(existing.get("allocated_qty", 0)) - qty)
                        existing["allocated_qty"] = new_alloc
                        existing["status"] = _compute_request_status(
                            int(existing["required_qty"]), new_alloc, int(existing.get("fulfilled_qty", 0))
                        )
                        existing["GSI1SK"] = f"{existing['status']}#{existing['urgency']}#{existing['request_id']}"
                        existing["updated_at"] = op["updated_at"]

                    elif kind == "request_fulfill":
                        key = (op["pk"], op["sk"])
                        existing = staged.get(key)
                        if not existing:
                            raise NotFoundError("Shelter request not found")
                        qty = int(op["qty"])
                        new_alloc = max(0, int(existing.get("allocated_qty", 0)) - qty)
                        new_fulfilled = int(existing.get("fulfilled_qty", 0)) + qty
                        existing["allocated_qty"] = new_alloc
                        existing["fulfilled_qty"] = new_fulfilled
                        existing["status"] = _compute_request_status(
                            int(existing["required_qty"]), new_alloc, new_fulfilled
                        )
                        existing["GSI1SK"] = f"{existing['status']}#{existing['urgency']}#{existing['request_id']}"
                        existing["updated_at"] = op["updated_at"]

                    elif kind == "allocation_approve":
                        key = (op["pk"], op["sk"])
                        existing = staged.get(key)
                        if not existing or existing.get("status") != "RECOMMENDED":
                            raise ConflictError("Allocation has already been processed or does not exist")
                        staged[key] = copy.deepcopy(from_dynamodb(op["item"]))

                    elif kind == "allocation_set_status":
                        key = (op["pk"], op["sk"])
                        existing = staged.get(key)
                        if not existing:
                            continue
                        if existing.get("status") == op.get("expected_not_status"):
                            raise ConflictError(f"Allocation already in status {op.get('expected_not_status')}")
                        existing["status"] = op["status"]
                        existing["GSI1SK"] = f"{op['status']}#{existing.get('created_at', op['updated_at'])}#{existing['allocation_id']}"
                        existing["decision_reason"] = op.get("reason", "")
                        existing["updated_at"] = op["updated_at"]

                    elif kind == "delivery_claim":
                        key = (op["pk"], op["sk"])
                        existing = staged.get(key)
                        if not existing:
                            raise NotFoundError("Delivery not found")
                        if existing.get("status") != "PENDING" or existing.get("volunteer_id"):
                            raise ConflictError("Delivery has already been claimed by another volunteer")
                        existing["volunteer_id"] = op["volunteer_id"]
                        existing["volunteer_name"] = op["volunteer_name"]
                        existing["status"] = "READY_FOR_PICKUP"
                        existing["GSI1SK"] = f"READY_FOR_PICKUP#{op['updated_at']}#{existing['delivery_id']}"
                        existing["GSI2PK"] = f"VOLUNTEER#{op['volunteer_id']}"
                        existing["GSI2SK"] = f"DELIVERY#{op['updated_at']}#{existing['delivery_id']}"
                        existing["updated_at"] = op["updated_at"]

                    elif kind == "delivery_set_status":
                        key = (op["pk"], op["sk"])
                        existing = staged.get(key)
                        if not existing:
                            raise NotFoundError("Delivery not found")
                        if existing.get("status") in op.get("expected_not_statuses", []):
                            raise ConflictError(f"Delivery cannot be changed from {existing.get('status')}")
                        existing["status"] = op["status"]
                        existing["GSI1SK"] = f"{op['status']}#{op['updated_at']}#{existing['delivery_id']}"
                        existing["updated_at"] = op["updated_at"]

                    elif kind == "delivery_deliver":
                        key = (op["pk"], op["sk"])
                        existing = staged.get(key)
                        if not existing:
                            raise NotFoundError("Delivery not found")
                        if existing.get("status") not in {"PICKED_UP", "IN_TRANSIT"}:
                            raise ConflictError(
                                f"Delivery must be PICKED_UP or IN_TRANSIT before confirming delivery (current: {existing.get('status')})"
                            )
                        existing["status"] = "DELIVERED"
                        existing["delivered_at"] = op["delivered_at"]
                        existing["verification"] = op["verification"]
                        existing["GSI1SK"] = f"DELIVERED#{op['updated_at']}#{existing['delivery_id']}"
                        existing["updated_at"] = op["updated_at"]

                    else:
                        raise ValueError(f"Unsupported transaction op: {kind}")

                self._items = staged
            except Exception:
                # Snapshot discarded; state remains untouched.
                raise


class DynamoDBStore(BaseStore):
    """Production AWS DynamoDB store using boto3 TransactWriteItems and conditional expressions."""

    def __init__(self, table_name: str, region_name: str) -> None:
        import boto3
        from boto3.dynamodb.conditions import Key
        from boto3.dynamodb.types import TypeSerializer

        self._table_name = table_name
        self._key_cls = Key
        self._serializer = TypeSerializer()
        self._dynamodb = boto3.resource("dynamodb", region_name=region_name)
        self._client = boto3.client("dynamodb", region_name=region_name)
        self._table = self._dynamodb.Table(table_name)

    def _serialize_item(self, item: dict[str, Any]) -> dict[str, Any]:
        return {k: self._serializer.serialize(v) for k, v in to_dynamodb(item).items()}

    def _serialize_value(self, value: Any) -> dict[str, Any]:
        return self._serializer.serialize(to_dynamodb(value))

    def get_item(self, pk: str, sk: str) -> dict[str, Any] | None:
        resp = self._table.get_item(Key={"PK": pk, "SK": sk})
        return resp.get("Item")

    def put_item(self, item: dict[str, Any], condition_absent: bool = False) -> dict[str, Any]:
        from botocore.exceptions import ClientError

        kwargs: dict[str, Any] = {"Item": to_dynamodb(item)}
        if condition_absent:
            kwargs["ConditionExpression"] = "attribute_not_exists(PK)"
        try:
            self._table.put_item(**kwargs)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                raise ConflictError(f"Item already exists: {item['PK']}") from exc
            raise
        return item

    def delete_item(self, pk: str, sk: str) -> None:
        self._table.delete_item(Key={"PK": pk, "SK": sk})

    def query_pk(self, pk: str, sk_prefix: str = "", scan_forward: bool = True, limit: int = 200) -> list[dict[str, Any]]:
        key_cond = self._key_cls("PK").eq(pk)
        if sk_prefix:
            key_cond = key_cond & self._key_cls("SK").begins_with(sk_prefix)
        resp = self._table.query(
            KeyConditionExpression=key_cond,
            ScanIndexForward=scan_forward,
            Limit=limit,
        )
        return resp.get("Items", [])

    def query_gsi(
        self,
        index_name: str,
        pk_value: str,
        sk_prefix: str = "",
        scan_forward: bool = True,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        pk_attr = f"{index_name}PK"
        sk_attr = f"{index_name}SK"
        key_cond = self._key_cls(pk_attr).eq(pk_value)
        if sk_prefix:
            key_cond = key_cond & self._key_cls(sk_attr).begins_with(sk_prefix)
        resp = self._table.query(
            IndexName=index_name,
            KeyConditionExpression=key_cond,
            ScanIndexForward=scan_forward,
            Limit=limit,
        )
        return resp.get("Items", [])

    def transact_write(self, operations: list[dict[str, Any]]) -> None:
        from botocore.exceptions import ClientError

        transact_items: list[dict[str, Any]] = []
        for op in operations:
            kind = op["op"]
            if kind == "put":
                entry: dict[str, Any] = {
                    "Put": {
                        "TableName": self._table_name,
                        "Item": self._serialize_item(op["item"]),
                    }
                }
                if op.get("condition") == "attribute_not_exists":
                    entry["Put"]["ConditionExpression"] = "attribute_not_exists(PK)"
                transact_items.append(entry)

            elif kind == "inventory_add":
                update_spec: dict[str, Any] = {
                    "TableName": self._table_name,
                    "Key": {"PK": {"S": op["pk"]}, "SK": {"S": op["sk"]}},
                    "UpdateExpression": (
                        "SET GSI1PK = :g1pk, GSI1SK = :g1sk, entity_type = :et, "
                        "category = :cat, collection_point_id = :cp, collection_point_name = :cpn, "
                        "updated_at = :ts "
                        "ADD total_qty :td, available_qty :ad, reserved_qty :rd, distributed_qty :dd, version :one"
                    ),
                    "ExpressionAttributeValues": {
                        ":g1pk": {"S": "ENTITY#INVENTORY"},
                        ":g1sk": {"S": f"{op['category']}#{op['collection_point_id']}"},
                        ":et": {"S": "INVENTORY"},
                        ":cat": {"S": op["category"]},
                        ":cp": {"S": op["collection_point_id"]},
                        ":cpn": {"S": op["collection_point_name"]},
                        ":ts": {"S": op["updated_at"]},
                        ":td": self._serialize_value(int(op["total_delta"])),
                        ":ad": self._serialize_value(int(op["available_delta"])),
                        ":rd": self._serialize_value(int(op["reserved_delta"])),
                        ":dd": self._serialize_value(int(op["distributed_delta"])),
                        ":one": {"N": "1"},
                    },
                }
                min_avail = int(op.get("min_available_check", 0))
                if min_avail > 0:
                    update_spec["ConditionExpression"] = "available_qty >= :min_avail"
                    update_spec["ExpressionAttributeValues"][":min_avail"] = self._serialize_value(min_avail)
                transact_items.append({"Update": update_spec})

            elif kind == "donation_update_versioned":
                transact_items.append(
                    {
                        "Put": {
                            "TableName": self._table_name,
                            "Item": self._serialize_item(op["item"]),
                            "ConditionExpression": "version = :exp_ver",
                            "ExpressionAttributeValues": {
                                ":exp_ver": self._serialize_value(int(op["expected_version"]))
                            },
                        }
                    }
                )

            elif kind in {"stock_reserve", "inventory_reserve"}:
                qty = int(op["qty"])
                transact_items.append(
                    {
                        "Update": {
                            "TableName": self._table_name,
                            "Key": {"PK": {"S": op["pk"]}, "SK": {"S": op["sk"]}},
                            "UpdateExpression": "SET available_qty = available_qty - :q, reserved_qty = reserved_qty + :q, updated_at = :ts ADD version :one",
                            "ConditionExpression": "attribute_exists(PK) AND available_qty >= :q",
                            "ExpressionAttributeValues": {
                                ":q": self._serialize_value(qty),
                                ":ts": {"S": op["updated_at"]},
                                ":one": {"N": "1"},
                            },
                        }
                    }
                )

            elif kind in {"stock_release", "inventory_release"}:
                qty = int(op["qty"])
                transact_items.append(
                    {
                        "Update": {
                            "TableName": self._table_name,
                            "Key": {"PK": {"S": op["pk"]}, "SK": {"S": op["sk"]}},
                            "UpdateExpression": "SET reserved_qty = reserved_qty - :q, available_qty = available_qty + :q, updated_at = :ts ADD version :one",
                            "ConditionExpression": "attribute_exists(PK) AND reserved_qty >= :q",
                            "ExpressionAttributeValues": {
                                ":q": self._serialize_value(qty),
                                ":ts": {"S": op["updated_at"]},
                                ":one": {"N": "1"},
                            },
                        }
                    }
                )

            elif kind in {"stock_distribute", "inventory_distribute"}:
                qty = int(op["qty"])
                transact_items.append(
                    {
                        "Update": {
                            "TableName": self._table_name,
                            "Key": {"PK": {"S": op["pk"]}, "SK": {"S": op["sk"]}},
                            "UpdateExpression": "SET reserved_qty = reserved_qty - :q, distributed_qty = distributed_qty + :q, updated_at = :ts ADD version :one",
                            "ConditionExpression": "attribute_exists(PK) AND reserved_qty >= :q",
                            "ExpressionAttributeValues": {
                                ":q": self._serialize_value(qty),
                                ":ts": {"S": op["updated_at"]},
                                ":one": {"N": "1"},
                            },
                        }
                    }
                )

            elif kind == "request_allocate":
                qty = int(op["qty"])
                existing = self.get_item(op["pk"], op["sk"])
                if not existing:
                    raise NotFoundError("Shelter request not found")
                new_alloc = int(existing.get("allocated_qty", 0)) + qty
                fulfilled = int(existing.get("fulfilled_qty", 0))
                required = int(existing["required_qty"])
                if new_alloc + fulfilled > required:
                    raise ConflictError("Allocation exceeds remaining shelter request need")
                new_status = _compute_request_status(required, new_alloc, fulfilled)
                transact_items.append(
                    {
                        "Update": {
                            "TableName": self._table_name,
                            "Key": {"PK": {"S": op["pk"]}, "SK": {"S": op["sk"]}},
                            "UpdateExpression": "SET allocated_qty = :na, #st = :st, GSI1SK = :g1sk, updated_at = :ts",
                            "ConditionExpression": "allocated_qty = :old_alloc",
                            "ExpressionAttributeNames": {"#st": "status"},
                            "ExpressionAttributeValues": {
                                ":na": self._serialize_value(new_alloc),
                                ":old_alloc": self._serialize_value(int(existing.get("allocated_qty", 0))),
                                ":st": {"S": new_status},
                                ":g1sk": {"S": f"{new_status}#{existing['urgency']}#{existing['request_id']}"},
                                ":ts": {"S": op["updated_at"]},
                            },
                        }
                    }
                )

            elif kind == "request_release":
                qty = int(op["qty"])
                existing = self.get_item(op["pk"], op["sk"])
                if not existing:
                    raise NotFoundError("Shelter request not found")
                new_alloc = max(0, int(existing.get("allocated_qty", 0)) - qty)
                new_status = _compute_request_status(int(existing["required_qty"]), new_alloc, int(existing.get("fulfilled_qty", 0)))
                transact_items.append(
                    {
                        "Update": {
                            "TableName": self._table_name,
                            "Key": {"PK": {"S": op["pk"]}, "SK": {"S": op["sk"]}},
                            "UpdateExpression": "SET allocated_qty = :na, #st = :st, GSI1SK = :g1sk, updated_at = :ts",
                            "ExpressionAttributeNames": {"#st": "status"},
                            "ExpressionAttributeValues": {
                                ":na": self._serialize_value(new_alloc),
                                ":st": {"S": new_status},
                                ":g1sk": {"S": f"{new_status}#{existing['urgency']}#{existing['request_id']}"},
                                ":ts": {"S": op["updated_at"]},
                            },
                        }
                    }
                )

            elif kind == "request_fulfill":
                qty = int(op["qty"])
                existing = self.get_item(op["pk"], op["sk"])
                if not existing:
                    raise NotFoundError("Shelter request not found")
                new_alloc = max(0, int(existing.get("allocated_qty", 0)) - qty)
                new_fulfilled = int(existing.get("fulfilled_qty", 0)) + qty
                new_status = _compute_request_status(int(existing["required_qty"]), new_alloc, new_fulfilled)
                transact_items.append(
                    {
                        "Update": {
                            "TableName": self._table_name,
                            "Key": {"PK": {"S": op["pk"]}, "SK": {"S": op["sk"]}},
                            "UpdateExpression": "SET allocated_qty = :na, fulfilled_qty = :nf, #st = :st, GSI1SK = :g1sk, updated_at = :ts",
                            "ExpressionAttributeNames": {"#st": "status"},
                            "ExpressionAttributeValues": {
                                ":na": self._serialize_value(new_alloc),
                                ":nf": self._serialize_value(new_fulfilled),
                                ":st": {"S": new_status},
                                ":g1sk": {"S": f"{new_status}#{existing['urgency']}#{existing['request_id']}"},
                                ":ts": {"S": op["updated_at"]},
                            },
                        }
                    }
                )

            elif kind == "allocation_approve":
                transact_items.append(
                    {
                        "Put": {
                            "TableName": self._table_name,
                            "Item": self._serialize_item(op["item"]),
                            "ConditionExpression": "#st = :rec",
                            "ExpressionAttributeNames": {"#st": "status"},
                            "ExpressionAttributeValues": {":rec": {"S": "RECOMMENDED"}},
                        }
                    }
                )

            elif kind == "allocation_set_status":
                transact_items.append(
                    {
                        "Update": {
                            "TableName": self._table_name,
                            "Key": {"PK": {"S": op["pk"]}, "SK": {"S": op["sk"]}},
                            "UpdateExpression": "SET #st = :st, decision_reason = :r, updated_at = :ts",
                            "ConditionExpression": "attribute_exists(PK) AND #st <> :bad",
                            "ExpressionAttributeNames": {"#st": "status"},
                            "ExpressionAttributeValues": {
                                ":st": {"S": op["status"]},
                                ":bad": {"S": op["expected_not_status"]},
                                ":r": {"S": op.get("reason", "")},
                                ":ts": {"S": op["updated_at"]},
                            },
                        }
                    }
                )

            elif kind == "delivery_claim":
                transact_items.append(
                    {
                        "Update": {
                            "TableName": self._table_name,
                            "Key": {"PK": {"S": op["pk"]}, "SK": {"S": op["sk"]}},
                            "UpdateExpression": (
                                "SET volunteer_id = :vid, volunteer_name = :vname, #st = :ready, "
                                "GSI1SK = :g1sk, GSI2PK = :g2pk, GSI2SK = :g2sk, updated_at = :ts"
                            ),
                            "ConditionExpression": "#st = :pending AND attribute_not_exists(volunteer_id)",
                            "ExpressionAttributeNames": {"#st": "status"},
                            "ExpressionAttributeValues": {
                                ":vid": {"S": op["volunteer_id"]},
                                ":vname": {"S": op["volunteer_name"]},
                                ":ready": {"S": "READY_FOR_PICKUP"},
                                ":pending": {"S": "PENDING"},
                                ":g1sk": {"S": f"READY_FOR_PICKUP#{op['updated_at']}#{op['pk'].split('#', 1)[1]}"},
                                ":g2pk": {"S": f"VOLUNTEER#{op['volunteer_id']}"},
                                ":g2sk": {"S": f"DELIVERY#{op['updated_at']}#{op['pk'].split('#', 1)[1]}"},
                                ":ts": {"S": op["updated_at"]},
                            },
                        }
                    }
                )

            elif kind == "delivery_set_status":
                transact_items.append(
                    {
                        "Update": {
                            "TableName": self._table_name,
                            "Key": {"PK": {"S": op["pk"]}, "SK": {"S": op["sk"]}},
                            "UpdateExpression": "SET #st = :st, updated_at = :ts",
                            "ConditionExpression": "#st <> :d1 AND #st <> :d2",
                            "ExpressionAttributeNames": {"#st": "status"},
                            "ExpressionAttributeValues": {
                                ":st": {"S": op["status"]},
                                ":d1": {"S": "DELIVERED"},
                                ":d2": {"S": "CANCELLED"},
                                ":ts": {"S": op["updated_at"]},
                            },
                        }
                    }
                )

            elif kind == "delivery_deliver":
                transact_items.append(
                    {
                        "Update": {
                            "TableName": self._table_name,
                            "Key": {"PK": {"S": op["pk"]}, "SK": {"S": op["sk"]}},
                            "UpdateExpression": "SET #st = :done, delivered_at = :da, verification = :ver, updated_at = :ts",
                            "ConditionExpression": "#st IN (:pu, :it)",
                            "ExpressionAttributeNames": {"#st": "status"},
                            "ExpressionAttributeValues": {
                                ":done": {"S": "DELIVERED"},
                                ":pu": {"S": "PICKED_UP"},
                                ":it": {"S": "IN_TRANSIT"},
                                ":da": {"S": op["delivered_at"]},
                                ":ver": self._serialize_value(op["verification"]),
                                ":ts": {"S": op["updated_at"]},
                            },
                        }
                    }
                )

        try:
            self._client.transact_write_items(TransactItems=transact_items)
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code in {"TransactionCanceledException", "ConditionalCheckFailedException"}:
                raise ConflictError(
                    "StockLock conflict: inventory or record state changed concurrently. Please refresh and retry.",
                    details=exc.response.get("CancellationReasons"),
                ) from exc
            raise


_STORE_SINGLETON: BaseStore | None = None
_STORE_LOCK = threading.Lock()


def get_store() -> BaseStore:
    global _STORE_SINGLETON
    with _STORE_LOCK:
        if _STORE_SINGLETON is None:
            settings = get_settings()
            issues = validate_runtime_config(settings)
            if settings.is_production:
                if issues:
                    raise ConfigurationError(
                        "Invalid production environment configuration; refusing to fall back to local memory store.",
                        details=issues,
                    )
                try:
                    _STORE_SINGLETON = DynamoDBStore(settings.table_name, settings.aws_region)
                except Exception as exc:
                    raise ServiceUnavailableError(
                        "Unable to initialize Amazon DynamoDB client. Check IAM permissions, region, and table configuration."
                    ) from exc
            elif settings.db_backend == "dynamodb":
                try:
                    _STORE_SINGLETON = DynamoDBStore(settings.table_name, settings.aws_region)
                except Exception as exc:
                    raise ServiceUnavailableError(
                        "Unable to initialize Amazon DynamoDB client."
                    ) from exc
            else:
                store = InMemoryStore()
                if settings.is_demo and settings.seed_demo_data:
                    from .seed_data import seed_store

                    seed_store(store)
                _STORE_SINGLETON = store
        return _STORE_SINGLETON


def set_store_for_testing(store: BaseStore | None) -> None:
    """Allow unit tests to swap in a clean isolated store."""
    global _STORE_SINGLETON
    with _STORE_LOCK:
        _STORE_SINGLETON = store
