import secrets
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .db import get_db
from .dependencies import get_current_user, get_membership, require_permission
from .models import AuditLog, Customer, User
from .schemas import CustomerCreate

router = APIRouter(prefix="/api/v1/businesses/{business_id}/customers", tags=["customers"])
Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]


def customer_json(customer: Customer) -> dict:
    return {
        "id": str(customer.id),
        "card_code": customer.card_code,
        "full_name": customer.full_name,
        "mobile": customer.mobile,
        "points_balance": customer.points_balance,
        "status": customer.status,
        "created_at": customer.created_at.isoformat() if customer.created_at else None,
    }


@router.post("", status_code=201)
def create_customer(business_id: uuid.UUID, payload: CustomerCreate, db: Db, user: CurrentUser):
    membership = get_membership(db, user, business_id)
    require_permission(membership, "sales:write")

    # The member number is random and contains no name, mobile number or other PII.
    customer = None
    for _ in range(5):
        card_code = "RMC-" + secrets.token_hex(6).upper()
        customer = Customer(
            business_id=business_id,
            card_code=card_code,
            full_name=payload.full_name,
            mobile=payload.mobile,
            points_balance=0,
            status="active",
        )
        db.add(customer)
        try:
            db.flush()
            break
        except IntegrityError:
            db.rollback()
            customer = None
    if customer is None:
        raise HTTPException(status_code=503, detail="Could not issue a membership card. Please try again.")

    db.add(AuditLog(
        business_id=business_id,
        actor_user_id=user.id,
        action="customer.membership_created",
        entity_type="customer",
        entity_id=customer.id,
        metadata_json={"card_code": customer.card_code},
    ))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Customer record conflicts with existing data.")
    db.refresh(customer)
    return customer_json(customer)


@router.get("")
def list_customers(
    business_id: uuid.UUID,
    db: Db,
    user: CurrentUser,
    search: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=100000),
):
    membership = get_membership(db, user, business_id)
    require_permission(membership, "sales:read")
    query = select(Customer).where(Customer.business_id == business_id)
    if search:
        term = f"%{search.strip()}%"
        query = query.where(or_(
            Customer.full_name.ilike(term),
            Customer.mobile.ilike(term),
            Customer.card_code.ilike(term),
        ))
    customers = db.scalars(query.order_by(Customer.full_name).limit(limit).offset(offset)).all()
    return {"items": [customer_json(customer) for customer in customers], "limit": limit, "offset": offset}


@router.get("/card/{card_code}")
def lookup_membership_card(business_id: uuid.UUID, card_code: str, db: Db, user: CurrentUser):
    membership = get_membership(db, user, business_id)
    require_permission(membership, "sales:read")
    normalized = card_code.strip().upper()
    customer = db.scalar(select(Customer).where(
        Customer.business_id == business_id,
        Customer.card_code == normalized,
        Customer.status == "active",
    ))
    if customer is None:
        raise HTTPException(status_code=404, detail="Membership card was not found in this business.")
    return customer_json(customer)
