import io
import pytest
from decimal import Decimal
from fastapi.testclient import TestClient
from PIL import Image

from tests.conftest import photo_bytes

from backend.main import app
from backend.database.session import SessionLocal, Base, engine
from backend.models.entities import Order, OrderEvidence, Restaurant, MenuItem
from backend.models.enums import OrderStatus, EvidenceType

client = TestClient(app)

def create_test_image_bytes(color=(255, 0, 0)) -> bytes:
    """A photograph the quality gate will accept.

    It used to be a flat colour, which has no edge variance at all and is now
    correctly refused as blur before any model runs. Evidence photographs have
    to look like photographs.
    """
    return photo_bytes(seed=1)

def test_auth_login_and_role_redirects():
    # 1. Customer login
    res = client.post("/api/auth/login", json={"email": "customer1@foodguard.local", "password": "CustomerOnePass!2026"})
    assert res.status_code == 200
    data = res.json()
    assert data["role"] == "CUSTOMER"
    assert data["redirect_url"] == "/customer"
    assert "access_token" in data

    # 2. Restaurant login
    res = client.post("/api/auth/login", json={"email": "olive@foodguard.local", "password": "OliveKitchenPass!2026"})
    assert res.status_code == 200
    data = res.json()
    assert data["role"] == "RESTAURANT"
    assert data["redirect_url"] == "/restaurant"

    # 3. Delivery partner login
    res = client.post("/api/auth/login", json={"email": "delivery1@foodguard.local", "password": "DeliveryPass!2026_1111"})
    assert res.status_code == 200
    data = res.json()
    assert data["role"] == "DELIVERY_PARTNER"
    assert data["redirect_url"] == "/delivery"

    # 4. Admin login
    res = client.post("/api/auth/login", json={"email": "admin@foodguard.local", "password": "AdminSecurePass!2026"})
    assert res.status_code == 200
    data = res.json()
    assert data["role"] == "ADMIN"
    assert data["redirect_url"] == "/admin"

    # 5. Invalid password
    res = client.post("/api/auth/login", json={"email": "admin@foodguard.local", "password": "WrongPassword!"})
    assert res.status_code == 401


def test_cross_role_access_rejection():
    # Customer token
    res = client.post("/api/auth/login", json={"email": "customer1@foodguard.local", "password": "CustomerOnePass!2026"})
    cust_token = res.json()["access_token"]
    cust_headers = {"Authorization": f"Bearer {cust_token}"}

    # Attempt to access admin metrics -> MUST BE 403
    admin_res = client.get("/api/admin/metrics", headers=cust_headers)
    assert admin_res.status_code == 403

    # Attempt to access restaurant orders -> MUST BE 403
    rest_res = client.get("/api/restaurant/orders", headers=cust_headers)
    assert rest_res.status_code == 403

    # Attempt to access delivery available -> MUST BE 403
    deliv_res = client.get("/api/delivery/available", headers=cust_headers)
    assert deliv_res.status_code == 403


def test_order_lifecycle_with_mandatory_evidence():
    # 1. Customer places order
    res_c = client.post("/api/auth/login", json={"email": "customer1@foodguard.local", "password": "CustomerOnePass!2026"})
    cust_token = res_c.json()["access_token"]
    cust_headers = {"Authorization": f"Bearer {cust_token}"}

    # Fetch restaurants
    rest_list = client.get("/api/customer/restaurants").json()
    olive_rest = [r for r in rest_list if r["name"] == "Olive Kitchen"][0]
    rest_detail = client.get(f"/api/customer/restaurants/{olive_rest['id']}").json()
    item1 = rest_detail["menu_items"][0]

    # Place order
    order_payload = {
        "restaurant_id": olive_rest["id"],
        "items": [{"menu_item_id": item1["id"], "quantity": 2}],
        "delivery_address": "402 Marine Drive, Mumbai"
    }
    order_res = client.post("/api/customer/orders", json=order_payload, headers=cust_headers)
    assert order_res.status_code == 200
    order_data = order_res.json()
    order_id = order_data["id"]
    assert order_data["status"] == "PLACED"
    expected_subtotal = Decimal(str(item1["price"])) * 2
    assert Decimal(str(order_data["subtotal"])) == expected_subtotal

    # 2. Restaurant logs in
    res_r = client.post("/api/auth/login", json={"email": "olive@foodguard.local", "password": "OliveKitchenPass!2026"})
    rest_token = res_r.json()["access_token"]
    rest_headers = {"Authorization": f"Bearer {rest_token}"}

    # Accept order
    acc_res = client.post(f"/api/restaurant/orders/{order_id}/status", json={"status": "RESTAURANT_ACCEPTED"}, headers=rest_headers)
    assert acc_res.status_code == 200
    assert acc_res.json()["status"] == "RESTAURANT_ACCEPTED"

    # Preparing order
    prep_res = client.post(f"/api/restaurant/orders/{order_id}/status", json={"status": "PREPARING"}, headers=rest_headers)
    assert prep_res.status_code == 200
    assert prep_res.json()["status"] == "PREPARING"

    # 3. Attempt READY_FOR_DISPATCH WITHOUT photo -> MUST BE REJECTED!
    fail_ready = client.post(f"/api/restaurant/orders/{order_id}/status", json={"status": "READY_FOR_DISPATCH"}, headers=rest_headers)
    assert fail_ready.status_code == 400
    assert "Mandatory packed order photograph" in fail_ready.json()["detail"]

    # 4. Upload mandatory dispatch photo
    img_bytes = create_test_image_bytes(color=(0, 255, 0))
    upload_res = client.post(
        f"/api/restaurant/orders/{order_id}/dispatch-evidence",
        files={"photo": ("dispatch.jpg", img_bytes, "image/jpeg")},
        headers=rest_headers
    )
    assert upload_res.status_code == 200
    assert "Dispatch photograph stored successfully" in upload_res.json()["message"]

    # 5. Now READY_FOR_DISPATCH must succeed!
    ready_res = client.post(f"/api/restaurant/orders/{order_id}/status", json={"status": "READY_FOR_DISPATCH"}, headers=rest_headers)
    assert ready_res.status_code == 200
    assert ready_res.json()["status"] == "READY_FOR_DISPATCH"

    # 6. Delivery Partner logs in
    res_d = client.post("/api/auth/login", json={"email": "delivery1@foodguard.local", "password": "DeliveryPass!2026_1111"})
    deliv_token = res_d.json()["access_token"]
    deliv_headers = {"Authorization": f"Bearer {deliv_token}"}

    # Courier sees available orders
    avail_orders = client.get("/api/delivery/available", headers=deliv_headers).json()
    assert any(o["id"] == order_id for o in avail_orders)

    # Courier accepts order
    accept_res = client.post(f"/api/delivery/orders/{order_id}/accept", headers=deliv_headers)
    assert accept_res.status_code == 200
    assert accept_res.json()["status"] == "ASSIGNED"

    # 7. Another delivery partner attempts to accept same order -> MUST BE 409 CONFLICT!
    res_d2 = client.post("/api/auth/login", json={"email": "delivery2@foodguard.local", "password": "DeliveryPass!2026_2222"})
    deliv2_token = res_d2.json()["access_token"]
    deliv2_headers = {"Authorization": f"Bearer {deliv2_token}"}
    conflict_res = client.post(f"/api/delivery/orders/{order_id}/accept", headers=deliv2_headers)
    assert conflict_res.status_code in [400, 409]

    # 8. Courier transitions to PICKED_UP and OUT_FOR_DELIVERY
    pick_res = client.post(f"/api/delivery/orders/{order_id}/status", json={"status": "PICKED_UP"}, headers=deliv_headers)
    assert pick_res.status_code == 200
    out_res = client.post(f"/api/delivery/orders/{order_id}/status", json={"status": "OUT_FOR_DELIVERY"}, headers=deliv_headers)
    assert out_res.status_code == 200

    # 9. Attempt DELIVERED WITHOUT delivery photo -> MUST BE REJECTED!
    fail_deliv = client.post(f"/api/delivery/orders/{order_id}/status", json={"status": "DELIVERED"}, headers=deliv_headers)
    assert fail_deliv.status_code == 400
    assert "Mandatory delivery photograph" in fail_deliv.json()["detail"]

    # 10. Upload delivery completion photo
    deliv_img_bytes = create_test_image_bytes(color=(0, 0, 255))
    up_deliv_res = client.post(
        f"/api/delivery/orders/{order_id}/delivery-evidence",
        files={"photo": ("delivered.jpg", deliv_img_bytes, "image/jpeg")},
        headers=deliv_headers
    )
    assert up_deliv_res.status_code == 200

    # 11. Now DELIVERED must succeed!
    complete_res = client.post(f"/api/delivery/orders/{order_id}/status", json={"status": "DELIVERED"}, headers=deliv_headers)
    assert complete_res.status_code == 200
    assert complete_res.json()["status"] == "DELIVERED"
