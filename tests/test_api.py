import os
import sys
from pathlib import Path
from itertools import count

# The workflow runs pytest from backend while this test file lives one directory above.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

# Set test-only configuration before importing the application or SQLAlchemy engine.
os.environ["APP_ENV"] = "test"
os.environ["JWT_SECRET_KEY"] = "a" * 64
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["TRUSTED_HOSTS"] = "testserver,localhost"
os.environ["CORS_ORIGINS"] = "http://localhost:8080"

import pytest
from fastapi.testclient import TestClient

from app.db import Base, engine
from app.main import app


TEST_CLIENT_IPS = count(10)


@pytest.fixture()
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    # Keep each test's simulated IP distinct so the production IP throttle
    # remains enabled while tests do not consume one another's registration quota.
    test_ip = f"127.0.0.{next(TEST_CLIENT_IPS)}"
    with TestClient(app, client=(test_ip, 12345)) as test_client:
        yield test_client
    Base.metadata.drop_all(bind=engine)


def create_owner(client: TestClient, email: str = "owner@example.com"):
    response = client.post("/api/v1/auth/register", json={
        "business_name": "Sample Retail",
        "owner_full_name": "Store Owner",
        "email": email,
        "password": "A-Strong-Unique-Password-123",
        "first_branch_name": "Main Store",
    })
    assert response.status_code == 201, response.text
    return response.json()


def auth(token: str):
    return {"Authorization": f"Bearer {token}"}


def test_authentication_and_database_product_crud(client):
    registered = create_owner(client)
    token = registered["access_token"]
    business_id = registered["business"]["id"]

    assert client.get(f"/api/v1/businesses/{business_id}/products").status_code == 401
    me = client.get("/api/v1/auth/me", headers=auth(token))
    assert me.status_code == 200
    assert me.json()["businesses"][0]["role"] == "owner"

    created = client.post(
        f"/api/v1/businesses/{business_id}/products",
        headers=auth(token),
        json={"sku": "SKU-001", "name": "Cotton T-Shirt", "unit_price": "499.00", "tax_rate": "5"},
    )
    assert created.status_code == 201, created.text
    product_id = created.json()["id"]

    listed = client.get(f"/api/v1/businesses/{business_id}/products?search=SKU-001", headers=auth(token))
    assert listed.status_code == 200
    assert len(listed.json()["items"]) == 1
    assert listed.json()["items"][0]["unit_price"] == "499.00"

    updated = client.patch(
        f"/api/v1/businesses/{business_id}/products/{product_id}",
        headers=auth(token),
        json={"unit_price": "525.00"},
    )
    assert updated.status_code == 200
    assert updated.json()["unit_price"] == "525.00"


def test_business_tenant_isolation_and_logout_revocation(client):
    owner_a = create_owner(client, "owner-a@example.com")
    owner_b = create_owner(client, "owner-b@example.com")
    business_a = owner_a["business"]["id"]

    denied = client.get(
        f"/api/v1/businesses/{business_a}/products",
        headers=auth(owner_b["access_token"]),
    )
    assert denied.status_code == 404

    logged_out = client.post("/api/v1/auth/logout", headers=auth(owner_a["access_token"]))
    assert logged_out.status_code == 200
    revoked = client.get("/api/v1/auth/me", headers=auth(owner_a["access_token"]))
    assert revoked.status_code == 401


def test_branch_scoped_manager_invitation_and_inventory_permissions(client):
    owner = create_owner(client, "owner-branch@example.com")
    business_id = owner["business"]["id"]
    first_branch_id = owner["first_branch"]["id"]
    owner_headers = auth(owner["access_token"])

    second = client.post(
        f"/api/v1/businesses/{business_id}/branches",
        headers=owner_headers,
        json={"name": "Anna Nagar", "code": "ANNANAGAR"},
    )
    assert second.status_code == 201, second.text
    second_branch_id = second.json()["id"]
    assert second.json()["operating_mode"] == "multi_branch"

    product = client.post(
        f"/api/v1/businesses/{business_id}/products",
        headers=owner_headers,
        json={"sku": "WATER-001", "name": "Water Bottle", "unit_price": "199.00"},
    )
    assert product.status_code == 201, product.text
    product_id = product.json()["id"]

    invite = client.post(
        f"/api/v1/businesses/{business_id}/members/invitations",
        headers=owner_headers,
        json={"email": "manager@example.com", "role": "manager", "branch_ids": [first_branch_id]},
    )
    assert invite.status_code == 201, invite.text

    accepted = client.post("/api/v1/auth/accept-invitation", json={
        "token": invite.json()["one_time_invitation_token"],
        "full_name": "Branch Manager",
        "password": "Another-Strong-Password-456",
    })
    assert accepted.status_code == 201, accepted.text
    manager_headers = auth(accepted.json()["access_token"])

    branch_list = client.get(f"/api/v1/businesses/{business_id}/branches", headers=manager_headers)
    assert branch_list.status_code == 200
    assert [item["id"] for item in branch_list.json()["items"]] == [first_branch_id]

    forbidden_stock = client.put(
        f"/api/v1/businesses/{business_id}/inventory",
        headers=manager_headers,
        json={"branch_id": second_branch_id, "product_id": product_id, "quantity": "5", "reorder_level": "1"},
    )
    assert forbidden_stock.status_code == 403

    allowed_stock = client.put(
        f"/api/v1/businesses/{business_id}/inventory",
        headers=manager_headers,
        json={"branch_id": first_branch_id, "product_id": product_id, "quantity": "5", "reorder_level": "1"},
    )
    assert allowed_stock.status_code == 200, allowed_stock.text

    forbidden_catalogue_write = client.post(
        f"/api/v1/businesses/{business_id}/products",
        headers=manager_headers,
        json={"sku": "NO-WRITE", "name": "Not allowed", "unit_price": "1.00"},
    )
    assert forbidden_catalogue_write.status_code == 403


def test_password_login_errors_are_generic_and_security_headers_exist(client):
    response = client.post("/api/v1/auth/login", json={"email": "missing@example.com", "password": "wrong-password"})
    assert response.status_code == 401
    assert response.json()["detail"] == "Email or password is incorrect."

    health = client.get("/health")
    assert health.status_code == 200
    assert health.headers["x-content-type-options"] == "nosniff"
    assert health.headers["x-frame-options"] == "DENY"


def test_duplicate_product_sku_returns_safe_conflict(client):
    owner = create_owner(client, "owner-sku@example.com")
    business_id = owner["business"]["id"]
    headers = auth(owner["access_token"])
    body = {"sku": "DUPLICATE", "name": "Item", "unit_price": "10.00"}
    assert client.post(f"/api/v1/businesses/{business_id}/products", headers=headers, json=body).status_code == 201
    duplicate = client.post(f"/api/v1/businesses/{business_id}/products", headers=headers, json=body)
    assert duplicate.status_code == 409
    assert "constraint" not in duplicate.text.lower()
    assert "sql" not in duplicate.text.lower()


def test_existing_account_must_prove_password_to_accept_invitation(client):
    existing = create_owner(client, "existing-user@example.com")
    owner = create_owner(client, "inviting-owner@example.com")
    business_id = owner["business"]["id"]
    invite = client.post(
        f"/api/v1/businesses/{business_id}/members/invitations",
        headers=auth(owner["access_token"]),
        json={
            "email": "existing-user@example.com",
            "role": "cashier",
            "branch_ids": [owner["first_branch"]["id"]],
        },
    )
    assert invite.status_code == 201, invite.text
    invitation_token = invite.json()["one_time_invitation_token"]

    wrong_password = client.post("/api/v1/auth/accept-invitation", json={
        "token": invitation_token,
        "full_name": "Existing User",
        "password": "Wrong-Existing-Password-999",
    })
    assert wrong_password.status_code == 401

    accepted = client.post("/api/v1/auth/accept-invitation", json={
        "token": invitation_token,
        "full_name": "Existing User",
        "password": "A-Strong-Unique-Password-123",
    })
    assert accepted.status_code == 201, accepted.text
    assert accepted.json()["user"]["id"] == existing["user"]["id"]
    assert accepted.json()["role"] == "cashier"

    reused = client.post("/api/v1/auth/accept-invitation", json={
        "token": invitation_token,
        "full_name": "Existing User",
        "password": "A-Strong-Unique-Password-123",
    })
    assert reused.status_code == 400
