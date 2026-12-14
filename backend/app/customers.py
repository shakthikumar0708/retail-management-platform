import re
import secrets
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .db import get_db
from .dependencies import get_current_user, get_membership, require_permission
from .models import AuditLog, Customer, CustomerCardAlias, CustomerPointsLedger, User
from .schemas import CustomerCreate

router = APIRouter(prefix="/api/v1/businesses/{business_id}/customers", tags=["customers"])
Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]


def normalize_mobile(value: str) -> str:
    digits = re.sub(r"\D", "", value or "")
    # Treat common Indian local and international formats as the same mobile number.
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits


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

    mobile_normalized = normalize_mobile(payload.mobile)
    if not mobile_normalized:
        raise HTTPException(status_code=422, detail="Enter a valid mobile number.")

    existing = db.scalar(select(Customer).where(
        Customer.business_id == business_id,
        Customer.mobile_normalized == mobile_normalized,
    ))
    if existing is not None:
        raise HTTPException(
            status_code=409,
            detail=f"This mobile number already has a membership card ({existing.card_code}). Search and select the existing customer instead.",
        )

    # The member number is random and contains no name, mobile number or other PII.
    customer = None
    for _ in range(5):
        card_code = "RMC-" + secrets.token_hex(6).upper()
        customer = Customer(
            business_id=business_id,
            card_code=card_code,
            full_name=payload.full_name.strip(),
            mobile=payload.mobile.strip(),
            mobile_normalized=mobile_normalized,
            points_balance=0,
            status="active",
        )
        db.add(customer)
        try:
            db.flush()
            break
        except IntegrityError:
            db.rollback()
            existing = db.scalar(select(Customer).where(
                Customer.business_id == business_id,
                Customer.mobile_normalized == mobile_normalized,
            ))
            if existing is not None:
                raise HTTPException(
                    status_code=409,
                    detail=f"This mobile number already has a membership card ({existing.card_code}). Search and select the existing customer instead.",
                )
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
        existing = db.scalar(select(Customer).where(
            Customer.business_id == business_id,
            Customer.mobile_normalized == mobile_normalized,
        ))
        if existing is not None:
            raise HTTPException(
                status_code=409,
                detail=f"This mobile number already has a membership card ({existing.card_code}). Search and select the existing customer instead.",
            )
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
        normalized_term = normalize_mobile(search)
        query = query.outerjoin(
            CustomerCardAlias,
            (CustomerCardAlias.business_id == Customer.business_id)
            & (CustomerCardAlias.customer_id == Customer.id),
        )
        filters = [
            Customer.full_name.ilike(term),
            Customer.mobile.ilike(term),
            Customer.card_code.ilike(term),
            CustomerCardAlias.card_code.ilike(term),
        ]
        if normalized_term:
            filters.append(Customer.mobile_normalized.ilike(f"%{normalized_term}%"))
        query = query.where(or_(*filters))
    customers = db.scalars(
        query.distinct().order_by(Customer.full_name).limit(limit).offset(offset)
    ).all()
    items = []
    for customer in customers:
        item = customer_json(customer)
        item["card_aliases"] = db.scalars(select(CustomerCardAlias.card_code).where(
            CustomerCardAlias.business_id == business_id,
            CustomerCardAlias.customer_id == customer.id,
        ).order_by(CustomerCardAlias.card_code)).all()
        items.append(item)
    return {"items": items, "limit": limit, "offset": offset}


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
        alias = db.scalar(select(CustomerCardAlias).where(
            CustomerCardAlias.business_id == business_id,
            CustomerCardAlias.card_code == normalized,
        ))
        if alias is not None:
            customer = db.scalar(select(Customer).where(
                Customer.business_id == business_id,
                Customer.id == alias.customer_id,
                Customer.status == "active",
            ))
    if customer is None:
        raise HTTPException(status_code=404, detail="Membership card was not found in this business.")
    return customer_json(customer)


@router.get("/{customer_id}/points")
def customer_points_history(
    business_id: uuid.UUID,
    customer_id: uuid.UUID,
    db: Db,
    user: CurrentUser,
    limit: int = Query(default=100, ge=1, le=200),
):
    membership = get_membership(db, user, business_id)
    require_permission(membership, "sales:read")
    customer = db.scalar(select(Customer).where(
        Customer.business_id == business_id,
        Customer.id == customer_id,
    ))
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found.")
    ledger = db.scalars(select(CustomerPointsLedger).where(
        CustomerPointsLedger.business_id == business_id,
        CustomerPointsLedger.customer_id == customer_id,
    ).order_by(CustomerPointsLedger.created_at.desc()).limit(limit)).all()
    return {
        "customer": customer_json(customer),
        "items": [{
            "id": str(entry.id),
            "entry_type": entry.entry_type,
            "points_delta": entry.points_delta,
            "description": entry.description,
            "created_at": entry.created_at.isoformat() if entry.created_at else None,
        } for entry in ledger],
    }
