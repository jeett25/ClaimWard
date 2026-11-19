import io
import pytest
from pathlib import Path
from decimal import Decimal
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.orm import joinedload

from backend.main import app
from backend.models.entities import Order, OrderItem, OrderEvidence, CustomerProfile, User
from backend.models.enums import OrderStatus, EvidenceType
from backend.database.session import SessionLocal

client = TestClient(app)
ROOT_DIR = Path(__file__).resolve().parents[1]

def create_color_image(color=(200, 100, 50)) -> bytes:
    img = Image.new("RGB", (300, 300), color=color)
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()

def get_delivered_order_info(customer_email: str = "customer1@foodguard.local"):
    db = SessionLocal()
    user = db.query(User).filter(User.email == customer_email).first()
    cust_prof = db.query(CustomerProfile).filter(CustomerProfile.user_id == user.id).first()
    order = db.query(Order).options(joinedload(Order.items)).filter(
        Order.customer_id == cust_prof.id,
        Order.status == "DELIVERED"
    ).order_by(Order.created_at.desc()).first()

    if not order:
        db.close()
        return None, None
    order_id = order.id
    first_item_id = order.items[0].id if order.items else None
    db.close()
    return order_id, first_item_id

def test_ai_smoke_and_complaint_pipeline():
    # 1. Login customer
    res = client.post("/api/auth/login", json={"email": "customer1@foodguard.local", "password": "CustomerOnePass!2026"})
    token = res.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Fetch delivered order
    order_id, order_item_id = get_delivered_order_info("customer1@foodguard.local")
    assert order_id is not None

    # Test image from mega-project-display-data
    test_food_img_path = ROOT_DIR / "data" / "mega-project-display-data" / "paneer_tikka3.jpg"
    assert test_food_img_path.exists()
    food_bytes = test_food_img_path.read_bytes()

    # 2. Test Foreign Object / Insect Complaint
    foreign_img_dir = ROOT_DIR / "data" / "foreign_object_prepared" / "test" / "images"
    sample_files = list(foreign_img_dir.glob("*.jpg"))
    sample_img_bytes = sample_files[0].read_bytes() if sample_files else food_bytes

    cmp_foreign_res = client.post(
        "/api/customer/complaints",
        data={
            "order_id": order_id,
            "category": "FOREIGN_OBJECT",
            "description": "Found a suspicious object in food"
        },
        files={"photo": ("insect_evidence.jpg", sample_img_bytes, "image/jpeg")},
        headers=headers
    )
    assert cmp_foreign_res.status_code == 200
    cmp_data = cmp_foreign_res.json()
    assert cmp_data["category"] == "FOREIGN_OBJECT"
    assert cmp_data["status"] in ["APPROVED", "REJECTED", "ESCALATED", "MANUAL_REVIEW", "RESOLVED"]
    assert len(cmp_data["inference_results"]) > 0
    assert cmp_data["inference_results"][0]["model_name"] == "foreign_object_detect"

    # 3. Test Missing Food Item / Ingredients Complaint
    cmp_miss_res = client.post(
        "/api/customer/complaints",
        data={
            "order_id": order_id,
            "category": "MISSING_FOOD_ITEM",
            "affected_order_item_id": order_item_id,
            "description": "Missing Paneer Tikka in order delivery"
        },
        files={"photo": ("plate.jpg", food_bytes, "image/jpeg")},
        headers=headers
    )
    assert cmp_miss_res.status_code == 200
    miss_data = cmp_miss_res.json()
    assert miss_data["category"] == "MISSING_FOOD_ITEM"
    assert len(miss_data["inference_results"]) > 0
    assert miss_data["inference_results"][0]["model_name"] == "ingredients_detect"

    # 4. Test Spillage Complaint
    spill_bytes = create_color_image((120, 50, 20))
    cmp_spill_res = client.post(
        "/api/customer/complaints",
        data={
            "order_id": order_id,
            "category": "FOOD_SPILLAGE",
            "description": "Curry spilled all over the container bag"
        },
        files={"photo": ("spill.jpg", spill_bytes, "image/jpeg")},
        headers=headers
    )
    assert cmp_spill_res.status_code == 200
    spill_data = cmp_spill_res.json()
    assert spill_data["category"] == "FOOD_SPILLAGE"
    assert len(spill_data["inference_results"]) > 0
    assert spill_data["inference_results"][0]["model_name"] == "spillage_detect"

    # 5. Test Packaging Damage Complaint
    pkg_bytes = create_color_image((210, 180, 140))
    cmp_pkg_res = client.post(
        "/api/customer/complaints",
        data={
            "order_id": order_id,
            "category": "DAMAGED_PACKAGING",
            "description": "Packaging box arrived crushed and torn"
        },
        files={"photo": ("package_damaged.jpg", pkg_bytes, "image/jpeg")},
        headers=headers
    )
    assert cmp_pkg_res.status_code == 200
    pkg_data = cmp_pkg_res.json()
    assert pkg_data["category"] == "DAMAGED_PACKAGING"
    assert len(pkg_data["inference_results"]) > 0
    assert pkg_data["inference_results"][0]["model_name"] == "siamese_dinov2"
