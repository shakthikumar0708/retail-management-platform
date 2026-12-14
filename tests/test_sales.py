import os
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
os.environ["APP_ENV"] = "test"
os.environ["JWT_SECRET_KEY"] = "a" * 64
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["TRUSTED_HOSTS"] = "testserver,localhost"
os.environ["CORS_ORIGINS"] = "http://localhost:8080"

from fastapi.testclient import TestClient
import pytest

from app.db import Base, engine, SessionLocal
from app.main import app
from app.models import PlatformAdmin, User
from app.security import hash_password

TEST_CLIENT_NUMBER = 40


@pytest.fixture()
def client():
    global TEST_CLIENT_NUMBER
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
    TEST_CLIENT_NUMBER += 1
    with TestClient(app, client=(f"127.0.0.{TEST_CLIENT_NUMBER}", 12345)) as test_client:
        yield test_client
    Base.metadata.drop_all(bind=engine)


def master_token(client):
    response = client.post("/api/v1/auth/login", json={
        "email": "master@example.com",
        "password": "Master-Admin-Strong-Password-123",
    })
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def register_owner(client, email="pos-owner@example.com"):
    platform_token = master_token(client)
    platform_headers = headers(platform_token)
    created = client.post("/api/v1/master/businesses", headers=platform_headers, json={
        "business_name": "POS Test Store",
        "first_branch_name": "Main Store",
    })
    assert created.status_code == 201, created.text
    business = created.json()
    invite = client.post(f"/api/v1/master/businesses/{business['id']}/invitations",
        headers=platform_headers,
        json={"email": email, "role": "owner", "branch_ids": []})
    assert invite.status_code == 201, invite.text
    accepted = client.post("/api/v1/auth/accept-invitation", json={
        "token": invite.json()["one_time_invitation_token"],
        "full_name": "POS Owner",
        "password": "Secure-Store-Password-123",
    })
    assert accepted.status_code == 201, accepted.text
    return {
        **accepted.json(),
        "business": business,
        "first_branch": business["first_branch"],
        "master_token": platform_token,
    }


def headers(token):
    return {"Authorization": f"Bearer {token}"}


def make_product_and_stock(client, owner, quantity="5"):
    business_id = owner["business"]["id"]
    token_headers = headers(owner["access_token"])
    product = client.post(
        f"/api/v1/businesses/{business_id}/products",
        headers=token_headers,
        json={"sku": "POS-001", "name": "Test Coffee", "unit_price": "100.00", "tax_rate": "5"},
    )
    assert product.status_code == 201, product.text
    product_id = product.json()["id"]
    stock = client.put(
        f"/api/v1/businesses/{business_id}/inventory",
        headers=token_headers,
        json={
            "branch_id": owner["first_branch"]["id"],
            "product_id": product_id,
            "quantity": quantity,
            "reorder_level": "1",
        },
    )
    assert stock.status_code == 200, stock.text
    return product_id


def test_pos_sale_records_invoice_payment_and_reduces_stock_once(client):
    owner = register_owner(client)
    business_id = owner["business"]["id"]
    product_id = make_product_and_stock(client, owner)
    payload = {
        "branch_id": owner["first_branch"]["id"],
        "idempotency_key": str(uuid4()),
        "items": [{"product_id": product_id, "quantity": "2"}],
        "payments": [{"method": "upi", "amount": "210.00", "reference": "UTR-TEST-001"}],
        "customer_name": "Test Customer",
        "customer_mobile": "9876543210",
    }

    created = client.post(
        f"/api/v1/businesses/{business_id}/sales",
        headers=headers(owner["access_token"]),
        json=payload,
    )
    assert created.status_code == 201, created.text
    sale = created.json()
    assert sale["invoice_number"].startswith("INV-")
    assert sale["subtotal"] == "200.00"
    assert sale["tax_total"] == "10.00"
    assert sale["grand_total"] == "210.00"
    assert sale["items"][0]["product_name"] == "Test Coffee"
    assert sale["payments"][0]["method"] == "upi"

    # Replaying the same checkout request returns the original invoice and does not decrement again.
    replay = client.post(
        f"/api/v1/businesses/{business_id}/sales",
        headers=headers(owner["access_token"]),
        json=payload,
    )
    assert replay.status_code == 201
    assert replay.json()["id"] == sale["id"]

    inventory = client.get(
        f"/api/v1/businesses/{business_id}/inventory?branch_id={owner['first_branch']['id']}",
        headers=headers(owner["access_token"]),
    ).json()["items"]
    assert inventory[0]["quantity"] == "3.000"

    history = client.get(
        f"/api/v1/businesses/{business_id}/sales?search={sale['invoice_number']}",
        headers=headers(owner["access_token"]),
    )
    assert history.status_code == 200
    assert len(history.json()["items"]) == 1

    report = client.get(
        f"/api/v1/businesses/{business_id}/reports/sales",
        headers=headers(owner["access_token"]),
    )
    assert report.status_code == 200
    assert report.json()["order_count"] == 1
    assert report.json()["gross_sales"] == "210.00"


def test_pos_rejects_insufficient_stock_and_payment_mismatch_without_writes(client):
    owner = register_owner(client, "pos-stock@example.com")
    business_id = owner["business"]["id"]
    product_id = make_product_and_stock(client, owner, quantity="1")
    url = f"/api/v1/businesses/{business_id}/sales"
    token_headers = headers(owner["access_token"])

    insufficient = client.post(url, headers=token_headers, json={
        "branch_id": owner["first_branch"]["id"],
        "idempotency_key": str(uuid4()),
        "items": [{"product_id": product_id, "quantity": "2"}],
        "payments": [{"method": "cash", "amount": "210.00"}],
    })
    assert insufficient.status_code == 409
    assert "Not enough stock" in insufficient.json()["detail"]

    mismatch = client.post(url, headers=token_headers, json={
        "branch_id": owner["first_branch"]["id"],
        "idempotency_key": str(uuid4()),
        "items": [{"product_id": product_id, "quantity": "1"}],
        "payments": [{"method": "cash", "amount": "50.00"}],
    })
    assert mismatch.status_code == 422
    assert "Balance due: 55.00" in mismatch.json()["detail"]

    inventory = client.get(
        f"/api/v1/businesses/{business_id}/inventory",
        headers=token_headers,
    ).json()["items"]
    assert inventory[0]["quantity"] == "1.000"
    history = client.get(url, headers=token_headers)
    assert history.status_code == 200
    assert history.json()["items"] == []


def test_cashier_can_sell_only_at_an_assigned_branch(client):
    owner = register_owner(client, "pos-owner-scope@example.com")
    business_id = owner["business"]["id"]
    token_headers = headers(owner["access_token"])
    product_id = make_product_and_stock(client, owner, quantity="4")
    second_branch = client.post(
        f"/api/v1/businesses/{business_id}/branches",
        headers=token_headers,
        json={"name": "Second Store", "code": "SECOND"},
    )
    assert second_branch.status_code == 201
    second_branch_id = second_branch.json()["id"]
    invite = client.post(
        f"/api/v1/master/businesses/{business_id}/invitations",
        headers=headers(owner["master_token"]),
        json={"email": "pos-cashier@example.com", "role": "cashier", "branch_ids": [owner["first_branch"]["id"]]},
    )
    assert invite.status_code == 201
    accepted = client.post("/api/v1/auth/accept-invitation", json={
        "token": invite.json()["one_time_invitation_token"],
        "full_name": "POS Cashier",
        "password": "Secure-Cashier-Password-123",
    })
    assert accepted.status_code == 201
    cashier_headers = headers(accepted.json()["access_token"])

    forbidden = client.post(
        f"/api/v1/businesses/{business_id}/sales",
        headers=cashier_headers,
        json={
            "branch_id": second_branch_id,
            "idempotency_key": str(uuid4()),
            "items": [{"product_id": product_id, "quantity": "1"}],
            "payments": [{"method": "cash", "amount": "105.00"}],
        },
    )
    assert forbidden.status_code == 403

    allowed = client.post(
        f"/api/v1/businesses/{business_id}/sales",
        headers=cashier_headers,
        json={
            "branch_id": owner["first_branch"]["id"],
            "idempotency_key": str(uuid4()),
            "items": [{"product_id": product_id, "quantity": "1"}],
            "payments": [{"method": "cash", "amount": "105.00"}],
        },
    )
    assert allowed.status_code == 201, allowed.text


def test_membership_card_points_redemption_and_cash_change(client):
    owner = register_owner(client, "loyalty-owner@example.com")
    business_id = owner["business"]["id"]
    token_headers = headers(owner["access_token"])

    customer_response = client.post(
        f"/api/v1/businesses/{business_id}/customers",
        headers=token_headers,
        json={"full_name": "Loyalty Customer", "mobile": "9876501234"},
    )
    assert customer_response.status_code == 201, customer_response.text
    customer = customer_response.json()
    assert customer["card_code"].startswith("RMC-")
    assert "Loyalty Customer" not in customer["card_code"]
    assert "9876501234" not in customer["card_code"]
    assert customer["points_balance"] == 0

    card_lookup = client.get(
        f"/api/v1/businesses/{business_id}/customers/card/{customer['card_code']}",
        headers=token_headers,
    )
    assert card_lookup.status_code == 200
    assert card_lookup.json()["id"] == customer["id"]

    product_id = make_product_and_stock(client, owner, quantity="200")
    sale_url = f"/api/v1/businesses/{business_id}/sales"

    # Earn 2% of the rounded paid bill: ₹10,500 earns 210 points.
    first_sale = client.post(sale_url, headers=token_headers, json={
        "branch_id": owner["first_branch"]["id"],
        "idempotency_key": str(uuid4()),
        "membership_card_code": customer["card_code"],
        "items": [{"product_id": product_id, "quantity": "100"}],
        "payments": [{"method": "cash", "amount": "10510.00"}],
    })
    assert first_sale.status_code == 201, first_sale.text
    first = first_sale.json()
    assert first["grand_total"] == "10500.00"
    assert first["amount_received"] == "10510.00"
    assert first["change_due"] == "10.00"
    assert first["loyalty_points_earned"] == 210
    assert first["customer_points_balance"] == 210
    assert first["payments"][0]["amount"] == "10500.00"
    assert first["payments"][0]["tendered_amount"] == "10510.00"

    # Redeem 100 points for ₹10 off. Cash received is ₹100; ₹5 is returned.
    second_sale = client.post(sale_url, headers=token_headers, json={
        "branch_id": owner["first_branch"]["id"],
        "idempotency_key": str(uuid4()),
        "membership_card_code": customer["card_code"],
        "redeem_points": 100,
        "items": [{"product_id": product_id, "quantity": "1"}],
        "payments": [{"method": "cash", "amount": "100.00"}],
    })
    assert second_sale.status_code == 201, second_sale.text
    second = second_sale.json()
    assert second["subtotal"] == "100.00"
    assert second["tax_total"] == "5.00"
    assert second["discount_amount"] == "10.00"
    assert second["grand_total"] == "95.00"
    assert second["loyalty_points_redeemed"] == 100
    assert second["loyalty_points_earned"] == 2
    assert second["amount_received"] == "100.00"
    assert second["change_due"] == "5.00"
    assert second["customer_points_balance"] == 112

    refreshed = client.get(
        f"/api/v1/businesses/{business_id}/customers/card/{customer['card_code']}",
        headers=token_headers,
    )
    assert refreshed.status_code == 200
    assert refreshed.json()["points_balance"] == 112


def test_member_card_is_not_visible_across_businesses(client):
    first_owner = register_owner(client, "member-tenant-one@example.com")
    second_owner = register_owner(client, "member-tenant-two@example.com")
    first_business = first_owner["business"]["id"]
    second_business = second_owner["business"]["id"]
    created = client.post(
        f"/api/v1/businesses/{first_business}/customers",
        headers=headers(first_owner["access_token"]),
        json={"full_name": "Tenant One Customer", "mobile": "9876501111"},
    )
    assert created.status_code == 201
    card_code = created.json()["card_code"]

    response = client.get(
        f"/api/v1/businesses/{second_business}/customers/card/{card_code}",
        headers=headers(second_owner["access_token"]),
    )
    assert response.status_code == 404



def test_pos_rejects_fractional_quantities_and_paise_payment_amounts(client):
    owner = register_owner(client, "whole-units-only@example.com")
    business_id = owner["business"]["id"]
    token_headers = headers(owner["access_token"])
    product_id = make_product_and_stock(client, owner, quantity="5")
    sale_url = f"/api/v1/businesses/{business_id}/sales"

    fractional_quantity = client.post(sale_url, headers=token_headers, json={
        "branch_id": owner["first_branch"]["id"],
        "idempotency_key": str(uuid4()),
        "items": [{"product_id": product_id, "quantity": "1.5"}],
        "payments": [{"method": "cash", "amount": "105"}],
    })
    assert fractional_quantity.status_code == 422
    assert "whole number" in str(fractional_quantity.json()).lower()

    fractional_payment = client.post(sale_url, headers=token_headers, json={
        "branch_id": owner["first_branch"]["id"],
        "idempotency_key": str(uuid4()),
        "items": [{"product_id": product_id, "quantity": "1"}],
        "payments": [{"method": "cash", "amount": "105.50"}],
    })
    assert fractional_payment.status_code == 422
    assert "whole rupees" in str(fractional_payment.json()).lower()



def test_sales_report_filters_and_product_category_employee_customer_breakdowns(client):
    owner = register_owner(client, "report-filters@example.com")
    business_id = owner["business"]["id"]
    branch_id = owner["first_branch"]["id"]
    token_headers = headers(owner["access_token"])

    product = client.post(
        f"/api/v1/businesses/{business_id}/products",
        headers=token_headers,
        json={
            "sku": "REPORT-DRINK-01",
            "name": "Filter Test Juice",
            "category": "Beverages",
            "unit_price": "120.00",
            "tax_rate": "0",
        },
    )
    assert product.status_code == 201, product.text
    product_id = product.json()["id"]

    stock = client.put(
        f"/api/v1/businesses/{business_id}/inventory",
        headers=token_headers,
        json={
            "branch_id": branch_id,
            "product_id": product_id,
            "quantity": "10",
            "reorder_level": "1",
        },
    )
    assert stock.status_code == 200, stock.text

    sale = client.post(
        f"/api/v1/businesses/{business_id}/sales",
        headers=token_headers,
        json={
            "branch_id": branch_id,
            "idempotency_key": str(uuid4()),
            "customer_name": "Nila Report Customer",
            "customer_mobile": "9876504321",
            "items": [{"product_id": product_id, "quantity": "2"}],
            "payments": [{"method": "cash", "amount": "240"}],
        },
    )
    assert sale.status_code == 201, sale.text

    current_user = client.get("/api/v1/auth/me", headers=token_headers)
    assert current_user.status_code == 200, current_user.text
    employee_id = current_user.json()["user"]["id"]

    report_url = f"/api/v1/businesses/{business_id}/reports/sales"
    base = client.get(report_url, headers=token_headers)
    assert base.status_code == 200, base.text
    result = base.json()
    assert result["order_count"] == 1
    assert result["gross_sales"] == "240.00"
    assert result["by_product"][0]["product_id"] == product_id
    assert result["by_product"][0]["units_sold"] == "2.000"
    assert result["by_category"][0]["category"] == "Beverages"
    assert result["by_employee"][0]["employee_id"] == employee_id
    assert result["by_customer"][0]["customer_name"] == "Nila Report Customer"
    assert result["comparison"]["order_count"] == 0

    filtered = client.get(
        report_url,
        headers=token_headers,
        params={
            "branch_id": branch_id,
            "product_id": product_id,
            "category": "Beverages",
            "employee_id": employee_id,
            "payment_method": "cash",
            "customer_search": "Nila",
        },
    )
    assert filtered.status_code == 200, filtered.text
    assert filtered.json()["order_count"] == 1
    assert filtered.json()["gross_sales"] == "240.00"

    no_match = client.get(
        report_url,
        headers=token_headers,
        params={"category": "Not a real category"},
    )
    assert no_match.status_code == 200, no_match.text
    assert no_match.json()["order_count"] == 0
