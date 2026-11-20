import pytest
from decimal import Decimal
from fastapi.testclient import TestClient

from backend.main import app

client = TestClient(app)

def test_admin_metrics_and_override(delivered_order, sample_complaint):
    """The admin views, against data this test creates itself.

    It previously asserted that orders and complaints existed without making
    any, which only held because the suite shared a database with earlier runs.
    """
    # 1. Admin login
    res = client.post("/api/auth/login", json={"email": "admin@foodguard.local", "password": "AdminSecurePass!2026"})
    token = res.json()["access_token"]
    admin_headers = {"Authorization": f"Bearer {token}"}

    # 2. Get metrics
    metrics_res = client.get("/api/admin/metrics", headers=admin_headers)
    assert metrics_res.status_code == 200
    metrics = metrics_res.json()
    assert metrics["total_orders"] > 0
    assert metrics["total_complaints"] > 0

    # 3. List complaints
    complaints_res = client.get("/api/admin/complaints", headers=admin_headers)
    assert complaints_res.status_code == 200
    complaints = complaints_res.json()
    assert len(complaints) > 0
    target_complaint = complaints[0]

    # 4. Admin override decision
    # If not fully refunded, grant a small partial refund
    override_payload = {
        "decision": "APPROVED",
        "override_reason": "Customer care courtesy review approved by senior supervisor",
        "refund_amount": "50.00"
    }
    override_res = client.post(
        f"/api/admin/complaints/{target_complaint['id']}/override",
        json=override_payload,
        headers=admin_headers
    )
    # Could be 200 or 400 if order already fully refunded
    if override_res.status_code == 200:
        overridden = override_res.json()
        assert overridden["status"] in ["APPROVED", "RESOLVED"]
    else:
        assert "fully refunded" in override_res.json()["detail"] or "exceeds" in override_res.json()["detail"]

    # 5. Check audit logs
    audit_res = client.get("/api/admin/audit-logs", headers=admin_headers)
    assert audit_res.status_code == 200
    logs = audit_res.json()
    assert isinstance(logs, list)

    # 6. Check refund ledger
    refunds_res = client.get("/api/admin/refunds", headers=admin_headers)
    assert refunds_res.status_code == 200
    refunds = refunds_res.json()
    assert isinstance(refunds, list)
