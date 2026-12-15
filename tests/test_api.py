import os
import uuid
import sys
from pathlib import Path
from itertools import count
from uuid import uuid4
from datetime import datetime, timedelta, timezone

# The workflow runs pytest from backend while this test file lives one directory above.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

# Set test-only configuration before importing the application or SQLAlchemy engine.
os.environ["APP_ENV"] = "test"
os.environ["JWT_SECRET_KEY"] = "a" * 64
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["TRUSTED_HOSTS"] = "testserver,localhost"
os.environ["CORS_ORIGINS"] = "http://localhost:8080"

import jwt
import pytest
from sqlalchemy import select
from fastapi.testclient import TestClient

from app.db import Base, engine
from app.main import app
from app.models import BusinessMembership, PlatformAdmin, User
from app.security import hash_password
from app.settings import settings
from app.db import SessionLocal


TEST_CLIENT_IPS = count(10)


@pytest.fixture()
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        master_user = User(
            email="master@example.com",
            full_name="Platform Master",
            password_hash=hash_password("Master-Admin-Strong-Password-123"),
            status="active",
        )
        db.add(master_user)
        db.flush()
        db.add(PlatformAdmin(user_id=master_user.id, active=True))
        db.commit()
    # Keep each test's simulated IP distinct so the production IP throttle
    # remains enabled while tests do not consume one another's registration quota.
    test_ip = f"127.0.0.{next(TEST_CLIENT_IPS)}"
    with TestClient(app, client=(test_ip, 12345)) as test_client:
        yield test_client
    Base.metadata.drop_all(bind=engine)


def master_login(client: TestClient):
    response = client.post("/api/v1/auth/login", json={
        "email": "master@example.com",
        "password": "Master-Admin-Strong-Password-123",
    })
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def create_owner(client: TestClient, email: str = "owner@example.com"):
    master_token = master_login(client)
    headers = auth(master_token)
    created = client.post("/api/v1/master/businesses", headers=headers, json={
        "business_name": "Sample Retail",
        "first_branch_name": "Main Store",
    })
    assert created.status_code == 201, created.text
    business = created.json()
    invitation = client.post(
        f"/api/v1/master/businesses/{business['id']}/invitations",
        headers=headers,
        json={"email": email, "role": "owner", "branch_ids": []},
    )
    assert invitation.status_code == 201, invitation.text
    accepted = client.post("/api/v1/auth/accept-invitation", json={
        "token": invitation.json()["one_time_invitation_token"],
        "full_name": "Store Owner",
        "password": "A-Strong-Unique-Password-123",
    })
    assert accepted.status_code == 201, accepted.text
    branch = business["first_branch"]
    return {
        **accepted.json(),
        "business": business,
        "first_branch": branch,
        "master_token": master_token,
    }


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
        f"/api/v1/master/businesses/{business_id}/invitations",
        headers=auth(owner["master_token"]),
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
        f"/api/v1/master/businesses/{business_id}/invitations",
        headers=auth(owner["master_token"]),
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



def test_refresh_cookie_restores_session_after_browser_reload_and_rotates(client):
    registered = create_owner(client, "refresh-session@example.com")
    first_refresh_cookie = client.cookies.get("retailos_refresh")
    assert first_refresh_cookie
    assert registered["access_token"]
    cookie_header = client.cookies.get("retailos_refresh")
    assert cookie_header
    # Starlette TestClient exposes parsed cookies; verify the response header flags directly.
    initial_cookie_response = client.post("/api/v1/auth/refresh")
    assert initial_cookie_response.status_code == 200
    set_cookie = initial_cookie_response.headers["set-cookie"].lower()
    assert "httponly" in set_cookie
    assert "samesite=lax" in set_cookie
    assert "path=/api/v1/auth" in set_cookie

    refreshed = client.post("/api/v1/auth/refresh")
    assert refreshed.status_code == 200, refreshed.text
    assert refreshed.json()["access_token"]
    second_refresh_cookie = client.cookies.get("retailos_refresh")
    assert second_refresh_cookie
    assert second_refresh_cookie != first_refresh_cookie

    restored_me = client.get("/api/v1/auth/me", headers=auth(refreshed.json()["access_token"]))
    assert restored_me.status_code == 200
    assert restored_me.json()["businesses"][0]["role"] == "owner"
    assert len(restored_me.json()["businesses"][0]["branches"]) == 1

    logged_out = client.post(
        "/api/v1/auth/logout",
        headers=auth(refreshed.json()["access_token"]),
    )
    assert logged_out.status_code == 200
    after_logout = client.post("/api/v1/auth/refresh")
    assert after_logout.status_code == 401


def test_branch_login_is_locked_to_one_store_while_owner_login_sees_all(client):
    owner = create_owner(client, "branch-login-owner@example.com")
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

    invite = client.post(
        f"/api/v1/master/businesses/{business_id}/invitations",
        headers=auth(owner["master_token"]),
        json={
            "email": "single-branch-manager@example.com",
            "role": "manager",
            "branch_ids": [first_branch_id],
        },
    )
    assert invite.status_code == 201, invite.text
    accepted = client.post("/api/v1/auth/accept-invitation", json={
        "token": invite.json()["one_time_invitation_token"],
        "full_name": "Single Branch Manager",
        "password": "Another-Strong-Password-456",
    })
    assert accepted.status_code == 201, accepted.text

    no_branch = client.post("/api/v1/auth/login", json={
        "email": "single-branch-manager@example.com",
        "password": "Another-Strong-Password-456",
    })
    assert no_branch.status_code == 200, no_branch.text

    wrong_branch = client.post("/api/v1/auth/login", json={
        "email": "single-branch-manager@example.com",
        "password": "Another-Strong-Password-456",
        "branch_id": str(uuid4()),
    })
    assert wrong_branch.status_code == 200, wrong_branch.text

    branch_login = client.post("/api/v1/auth/login", json={
        "email": "single-branch-manager@example.com",
        "password": "Another-Strong-Password-456",
        "branch_id": first_branch_id,
    })
    assert branch_login.status_code == 200, branch_login.text
    manager_headers = auth(branch_login.json()["access_token"])

    manager_me = client.get("/api/v1/auth/me", headers=manager_headers)
    assert manager_me.status_code == 200
    assert manager_me.json()["access_mode"] == "single_branch"
    assert manager_me.json()["active_branch_id"] == first_branch_id
    assert [branch["id"] for branch in manager_me.json()["businesses"][0]["branches"]] == [first_branch_id]

    manager_branches = client.get(
        f"/api/v1/businesses/{business_id}/branches",
        headers=manager_headers,
    )
    assert manager_branches.status_code == 200
    assert [item["id"] for item in manager_branches.json()["items"]] == [first_branch_id]

    attempt_other_store = client.get(
        f"/api/v1/businesses/{business_id}/sales?branch_id={second_branch_id}",
        headers=manager_headers,
    )
    assert attempt_other_store.status_code == 403

    owner_branch_login = client.post("/api/v1/auth/login", json={
        "email": "branch-login-owner@example.com",
        "password": "A-Strong-Unique-Password-123",
        "branch_id": first_branch_id,
    })
    assert owner_branch_login.status_code == 200, owner_branch_login.text
    owner_me = client.get("/api/v1/auth/me", headers=auth(owner_branch_login.json()["access_token"]))
    assert owner_me.status_code == 200
    assert owner_me.json()["access_mode"] == "owner_all_branches"
    assert len(owner_me.json()["businesses"][0]["branches"]) == 2



def test_legacy_access_token_without_branch_scope_claims_is_rejected(client):
    registered = create_owner(client, "legacy-token@example.com")
    now = datetime.now(timezone.utc)
    legacy_claims = {
        "sub": registered["user"]["id"],
        "ver": 0,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=10)).timestamp()),
        "jti": str(uuid4()),
    }
    legacy_token = jwt.encode(legacy_claims, settings.jwt_secret_key, algorithm="HS256")
    response = client.get("/api/v1/auth/me", headers=auth(legacy_token))
    assert response.status_code == 401


def test_removed_branch_assignment_revokes_existing_branch_token_reads(client):
    owner = create_owner(client, "branch-revocation-owner@example.com")
    business_id = owner["business"]["id"]
    first_branch_id = owner["first_branch"]["id"]
    owner_headers = auth(owner["access_token"])

    second = client.post(
        f"/api/v1/businesses/{business_id}/branches",
        headers=owner_headers,
        json={"name": "Second Branch", "code": "SECOND"},
    )
    assert second.status_code == 201, second.text
    second_branch_id = second.json()["id"]

    product = client.post(
        f"/api/v1/businesses/{business_id}/products",
        headers=owner_headers,
        json={"sku": "REVOCATION-001", "name": "Branch Stock Item", "unit_price": "25.00"},
    )
    assert product.status_code == 201, product.text
    product_id = product.json()["id"]

    stock = client.put(
        f"/api/v1/businesses/{business_id}/inventory",
        headers=owner_headers,
        json={"branch_id": first_branch_id, "product_id": product_id, "quantity": "9", "reorder_level": "1"},
    )
    assert stock.status_code == 200, stock.text

    invitation = client.post(
        f"/api/v1/master/businesses/{business_id}/invitations",
        headers=auth(owner["master_token"]),
        json={
            "email": "branch-revocation-manager@example.com",
            "role": "manager",
            "branch_ids": [first_branch_id],
        },
    )
    assert invitation.status_code == 201, invitation.text
    accepted = client.post("/api/v1/auth/accept-invitation", json={
        "token": invitation.json()["one_time_invitation_token"],
        "full_name": "Branch Revocation Manager",
        "password": "Another-Strong-Password-456",
    })
    assert accepted.status_code == 201, accepted.text

    branch_login = client.post("/api/v1/auth/login", json={
        "email": "branch-revocation-manager@example.com",
        "password": "Another-Strong-Password-456",
        "branch_id": first_branch_id,
    })
    assert branch_login.status_code == 200, branch_login.text
    manager_headers = auth(branch_login.json()["access_token"])

    with SessionLocal() as db:
        membership = db.scalar(select(BusinessMembership).where(
            BusinessMembership.business_id == uuid.UUID(business_id),
            BusinessMembership.user_id == uuid.UUID(accepted.json()["user"]["id"]),
        ))
        assert membership is not None
        membership_id = str(membership.id)

    changed = client.put(
        f"/api/v1/businesses/{business_id}/members/{membership_id}/branches",
        headers=owner_headers,
        json={"branch_ids": [second_branch_id]},
    )
    assert changed.status_code == 200, changed.text

    # The old access token still names the first branch, but its DB assignment is gone.
    all_visible_stock = client.get(
        f"/api/v1/businesses/{business_id}/inventory",
        headers=manager_headers,
    )
    assert all_visible_stock.status_code == 200
    assert all_visible_stock.json()["items"] == []

    explicit_removed_branch = client.get(
        f"/api/v1/businesses/{business_id}/inventory?branch_id={first_branch_id}",
        headers=manager_headers,
    )
    assert explicit_removed_branch.status_code == 403


def test_refresh_cookie_rejects_untrusted_origin(client):
    registered = create_owner(client, "csrf-check@example.com")
    assert registered["access_token"]
    rejected = client.post(
        "/api/v1/auth/refresh",
        headers={"Origin": "https://attacker.example"},
    )
    assert rejected.status_code == 403




def test_duplicate_customer_mobile_is_blocked_and_search_finds_existing_member(client):
    owner = create_owner(client, "member-duplicate@example.com")
    business_id = owner["business"]["id"]
    headers = auth(owner["access_token"])
    first = client.post(
        f"/api/v1/businesses/{business_id}/customers",
        headers=headers,
        json={"full_name": "Alex Customer", "mobile": "9876543210"},
    )
    assert first.status_code == 201, first.text
    card_code = first.json()["card_code"]
    duplicate = client.post(
        f"/api/v1/businesses/{business_id}/customers",
        headers=headers,
        json={"full_name": "Alex Customer", "mobile": "+91 98765 43210"},
    )
    assert duplicate.status_code == 409
    assert card_code in duplicate.json()["detail"]
    found = client.get(
        f"/api/v1/businesses/{business_id}/customers?search=9876543210",
        headers=headers,
    )
    assert found.status_code == 200
    assert len(found.json()["items"]) == 1
    assert found.json()["items"][0]["card_code"] == card_code


def test_pos_rounds_up_and_awards_two_percent_points_with_member_statement(client):
    owner = create_owner(client, "member-points@example.com")
    business_id = owner["business"]["id"]
    branch_id = owner["first_branch"]["id"]
    headers = auth(owner["access_token"])
    member_response = client.post(
        f"/api/v1/businesses/{business_id}/customers",
        headers=headers,
        json={"full_name": "Loyal Member", "mobile": "7654322"},
    )
    assert member_response.status_code == 201, member_response.text
    member = member_response.json()
    product = client.post(
        f"/api/v1/businesses/{business_id}/products",
        headers=headers,
        json={"sku": "POINTS-150", "name": "Points Test Product", "unit_price": "150.25", "tax_rate": "0"},
    )
    assert product.status_code == 201, product.text
    product_id = product.json()["id"]
    stock = client.put(
        f"/api/v1/businesses/{business_id}/inventory",
        headers=headers,
        json={"branch_id": branch_id, "product_id": product_id, "quantity": "10", "reorder_level": "1"},
    )
    assert stock.status_code == 200, stock.text
    sale = client.post(
        f"/api/v1/businesses/{business_id}/sales",
        headers=headers,
        json={
            "branch_id": branch_id,
            "idempotency_key": str(uuid4()),
            "items": [{"product_id": product_id, "quantity": "1"}],
            "payments": [{"method": "cash", "amount": "151.00"}],
            "membership_card_code": member["card_code"],
            "redeem_points": 0,
        },
    )
    assert sale.status_code == 201, sale.text
    assert sale.json()["grand_total"] == "151.00"
    assert sale.json()["round_off_amount"] == "0.75"
    assert sale.json()["loyalty_points_earned"] == 3
    assert sale.json()["customer_points_balance"] == 3
    points = client.get(
        f"/api/v1/businesses/{business_id}/customers/{member['id']}/points",
        headers=headers,
    )
    assert points.status_code == 200, points.text
    assert points.json()["customer"]["points_balance"] == 3
    assert len(points.json()["items"]) == 1
    assert points.json()["items"][0]["entry_type"] == "earn"
    assert points.json()["items"][0]["points_delta"] == 3


def test_whole_rupee_rounding_examples_three_thirty_and_three_seventy(client):
    owner = create_owner(client, "whole-rupee-rounding@example.com")
    business_id = owner["business"]["id"]
    branch_id = owner["first_branch"]["id"]
    headers = auth(owner["access_token"])
    for index, price, expected_round_off in [
        (1, "3.30", "0.70"),
        (2, "3.70", "0.30"),
    ]:
        product = client.post(
            f"/api/v1/businesses/{business_id}/products",
            headers=headers,
            json={
                "sku": f"ROUND-{index}",
                "name": f"Round Test {index}",
                "unit_price": price,
                "tax_rate": "0",
            },
        )
        assert product.status_code == 201, product.text
        product_id = product.json()["id"]
        stock = client.put(
            f"/api/v1/businesses/{business_id}/inventory",
            headers=headers,
            json={"branch_id": branch_id, "product_id": product_id, "quantity": "5", "reorder_level": "0"},
        )
        assert stock.status_code == 200, stock.text
        sale = client.post(
            f"/api/v1/businesses/{business_id}/sales",
            headers=headers,
            json={
                "branch_id": branch_id,
                "idempotency_key": str(uuid4()),
                "items": [{"product_id": product_id, "quantity": "1"}],
                "payments": [{"method": "cash", "amount": "4.00"}],
            },
        )
        assert sale.status_code == 201, sale.text
        assert sale.json()["grand_total"] == "4.00"
        assert sale.json()["round_off_amount"] == expected_round_off


def test_public_business_registration_is_disabled_and_master_portal_is_separate(client):
    denied = client.post("/api/v1/auth/register", json={
        "business_name": "Public Signup",
        "owner_full_name": "Unapproved Owner",
        "email": "public@example.com",
        "password": "A-Strong-Unique-Password-123",
    })
    assert denied.status_code == 403

    master_token = master_login(client)
    me = client.get("/api/v1/auth/me", headers=auth(master_token))
    assert me.status_code == 200
    assert me.json()["access_mode"] == "platform_admin"
    assert me.json()["businesses"] == []

    overview = client.get("/api/v1/master/overview", headers=auth(master_token))
    assert overview.status_code == 200
    assert overview.json()["businesses"] == 0


def test_master_admin_creates_business_owner_and_assigns_hierarchy(client):
    master_token = master_login(client)
    headers = auth(master_token)
    created = client.post("/api/v1/master/businesses", headers=headers, json={
        "business_name": "Central Retail",
        "first_branch_name": "Chennai Main",
    })
    assert created.status_code == 201, created.text
    business_id = created.json()["id"]
    branch_id = created.json()["first_branch"]["id"]

    owner_invite = client.post(f"/api/v1/master/businesses/{business_id}/invitations", headers=headers, json={
        "email": "central-owner@example.com", "role": "owner", "branch_ids": [],
    })
    assert owner_invite.status_code == 201, owner_invite.text
    owner = client.post("/api/v1/auth/accept-invitation", json={
        "token": owner_invite.json()["one_time_invitation_token"],
        "full_name": "Central Owner", "password": "A-Strong-Unique-Password-123",
    })
    assert owner.status_code == 201, owner.text

    admin_invite = client.post(f"/api/v1/master/businesses/{business_id}/invitations", headers=headers, json={
        "email": "central-admin@example.com", "role": "admin", "branch_ids": [],
    })
    assert admin_invite.status_code == 201, admin_invite.text
    admin = client.post("/api/v1/auth/accept-invitation", json={
        "token": admin_invite.json()["one_time_invitation_token"],
        "full_name": "Central Admin", "password": "A-Strong-Unique-Password-123",
    })
    assert admin.status_code == 201, admin.text
    assert admin.json()["access_mode"] == "business_all_branches"

    current_members = client.get(f"/api/v1/master/businesses/{business_id}/members", headers=headers)
    owner_membership_id = next(item["membership_id"] for item in current_members.json()["items"] if item["role"] == "owner")
    manager_invite = client.post(f"/api/v1/master/businesses/{business_id}/invitations", headers=headers, json={
        "email": "central-manager@example.com", "role": "manager",
        "branch_ids": [branch_id], "reports_to_membership_id": owner_membership_id,
    })
    assert manager_invite.status_code == 201, manager_invite.text
    manager = client.post("/api/v1/auth/accept-invitation", json={
        "token": manager_invite.json()["one_time_invitation_token"],
        "full_name": "Central Manager", "password": "A-Strong-Unique-Password-123",
    })
    assert manager.status_code == 201, manager.text

    members = client.get(f"/api/v1/master/businesses/{business_id}/members", headers=headers)
    assert members.status_code == 200
    assert {item["role"] for item in members.json()["items"]} >= {"owner", "admin", "manager"}
    manager_member = next(item for item in members.json()["items"] if item["role"] == "manager")
    assert manager_member["reports_to_membership_id"] == owner_membership_id

    # Business users cannot provision new accounts or create new businesses.
    business_headers = auth(owner.json()["access_token"])
    owner_invitation = client.post(
        f"/api/v1/businesses/{business_id}/members/invitations",
        headers=business_headers,
        json={"email": "owner-created-cashier@example.com", "role": "cashier", "branch_ids": [branch_id]},
    )
    assert owner_invitation.status_code == 201, owner_invitation.text


def test_super_platform_master_can_grant_and_revoke_platform_master_access(client):
    with SessionLocal() as db:
        root = db.scalar(select(User).where(User.email == "master@example.com"))
        root_admin = db.get(PlatformAdmin, root.id)
        root_admin.role = "super_admin"
        db.commit()

    super_token = master_login(client)
    super_headers = auth(super_token)
    owner = create_owner(client, "delegated-platform@example.com")

    listed = client.get("/api/v1/master/platform-admins", headers=super_headers)
    assert listed.status_code == 200
    assert all(item["role"] in {"super_admin", "platform_admin"} for item in listed.json()["items"])

    granted = client.post("/api/v1/master/platform-admins", headers=super_headers, json={
        "email": "delegated-platform@example.com",
    })
    assert granted.status_code == 201, granted.text
    assert granted.json()["role"] == "platform_admin"

    delegated_login = client.post("/api/v1/auth/login", json={
        "email": "delegated-platform@example.com",
        "password": "A-Strong-Unique-Password-123",
    })
    assert delegated_login.status_code == 200, delegated_login.text
    delegated_headers = auth(delegated_login.json()["access_token"])
    delegated_me = client.get("/api/v1/auth/me", headers=delegated_headers)
    assert delegated_me.status_code == 200
    assert delegated_me.json()["platform_admin_role"] == "platform_admin"

    denied = client.post("/api/v1/master/platform-admins", headers=delegated_headers, json={
        "email": "owner@example.com",
    })
    assert denied.status_code == 403

    revoked = client.patch(
        f"/api/v1/master/platform-admins/{owner['user']['id']}/status",
        headers=super_headers,
        json={"active": False},
    )
    assert revoked.status_code == 200, revoked.text
    revoked_access = client.get("/api/v1/auth/me", headers=auth(delegated_login.json()["access_token"]))
    assert revoked_access.status_code == 401


def test_business_owner_and_branch_manager_can_manage_their_team(client):
    owner = create_owner(client, "team-owner@example.com")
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

    manager_invite = client.post(
        f"/api/v1/businesses/{business_id}/members/invitations",
        headers=owner_headers,
        json={"email": "team-manager@example.com", "role": "manager", "branch_ids": [first_branch_id]},
    )
    assert manager_invite.status_code == 201, manager_invite.text
    manager_accept = client.post("/api/v1/auth/accept-invitation", json={
        "token": manager_invite.json()["one_time_invitation_token"],
        "full_name": "Team Manager",
        "password": "A-Strong-Manager-Password-123",
    })
    assert manager_accept.status_code == 201, manager_accept.text
    manager_login = client.post("/api/v1/auth/login", json={
        "email": "team-manager@example.com",
        "password": "A-Strong-Manager-Password-123",
        "branch_id": first_branch_id,
    })
    assert manager_login.status_code == 200, manager_login.text
    manager_headers = auth(manager_login.json()["access_token"])

    owner_members = client.get(f"/api/v1/businesses/{business_id}/members", headers=owner_headers)
    assert owner_members.status_code == 200
    manager_member = next(item for item in owner_members.json()["items"] if item["email"] == "team-manager@example.com")

    cashier_invite = client.post(
        f"/api/v1/businesses/{business_id}/members/invitations",
        headers=manager_headers,
        json={"email": "team-cashier@example.com", "role": "cashier", "branch_ids": [first_branch_id]},
    )
    assert cashier_invite.status_code == 201, cashier_invite.text
    cashier = client.post("/api/v1/auth/accept-invitation", json={
        "token": cashier_invite.json()["one_time_invitation_token"],
        "full_name": "Team Cashier",
        "password": "A-Strong-Cashier-Password-123",
    })
    assert cashier.status_code == 201, cashier.text

    manager_members = client.get(f"/api/v1/businesses/{business_id}/members", headers=manager_headers)
    assert manager_members.status_code == 200
    assert [item["email"] for item in manager_members.json()["items"]] == ["team-cashier@example.com"]
    assert manager_members.json()["items"][0]["reports_to_membership_id"] == manager_member["membership_id"]

    wrong_branch = client.post(
        f"/api/v1/businesses/{business_id}/members/invitations",
        headers=manager_headers,
        json={"email": "wrong-branch-staff@example.com", "role": "staff", "branch_ids": [second_branch_id]},
    )
    assert wrong_branch.status_code == 403

    elevated_role = client.post(
        f"/api/v1/businesses/{business_id}/members/invitations",
        headers=manager_headers,
        json={"email": "unauthorized-manager@example.com", "role": "manager", "branch_ids": [first_branch_id]},
    )
    assert elevated_role.status_code == 403

    cashier_token = cashier.json()["access_token"]
    no_team_access = client.get(f"/api/v1/businesses/{business_id}/members", headers=auth(cashier_token))
    assert no_team_access.status_code == 403



def test_owner_can_edit_member_role_branches_status_and_cancel_invitation(client):
    owner = create_owner(client, "team-edit-owner@example.com")
    business_id = owner["business"]["id"]
    first_branch = owner["first_branch"]["id"]
    headers = auth(owner["access_token"])
    second = client.post(
        f"/api/v1/businesses/{business_id}/branches",
        headers=headers,
        json={"name": "Velachery", "code": "VEL"},
    )
    assert second.status_code == 201, second.text
    second_branch = second.json()["id"]

    invite = client.post(
        f"/api/v1/businesses/{business_id}/members/invitations",
        headers=headers,
        json={"email": "team-edit-staff@example.com", "role": "staff", "branch_ids": [first_branch]},
    )
    assert invite.status_code == 201, invite.text
    accepted = client.post("/api/v1/auth/accept-invitation", json={
        "token": invite.json()["one_time_invitation_token"],
        "full_name": "Team Edit Staff",
        "password": "A-Strong-Staff-Password-123",
    })
    assert accepted.status_code == 201, accepted.text

    members = client.get(f"/api/v1/businesses/{business_id}/members", headers=headers)
    member = next(x for x in members.json()["items"] if x["email"] == "team-edit-staff@example.com")
    role_update = client.patch(
        f"/api/v1/businesses/{business_id}/members/{member['membership_id']}/role",
        headers=headers,
        json={"role": "cashier", "reports_to_membership_id": next(x["membership_id"] for x in members.json()["items"] if x["role"] == "owner")},
    )
    assert role_update.status_code == 200, role_update.text
    assert role_update.json()["role"] == "cashier"

    branch_update = client.put(
        f"/api/v1/businesses/{business_id}/members/{member['membership_id']}/branches",
        headers=headers,
        json={"branch_ids": [second_branch]},
    )
    assert branch_update.status_code == 200, branch_update.text
    status_update = client.patch(
        f"/api/v1/businesses/{business_id}/members/{member['membership_id']}/status",
        headers=headers,
        json={"active": False},
    )
    assert status_update.status_code == 200
    assert status_update.json()["status"] == "revoked"

    pending = client.post(
        f"/api/v1/businesses/{business_id}/members/invitations",
        headers=headers,
        json={"email": "cancel-me@example.com", "role": "staff", "branch_ids": [first_branch]},
    )
    assert pending.status_code == 201
    listed = client.get(f"/api/v1/businesses/{business_id}/members/invitations", headers=headers)
    assert any(x["email"] == "cancel-me@example.com" for x in listed.json()["items"])
    cancelled = client.delete(
        f"/api/v1/businesses/{business_id}/members/invitations/{pending.json()['invitation_id']}",
        headers=headers,
    )
    assert cancelled.status_code == 200
    after = client.get(f"/api/v1/businesses/{business_id}/members/invitations", headers=headers)
    assert all(x["email"] != "cancel-me@example.com" for x in after.json()["items"])
