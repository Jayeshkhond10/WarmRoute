"""Clearly labeled demonstration seed dataset for local hackathon walkthroughs."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .config import DEFAULT_NEED_FRESH_HOURS, DEFAULT_SCORING_WEIGHTS, DEFAULT_WEATHER_MAX_AGE_HOURS
from .db import BaseStore


def _iso_hours_ago(hours: float) -> str:
    dt = datetime.now(timezone.utc) - timedelta(hours=hours)
    return dt.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def seed_store(store: BaseStore) -> None:
    """Populate realistic winter relief demo data (clearly marked as DEMO)."""
    collection_points = [
        {
            "cp_id": "CP-001",
            "name": "Connaught Place Relief Hub",
            "address": "Block B, Inner Circle, New Delhi",
            "area": "Central Delhi",
            "contact_person": "Vikram Rao",
            "contact_phone": "+91-98100-11220",
            "operating_hours": "08:00 – 20:00",
            "capacity": 1200,
            "lat": 28.6315,
            "lon": 77.2167,
            "status": "ACTIVE",
        },
        {
            "cp_id": "CP-002",
            "name": "Rohini Community Center",
            "address": "Sector 7, Rohini, New Delhi",
            "area": "North West Delhi",
            "contact_person": "Anita Desai",
            "contact_phone": "+91-98100-22334",
            "operating_hours": "09:00 – 19:00",
            "capacity": 800,
            "lat": 28.7041,
            "lon": 77.1025,
            "status": "ACTIVE",
        },
        {
            "cp_id": "CP-003",
            "name": "Noida Sector 18 Depot",
            "address": "Community Hall, Sector 18, Noida",
            "area": "East NCR",
            "contact_person": "Suresh Menon",
            "contact_phone": "+91-98100-33445",
            "operating_hours": "08:30 – 19:30",
            "capacity": 650,
            "lat": 28.5708,
            "lon": 77.3261,
            "status": "ACTIVE",
        },
    ]
    for cp in collection_points:
        store.put_item(
            {
                "PK": f"CP#{cp['cp_id']}",
                "SK": "META",
                "GSI1PK": "ENTITY#COLLECTION_POINT",
                "GSI1SK": cp["cp_id"],
                "entity_type": "COLLECTION_POINT",
                **cp,
                "is_demo_data": True,
                "created_at": _iso_hours_ago(160),
            }
        )

    shelters = [
        {
            "shelter_id": "SHL-001",
            "name": "Ashray Night Shelter",
            "address": "Yamuna Pushta Road, Kashmere Gate",
            "area": "North Delhi",
            "contact_name": "Meera Sharma",
            "contact_phone": "+91-98111-40001",
            "people_needing_support": 185,
            "capacity": 200,
            "current_supplies": {"Blankets": 32, "Jackets": 18, "Sweaters": 24, "Thermal Wear": 15},
            "verification_status": "VERIFIED",
            "lat": 28.6675,
            "lon": 77.2282,
        },
        {
            "shelter_id": "SHL-002",
            "name": "Seva Sadan Winter Home",
            "address": "Near Old Railway Station, Anand Vihar",
            "area": "East Delhi",
            "contact_name": "Farhan Khan",
            "contact_phone": "+91-98111-40002",
            "people_needing_support": 130,
            "capacity": 150,
            "current_supplies": {"Blankets": 45, "Jackets": 22, "Sweaters": 30, "Gloves & Caps": 20},
            "verification_status": "VERIFIED",
            "lat": 28.6469,
            "lon": 77.3160,
        },
        {
            "shelter_id": "SHL-003",
            "name": "Prerna Family Shelter",
            "address": "Sector 24, Rohini",
            "area": "North West Delhi",
            "contact_name": "Kavita Joshi",
            "contact_phone": "+91-98111-40003",
            "people_needing_support": 96,
            "capacity": 120,
            "current_supplies": {"Blankets": 28, "Jackets": 14, "Sleeping Bags": 10},
            "verification_status": "VERIFIED",
            "lat": 28.7290,
            "lon": 77.0885,
        },
        {
            "shelter_id": "SHL-004",
            "name": "Kiran Transit Shelter",
            "address": "Lajpat Nagar Phase 2",
            "area": "South Delhi",
            "contact_name": "Deepak Iyer",
            "contact_phone": "+91-98111-40004",
            "people_needing_support": 64,
            "capacity": 85,
            "current_supplies": {"Blankets": 38, "Sweaters": 25},
            "verification_status": "PENDING_REVIEW",
            "lat": 28.5677,
            "lon": 77.2433,
        },
        {
            "shelter_id": "SHL-005",
            "name": "Noida Workers Night Refuge",
            "address": "Sector 15A, Noida",
            "area": "East NCR",
            "contact_name": "Rajesh Tiwari",
            "contact_phone": "+91-98111-40005",
            "people_needing_support": 110,
            "capacity": 125,
            "current_supplies": {"Blankets": 18, "Jackets": 12, "Thermal Wear": 8},
            "verification_status": "VERIFIED",
            "lat": 28.5844,
            "lon": 77.3112,
        },
    ]
    for s in shelters:
        store.put_item(
            {
                "PK": f"SHELTER#{s['shelter_id']}",
                "SK": "PROFILE",
                "GSI1PK": "ENTITY#SHELTER",
                "GSI1SK": f"{s['area']}#{s['shelter_id']}",
                "entity_type": "SHELTER",
                **s,
                "is_demo_data": True,
                "created_at": _iso_hours_ago(240),
                "updated_at": _iso_hours_ago(6),
            }
        )

    # Seed Donations (creating atomic inventory buckets alongside)
    donations = [
        {
            "donation_id": "DON-1001",
            "category": "Blankets",
            "item_name": "Heavy Double-Layer Wool Blankets",
            "quantity": 180,
            "available_qty": 140,
            "reserved_qty": 25,
            "distributed_qty": 15,
            "donor_name": "Northside Apparel Drive",
            "donor_id": "USR-DONOR-001",
            "collection_point_id": "CP-001",
            "collection_point_name": "Connaught Place Relief Hub",
            "donation_date": _iso_hours_ago(48)[:10],
            "status": "PARTIALLY_ALLOCATED",
            "notes": "Cleaned and packed in bundles of 10.",
        },
        {
            "donation_id": "DON-1002",
            "category": "Jackets",
            "item_name": "Insulated Winter Parka Jackets (Adult)",
            "quantity": 95,
            "available_qty": 75,
            "reserved_qty": 20,
            "distributed_qty": 0,
            "donor_name": "Horizon Corporate CSR",
            "donor_id": "USR-DONOR-002",
            "collection_point_id": "CP-001",
            "collection_point_name": "Connaught Place Relief Hub",
            "donation_date": _iso_hours_ago(36)[:10],
            "status": "PARTIALLY_ALLOCATED",
            "notes": "Assorted M/L/XL sizes.",
        },
        {
            "donation_id": "DON-1003",
            "category": "Blankets",
            "item_name": "Fleece Thermal Blankets",
            "quantity": 110,
            "available_qty": 110,
            "reserved_qty": 0,
            "distributed_qty": 0,
            "donor_name": "Rohini Residents Welfare Assoc.",
            "donor_id": "USR-DONOR-003",
            "collection_point_id": "CP-002",
            "collection_point_name": "Rohini Community Center",
            "donation_date": _iso_hours_ago(24)[:10],
            "status": "AVAILABLE",
            "notes": "Brand new sealed packs.",
        },
        {
            "donation_id": "DON-1004",
            "category": "Sweaters",
            "item_name": "Knitted Wool Pullovers",
            "quantity": 80,
            "available_qty": 55,
            "reserved_qty": 0,
            "distributed_qty": 25,
            "donor_name": "Arjun Mehta (Donor)",
            "donor_id": "USR-DONOR-001",
            "collection_point_id": "CP-002",
            "collection_point_name": "Rohini Community Center",
            "donation_date": _iso_hours_ago(72)[:10],
            "status": "PARTIALLY_ALLOCATED",
            "notes": "Mix of adult and youth sizes.",
        },
        {
            "donation_id": "DON-1005",
            "category": "Thermal Wear",
            "item_name": "Full-Sleeve Thermal Inner Sets",
            "quantity": 120,
            "available_qty": 120,
            "reserved_qty": 0,
            "distributed_qty": 0,
            "donor_name": "East NCR Rotary Club",
            "donor_id": "USR-DONOR-004",
            "collection_point_id": "CP-003",
            "collection_point_name": "Noida Sector 18 Depot",
            "donation_date": _iso_hours_ago(16)[:10],
            "status": "AVAILABLE",
            "notes": "Unisex thermal tops and bottoms.",
        },
        {
            "donation_id": "DON-1006",
            "category": "Sleeping Bags",
            "item_name": "Sub-Zero Rated Sleeping Bags",
            "quantity": 40,
            "available_qty": 40,
            "reserved_qty": 0,
            "distributed_qty": 0,
            "donor_name": "TrailBlaze Outdoor Gear",
            "donor_id": "USR-DONOR-005",
            "collection_point_id": "CP-003",
            "collection_point_name": "Noida Sector 18 Depot",
            "donation_date": _iso_hours_ago(10)[:10],
            "status": "AVAILABLE",
            "notes": "Rated down to 0°C.",
        },
        {
            "donation_id": "DON-1007",
            "category": "Gloves & Caps",
            "item_name": "Woollen Beanie & Glove Sets",
            "quantity": 150,
            "available_qty": 150,
            "reserved_qty": 0,
            "distributed_qty": 0,
            "donor_name": "Campus Winter Drive",
            "donor_id": "USR-DONOR-006",
            "collection_point_id": "CP-001",
            "collection_point_name": "Connaught Place Relief Hub",
            "donation_date": _iso_hours_ago(8)[:10],
            "status": "AVAILABLE",
            "notes": "Free size.",
        },
    ]

    inv_buckets: dict[tuple[str, str], dict] = {}
    for d in donations:
        store.put_item(
            {
                "PK": f"DONATION#{d['donation_id']}",
                "SK": "META",
                "GSI1PK": "ENTITY#DONATION",
                "GSI1SK": f"{d['status']}#{d['donation_date']}#{d['donation_id']}",
                "GSI2PK": f"CATEGORY#{d['category']}",
                "GSI2SK": f"CP#{d['collection_point_id']}#DON#{d['donation_id']}",
                "entity_type": "DONATION",
                **d,
                "version": 1,
                "is_demo_data": True,
                "created_at": _iso_hours_ago(30),
                "updated_at": _iso_hours_ago(4),
            }
        )
        key = (d["category"], d["collection_point_id"])
        bucket = inv_buckets.setdefault(
            key,
            {
                "PK": f"INVENTORY#{d['category']}",
                "SK": f"CP#{d['collection_point_id']}",
                "GSI1PK": "ENTITY#INVENTORY",
                "GSI1SK": f"{d['category']}#{d['collection_point_id']}",
                "entity_type": "INVENTORY",
                "category": d["category"],
                "collection_point_id": d["collection_point_id"],
                "collection_point_name": d["collection_point_name"],
                "total_qty": 0,
                "available_qty": 0,
                "reserved_qty": 0,
                "distributed_qty": 0,
                "version": 1,
                "updated_at": _iso_hours_ago(4),
            },
        )
        bucket["total_qty"] += d["quantity"]
        bucket["available_qty"] += d["available_qty"]
        bucket["reserved_qty"] += d["reserved_qty"]
        bucket["distributed_qty"] += d["distributed_qty"]

    for bucket in inv_buckets.values():
        store.put_item(bucket)

    # Seed Shelter Requests (mix of fresh, urgent, partial, and stale for NeedFresh demo)
    requests = [
        {
            "request_id": "REQ-2001",
            "shelter_id": "SHL-001",
            "shelter_name": "Ashray Night Shelter",
            "category": "Blankets",
            "required_qty": 120,
            "current_stock": 32,
            "allocated_qty": 25,
            "fulfilled_qty": 15,
            "people_needing_support": 185,
            "urgency": "CRITICAL",
            "status": "PARTIALLY_ALLOCATED",
            "notes": "Sudden overnight drop in temperature; 40 new arrivals.",
            "created_at": _iso_hours_ago(18),
            "last_confirmed_at": _iso_hours_ago(4),
            "needs_reconfirmation": False,
        },
        {
            "request_id": "REQ-2002",
            "shelter_id": "SHL-005",
            "shelter_name": "Noida Workers Night Refuge",
            "category": "Thermal Wear",
            "required_qty": 90,
            "current_stock": 8,
            "allocated_qty": 0,
            "fulfilled_qty": 0,
            "people_needing_support": 110,
            "urgency": "CRITICAL",
            "status": "OPEN",
            "notes": "Migrant construction workers sleeping in semi-open hall.",
            "created_at": _iso_hours_ago(12),
            "last_confirmed_at": _iso_hours_ago(3),
            "needs_reconfirmation": False,
        },
        {
            "request_id": "REQ-2003",
            "shelter_id": "SHL-002",
            "shelter_name": "Seva Sadan Winter Home",
            "category": "Jackets",
            "required_qty": 75,
            "current_stock": 22,
            "allocated_qty": 20,
            "fulfilled_qty": 0,
            "people_needing_support": 130,
            "urgency": "HIGH",
            "status": "PARTIALLY_ALLOCATED",
            "notes": "Heavy coats needed for elderly residents.",
            "created_at": _iso_hours_ago(20),
            "last_confirmed_at": _iso_hours_ago(8),
            "needs_reconfirmation": False,
        },
        {
            "request_id": "REQ-2004",
            "shelter_id": "SHL-003",
            "shelter_name": "Prerna Family Shelter",
            "category": "Blankets",
            "required_qty": 85,
            "current_stock": 28,
            "allocated_qty": 0,
            "fulfilled_qty": 0,
            "people_needing_support": 96,
            "urgency": "HIGH",
            "status": "OPEN",
            "notes": "Families with young children need extra warm bedding.",
            "created_at": _iso_hours_ago(14),
            "last_confirmed_at": _iso_hours_ago(6),
            "needs_reconfirmation": False,
        },
        {
            "request_id": "REQ-2005",
            "shelter_id": "SHL-003",
            "shelter_name": "Prerna Family Shelter",
            "category": "Sleeping Bags",
            "required_qty": 55,
            "current_stock": 10,
            "allocated_qty": 0,
            "fulfilled_qty": 0,
            "people_needing_support": 96,
            "urgency": "MEDIUM",
            "status": "OPEN",
            "notes": "Overnight expansion area requires floor sleeping bags.",
            "created_at": _iso_hours_ago(30),
            "last_confirmed_at": _iso_hours_ago(20),
            "needs_reconfirmation": False,
        },
        {
            "request_id": "REQ-2006",
            "shelter_id": "SHL-004",
            "shelter_name": "Kiran Transit Shelter",
            "category": "Sweaters",
            "required_qty": 50,
            "current_stock": 25,
            "allocated_qty": 0,
            "fulfilled_qty": 0,
            "people_needing_support": 64,
            "urgency": "HIGH",
            "status": "OPEN",
            "notes": "Submitted 4 days ago — awaiting shelter reconfirmation.",
            "created_at": _iso_hours_ago(96),
            "last_confirmed_at": _iso_hours_ago(82),
            "needs_reconfirmation": True,
        },
    ]
    for r in requests:
        store.put_item(
            {
                "PK": f"REQUEST#{r['request_id']}",
                "SK": "META",
                "GSI1PK": "ENTITY#REQUEST",
                "GSI1SK": f"{r['status']}#{r['urgency']}#{r['request_id']}",
                "GSI2PK": f"SHELTER#{r['shelter_id']}",
                "GSI2SK": f"REQUEST#{r['created_at']}#{r['request_id']}",
                "entity_type": "REQUEST",
                **r,
                "is_demo_data": True,
                "updated_at": r["last_confirmed_at"],
            }
        )

    # Seed Allocations & Deliveries
    alloc1 = {
        "allocation_id": "ALC-3001",
        "request_id": "REQ-2001",
        "shelter_id": "SHL-001",
        "shelter_name": "Ashray Night Shelter",
        "donation_id": "DON-1001",
        "collection_point_id": "CP-001",
        "collection_point_name": "Connaught Place Relief Hub",
        "category": "Blankets",
        "allocated_qty": 25,
        "priority_score": 88.4,
        "status": "APPROVED",
        "explanation": "Urgent CRITICAL request from Ashray Night Shelter (185 residents, 88 remaining deficit, 4.2 km from CP-001).",
        "created_at": _iso_hours_ago(6),
        "updated_at": _iso_hours_ago(5),
        "approved_by": "Priya Nair (NGO Coordinator)",
    }
    alloc2 = {
        "allocation_id": "ALC-3002",
        "request_id": "REQ-2003",
        "shelter_id": "SHL-002",
        "shelter_name": "Seva Sadan Winter Home",
        "donation_id": "DON-1002",
        "collection_point_id": "CP-001",
        "collection_point_name": "Connaught Place Relief Hub",
        "category": "Jackets",
        "allocated_qty": 20,
        "priority_score": 74.1,
        "status": "APPROVED",
        "explanation": "HIGH urgency elderly resident jacket request matched to nearest CP-001 stock.",
        "created_at": _iso_hours_ago(5),
        "updated_at": _iso_hours_ago(4),
        "approved_by": "Priya Nair (NGO Coordinator)",
    }
    for alc in (alloc1, alloc2):
        store.put_item(
            {
                "PK": f"ALLOCATION#{alc['allocation_id']}",
                "SK": "META",
                "GSI1PK": "ENTITY#ALLOCATION",
                "GSI1SK": f"{alc['status']}#{alc['created_at']}#{alc['allocation_id']}",
                "GSI2PK": f"REQUEST#{alc['request_id']}",
                "GSI2SK": f"ALLOC#{alc['created_at']}#{alc['allocation_id']}",
                "entity_type": "ALLOCATION",
                **alc,
                "is_demo_data": True,
            }
        )

    from proof_of_warmth.qr_service import generate_qr_payload

    del1_id = "DEL-4001"
    del2_id = "DEL-4002"
    del3_id = "DEL-4003"
    deliveries = [
        {
            "delivery_id": del1_id,
            "allocation_id": "ALC-3001",
            "donation_id": "DON-1001",
            "request_id": "REQ-2001",
            "shelter_id": "SHL-001",
            "shelter_name": "Ashray Night Shelter",
            "collection_point_id": "CP-001",
            "collection_point_name": "Connaught Place Relief Hub",
            "category": "Blankets",
            "quantity": 25,
            "volunteer_id": "USR-VOL-001",
            "volunteer_name": "Rohan Verma (Volunteer)",
            "status": "IN_TRANSIT",
            "qr_token": generate_qr_payload(del1_id),
            "pickup_at": _iso_hours_ago(1.5),
            "delivered_at": None,
            "created_at": _iso_hours_ago(5),
            "updated_at": _iso_hours_ago(1.0),
            "verification": None,
        },
        {
            "delivery_id": del2_id,
            "allocation_id": "ALC-3002",
            "donation_id": "DON-1002",
            "request_id": "REQ-2003",
            "shelter_id": "SHL-002",
            "shelter_name": "Seva Sadan Winter Home",
            "collection_point_id": "CP-001",
            "collection_point_name": "Connaught Place Relief Hub",
            "category": "Jackets",
            "quantity": 20,
            "volunteer_id": None,
            "volunteer_name": None,
            "status": "PENDING",
            "qr_token": generate_qr_payload(del2_id),
            "pickup_at": None,
            "delivered_at": None,
            "created_at": _iso_hours_ago(4),
            "updated_at": _iso_hours_ago(4),
            "verification": None,
        },
        {
            "delivery_id": del3_id,
            "allocation_id": None,
            "donation_id": "DON-1001",
            "request_id": "REQ-2001",
            "shelter_id": "SHL-001",
            "shelter_name": "Ashray Night Shelter",
            "collection_point_id": "CP-001",
            "collection_point_name": "Connaught Place Relief Hub",
            "category": "Blankets",
            "quantity": 15,
            "volunteer_id": "USR-VOL-001",
            "volunteer_name": "Rohan Verma (Volunteer)",
            "status": "DELIVERED",
            "qr_token": generate_qr_payload(del3_id),
            "pickup_at": _iso_hours_ago(20),
            "delivered_at": _iso_hours_ago(18),
            "created_at": _iso_hours_ago(22),
            "updated_at": _iso_hours_ago(18),
            "verification": {
                "method": "QR_TOKEN",
                "verified_at": _iso_hours_ago(18),
                "verified_by": "Meera Sharma (Shelter Lead)",
                "recipient_role": "shelter",
                "note": "Received 15 blankets in sealed bundles.",
            },
        },
    ]
    for dlv in deliveries:
        item = {
            "PK": f"DELIVERY#{dlv['delivery_id']}",
            "SK": "META",
            "GSI1PK": "ENTITY#DELIVERY",
            "GSI1SK": f"{dlv['status']}#{dlv['updated_at']}#{dlv['delivery_id']}",
            "entity_type": "DELIVERY",
            **dlv,
            "is_demo_data": True,
        }
        if dlv.get("volunteer_id"):
            item["GSI2PK"] = f"VOLUNTEER#{dlv['volunteer_id']}"
            item["GSI2SK"] = f"DELIVERY#{dlv['updated_at']}#{dlv['delivery_id']}"
        store.put_item(item)

    store.add_delivery_audit(del1_id, "CREATED", "Priya Nair (NGO Coordinator)", "admin", "Created from approved allocation ALC-3001")
    store.add_delivery_audit(del1_id, "ASSIGNED", "Rohan Verma (Volunteer)", "volunteer", "Volunteer accepted delivery task")
    store.add_delivery_audit(del1_id, "PICKED_UP", "Rohan Verma (Volunteer)", "volunteer", "Confirmed pickup of 25 Blankets at Connaught Place Relief Hub")
    store.add_delivery_audit(del1_id, "IN_TRANSIT", "Rohan Verma (Volunteer)", "volunteer", "En route to Ashray Night Shelter")

    store.add_delivery_audit(del2_id, "CREATED", "Priya Nair (NGO Coordinator)", "admin", "Awaiting volunteer acceptance")

    store.add_delivery_audit(del3_id, "CREATED", "Priya Nair (NGO Coordinator)", "admin", "Initial blanket dispatch")
    store.add_delivery_audit(del3_id, "DELIVERED", "Meera Sharma (Shelter Lead)", "shelter", "Proof of Warmth QR verified — 15 Blankets received")

    # Seed System Settings
    store.put_item(
        {
            "PK": "CONFIG#SYSTEM",
            "SK": "SETTINGS",
            "entity_type": "SETTINGS",
            "weights": dict(DEFAULT_SCORING_WEIGHTS),
            "need_fresh_hours": DEFAULT_NEED_FRESH_HOURS,
            "weather_max_age_hours": DEFAULT_WEATHER_MAX_AGE_HOURS,
            "weather": {
                "city": "Delhi NCR",
                "temperature_c": 4.2,
                "min_temp_c": 2.5,
                "wind_chill_c": 1.1,
                "condition": "Cold Wave Advisory",
                "source": "Demonstration Meteorological Reading (configure live API in prod)",
                "verified": True,
                "updated_at": _iso_hours_ago(2),
            },
            "updated_at": _iso_hours_ago(2),
        }
    )

    # Seed recent audit activity
    store.write_audit("DONATION_REGISTERED", "USR-DONOR-001", "Arjun Mehta (Donor)", "donor", "DONATION", "DON-1004", "Registered 80 Sweaters at Rohini Community Center")
    store.write_audit("ALLOCATION_APPROVED", "USR-ADMIN-001", "Priya Nair (NGO Coordinator)", "admin", "ALLOCATION", "ALC-3001", "Approved 25 Blankets for Ashray Night Shelter via StockLock")
    store.write_audit("NEEDFRESH_ALERT", "SYSTEM", "NeedFresh Scheduler", "admin", "REQUEST", "REQ-2006", "Flagged request REQ-2006 (Kiran Transit Shelter) as stale (>48h without reconfirmation)")
    store.write_audit("DELIVERY_VERIFIED", "USR-SHELTER-001", "Meera Sharma (Shelter Lead)", "shelter", "DELIVERY", "DEL-4003", "Verified Proof of Warmth QR for 15 Blankets")
