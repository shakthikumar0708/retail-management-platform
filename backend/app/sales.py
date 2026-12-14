import hashlib
import json
import secrets
import uuid
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .db import get_db
from .dependencies import ensure_branch_access, get_current_user, get_membership, require_permission, scoped_branch_ids
from .models import AuditLog, Branch, BranchInventory, Business, Product, Sale, SaleItem, SalePayment, User
from .schemas import SaleCreate

router = APIRouter(prefix="/api/v1/businesses/{business_id}", tags=["sales"])
Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def sale_window(db: Session, business_id: uuid.UUID, from_date: date | None, to_date: date | None):
    business = db.get(Business, business_id)
    if business is None or business.archived_at is not None:
        raise HTTPException(status_code=404, detail="Business not found.")
    try:
        local_zone = ZoneInfo(business.timezone)
    except ZoneInfoNotFoundError:
        local_zone = ZoneInfo("Asia/Kolkata")
    today = datetime.now(local_zone).date()
    start_date = from_date or today
    end_date = to_date or today
    if end_date < start_date:
        raise HTTPException(status_code=422, detail="End date cannot be before start date.")
    start = datetime.combine(start_date, time.min, tzinfo=local_zone).astimezone(timezone.utc)
    end = datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=local_zone).astimezone(timezone.utc)
    return start, end


def sale_payload(db: Session, sale: Sale, include_lines: bool = True) -> dict:
    branch = db.get(Branch, sale.branch_id)
    creator = db.get(User, sale.created_by)
    result = {
        "id": str(sale.id),
        "business_id": str(sale.business_id),
        "branch_id": str(sale.branch_id),
        "branch_name": branch.name if branch else "Branch",
        "invoice_number": sale.invoice_number,
        "customer_name": sale.customer_name,
        "customer_mobile": sale.customer_mobile,
        "subtotal": str(sale.subtotal),
        "tax_total": str(sale.tax_total),
        "grand_total": str(sale.grand_total),
        "status": sale.status,
        "created_by": creator.full_name if creator else "Staff",
        "created_at": sale.created_at.isoformat() if sale.created_at else None,
    }
    if include_lines:
        items = db.scalars(select(SaleItem).where(
            SaleItem.business_id == sale.business_id, SaleItem.sale_id == sale.id
        ).order_by(SaleItem.id)).all()
        payments = db.scalars(select(SalePayment).where(
            SalePayment.business_id == sale.business_id, SalePayment.sale_id == sale.id
        ).order_by(SalePayment.created_at)).all()
        result["items"] = [{
            "product_id": str(item.product_id),
            "product_name": item.product_name,
            "sku": item.sku,
            "quantity": str(item.quantity),
            "unit_price": str(item.unit_price),
            "tax_rate": str(item.tax_rate),
            "subtotal": str(item.subtotal),
            "tax_amount": str(item.tax_amount),
            "line_total": str(item.line_total),
        } for item in items]
        result["payments"] = [{
            "method": payment.method,
            "amount": str(payment.amount),
            "reference": payment.reference,
        } for payment in payments]
    return result


def sale_conditions(db: Session, business_id: uuid.UUID, user: User, branch_id: uuid.UUID | None,
                    from_date: date | None, to_date: date | None):
    membership = get_membership(db, user, business_id)
    require_permission(membership, "sales:read")
    start, end = sale_window(db, business_id, from_date, to_date)
    conditions = [Sale.business_id == business_id, Sale.created_at >= start, Sale.created_at < end]
    if branch_id is not None:
        ensure_branch_access(db, membership, branch_id)
        conditions.append(Sale.branch_id == branch_id)
    else:
        allowed = scoped_branch_ids(db, membership)
        if allowed is not None:
            conditions.append(Sale.branch_id.in_(allowed))
    return membership, conditions


@router.post("/sales", status_code=201)
def create_sale(business_id: uuid.UUID, payload: SaleCreate, db: Db, user: CurrentUser):
    membership = get_membership(db, user, business_id)
    require_permission(membership, "sales:write")
    ensure_branch_access(db, membership, payload.branch_id)

    canonical = payload.model_dump(mode="json", exclude={"idempotency_key"})
    request_hash = hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    key = str(payload.idempotency_key)
    previous = db.scalar(select(Sale).where(
        Sale.business_id == business_id, Sale.idempotency_key == key
    ))
    if previous is not None:
        if previous.request_hash != request_hash:
            raise HTTPException(status_code=409, detail="This checkout key was already used for a different sale.")
        return sale_payload(db, previous)

    # Combine repeated cart rows before stock validation and invoice creation.
    requested: dict[uuid.UUID, Decimal] = {}
    for line in payload.items:
        requested[line.product_id] = requested.get(line.product_id, Decimal("0")) + line.quantity

    product_rows = db.scalars(select(Product).where(
        Product.business_id == business_id,
        Product.id.in_(list(requested.keys())),
        Product.active.is_(True),
    ).with_for_update()).all()
    products = {product.id: product for product in product_rows}
    if len(products) != len(requested):
        raise HTTPException(status_code=422, detail="One or more products are unavailable in this business.")

    inventory_rows = db.scalars(select(BranchInventory).where(
        BranchInventory.business_id == business_id,
        BranchInventory.branch_id == payload.branch_id,
        BranchInventory.product_id.in_(list(requested.keys())),
    ).with_for_update()).all()
    inventory_by_product = {row.product_id: row for row in inventory_rows}
    if len(inventory_by_product) != len(requested):
        raise HTTPException(status_code=409, detail="Stock is not configured for every cart item at this branch.")

    prepared_items = []
    subtotal_total = ZERO
    tax_total = ZERO
    for product_id, quantity in requested.items():
        stock = inventory_by_product[product_id]
        if stock.quantity < quantity:
            raise HTTPException(
                status_code=409,
                detail=f"Not enough stock for {products[product_id].name}. Available: {stock.quantity}.",
            )
        product = products[product_id]
        line_subtotal = money(Decimal(product.unit_price) * quantity)
        line_tax = money(line_subtotal * Decimal(product.tax_rate) / Decimal("100"))
        line_total = money(line_subtotal + line_tax)
        subtotal_total += line_subtotal
        tax_total += line_tax
        prepared_items.append({
            "product": product, "quantity": quantity, "subtotal": line_subtotal,
            "tax": line_tax, "total": line_total,
        })

    grand_total = money(subtotal_total + tax_total)
    paid_total = money(sum((payment.amount for payment in payload.payments), ZERO))
    if paid_total != grand_total:
        raise HTTPException(
            status_code=422,
            detail=f"Payment total must equal the invoice total of {grand_total}.",
        )

    now = datetime.now(timezone.utc)
    invoice_number = f"INV-{now.strftime('%Y%m%d')}-{secrets.token_hex(4).upper()}"
    sale = Sale(
        business_id=business_id,
        branch_id=payload.branch_id,
        created_by=user.id,
        invoice_number=invoice_number,
        idempotency_key=key,
        request_hash=request_hash,
        customer_name=payload.customer_name,
        customer_mobile=payload.customer_mobile,
        subtotal=subtotal_total,
        tax_total=tax_total,
        grand_total=grand_total,
        status="paid",
    )
    db.add(sale)
    db.flush()

    for item in prepared_items:
        stock = inventory_by_product[item["product"].id]
        stock.quantity = Decimal(stock.quantity) - item["quantity"]
        product = item["product"]
        db.add(SaleItem(
            business_id=business_id, sale_id=sale.id, product_id=product.id,
            product_name=product.name, sku=product.sku,
            quantity=item["quantity"], unit_price=product.unit_price,
            tax_rate=product.tax_rate, subtotal=item["subtotal"],
            tax_amount=item["tax"], line_total=item["total"],
        ))
    db.add_all([
        SalePayment(
            business_id=business_id, sale_id=sale.id, method=payment.method,
            amount=payment.amount, reference=payment.reference,
        ) for payment in payload.payments
    ])
    db.add(AuditLog(
        business_id=business_id, actor_user_id=user.id, branch_id=payload.branch_id,
        action="sale.completed", entity_type="sale", entity_id=sale.id,
        metadata_json={"invoice_number": invoice_number, "grand_total": str(grand_total)},
    ))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        duplicate = db.scalar(select(Sale).where(
            Sale.business_id == business_id, Sale.idempotency_key == key
        ))
        if duplicate is not None and duplicate.request_hash == request_hash:
            return sale_payload(db, duplicate)
        raise HTTPException(status_code=409, detail="The sale conflicts with another checkout. Refresh stock and try again.")
    db.refresh(sale)
    return sale_payload(db, sale)


@router.get("/sales")
def list_sales(
    business_id: uuid.UUID, db: Db, user: CurrentUser,
    branch_id: uuid.UUID | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    search: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100000),
):
    _, conditions = sale_conditions(db, business_id, user, branch_id, from_date, to_date)
    query = select(Sale).where(*conditions)
    if search:
        term = f"%{search.strip()}%"
        query = query.where((Sale.invoice_number.ilike(term)) | (Sale.customer_name.ilike(term)) | (Sale.customer_mobile.ilike(term)))
    rows = db.scalars(query.order_by(Sale.created_at.desc()).limit(limit).offset(offset)).all()
    return {"items": [sale_payload(db, sale, include_lines=False) for sale in rows], "limit": limit, "offset": offset}


@router.get("/sales/{sale_id}")
def get_sale(business_id: uuid.UUID, sale_id: uuid.UUID, db: Db, user: CurrentUser):
    membership = get_membership(db, user, business_id)
    require_permission(membership, "sales:read")
    sale = db.scalar(select(Sale).where(Sale.id == sale_id, Sale.business_id == business_id))
    if sale is None:
        raise HTTPException(status_code=404, detail="Sale not found.")
    ensure_branch_access(db, membership, sale.branch_id)
    return sale_payload(db, sale)


@router.get("/reports/sales")
def sales_report(
    business_id: uuid.UUID, db: Db, user: CurrentUser,
    branch_id: uuid.UUID | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
):
    _, conditions = sale_conditions(db, business_id, user, branch_id, from_date, to_date)
    totals = db.execute(select(
        func.count(Sale.id),
        func.coalesce(func.sum(Sale.subtotal), 0),
        func.coalesce(func.sum(Sale.tax_total), 0),
        func.coalesce(func.sum(Sale.grand_total), 0),
    ).where(*conditions)).one()
    daily_rows = db.execute(select(
        func.date(Sale.created_at), func.count(Sale.id), func.coalesce(func.sum(Sale.grand_total), 0)
    ).where(*conditions).group_by(func.date(Sale.created_at)).order_by(func.date(Sale.created_at))).all()
    branch_rows = db.execute(select(
        Branch.id, Branch.name, func.count(Sale.id), func.coalesce(func.sum(Sale.grand_total), 0)
    ).join(Sale, (Sale.branch_id == Branch.id) & (Sale.business_id == Branch.business_id))
     .where(*conditions).group_by(Branch.id, Branch.name).order_by(func.sum(Sale.grand_total).desc())).all()
    payment_rows = db.execute(select(
        SalePayment.method, func.coalesce(func.sum(SalePayment.amount), 0)
    ).join(Sale, (Sale.id == SalePayment.sale_id) & (Sale.business_id == SalePayment.business_id))
     .where(*conditions).group_by(SalePayment.method)).all()
    count, subtotal, tax_total, grand_total = totals
    return {
        "order_count": int(count),
        "subtotal": str(money(Decimal(subtotal))),
        "tax_total": str(money(Decimal(tax_total))),
        "gross_sales": str(money(Decimal(grand_total))),
        "average_order_value": str(money(Decimal(grand_total) / count)) if count else "0.00",
        "daily": [{"date": str(day), "orders": int(orders), "sales": str(money(Decimal(amount)))} for day, orders, amount in daily_rows],
        "by_branch": [{"branch_id": str(branch_id_value), "branch_name": name, "orders": int(orders), "sales": str(money(Decimal(amount)))} for branch_id_value, name, orders, amount in branch_rows],
        "by_payment_method": [{"method": method, "amount": str(money(Decimal(amount)))} for method, amount in payment_rows],
    }
