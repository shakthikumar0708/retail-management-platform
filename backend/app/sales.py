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
from .models import (
    AuditLog, Branch, BranchInventory, Business, Customer, CustomerCardAlias, CustomerPointsLedger,
    Product, Sale, SaleItem, SalePayment, User,
)
from .schemas import SaleCreate

router = APIRouter(prefix="/api/v1/businesses/{business_id}", tags=["sales"])
Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
CENT = Decimal("0.01")
ZERO = Decimal("0.00")
POINT_DISCOUNT = Decimal("0.10")  # 100 points = ₹10
POINTS_EARN_RATE = Decimal("0.02")  # Earn 2% of the rounded paid bill as whole points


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
        "customer_id": str(sale.customer_id) if sale.customer_id else None,
        "customer_points_balance": db.get(Customer, sale.customer_id).points_balance if sale.customer_id and db.get(Customer, sale.customer_id) else None,
        "membership_card_code": sale.membership_card_code,
        "customer_name": sale.customer_name,
        "customer_mobile": sale.customer_mobile,
        "subtotal": str(sale.subtotal),
        "tax_total": str(sale.tax_total),
        "discount_amount": str(sale.discount_amount),
        "round_off_amount": str(sale.round_off_amount),
        "loyalty_points_redeemed": sale.loyalty_points_redeemed,
        "loyalty_points_earned": sale.loyalty_points_earned,
        "grand_total": str(sale.grand_total),
        "amount_received": str(sale.amount_received),
        "change_due": str(sale.change_due),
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
            "tendered_amount": str(payment.tendered_amount),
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

    customer = None
    if payload.membership_card_code:
        normalized_card_code = payload.membership_card_code.strip().upper()
        customer = db.scalar(select(Customer).where(
            Customer.business_id == business_id,
            Customer.card_code == normalized_card_code,
        ).with_for_update())
        if customer is None:
            alias = db.scalar(select(CustomerCardAlias).where(
                CustomerCardAlias.business_id == business_id,
                CustomerCardAlias.card_code == normalized_card_code,
            ))
            if alias is not None:
                customer = db.scalar(select(Customer).where(
                    Customer.business_id == business_id,
                    Customer.id == alias.customer_id,
                ).with_for_update())
        if customer is None or customer.status != "active":
            raise HTTPException(status_code=404, detail="Membership card was not found or is not active in this business.")
    elif payload.redeem_points:
        raise HTTPException(status_code=422, detail="Enter a valid membership card before redeeming points.")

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

    before_discount = money(subtotal_total + tax_total)
    if payload.redeem_points and customer is None:
        raise HTTPException(status_code=422, detail="Enter a valid membership card before redeeming points.")
    if customer and payload.redeem_points > customer.points_balance:
        raise HTTPException(status_code=409, detail=f"This member has only {customer.points_balance} points available.")

    discount_total = money(POINT_DISCOUNT * payload.redeem_points)
    if discount_total >= before_discount and payload.redeem_points:
        raise HTTPException(status_code=422, detail="Points cannot reduce this bill to zero. Redeem fewer points.")
    unrounded_total = money(before_discount - discount_total)
    # Always round a fractional rupee upward: ₹3.30 and ₹3.70 both become ₹4.00.
    grand_total = unrounded_total.to_integral_value(rounding="ROUND_CEILING").quantize(CENT)
    round_off_amount = money(grand_total - unrounded_total)
    if grand_total <= ZERO:
        raise HTTPException(status_code=422, detail="Sale total must be greater than zero.")

    tendered_total = money(sum((payment.amount for payment in payload.payments), ZERO))
    if len(payload.payments) == 1:
        tender = payload.payments[0]
        if tendered_total < grand_total:
            raise HTTPException(
                status_code=422,
                detail=f"Amount received is below the bill total. Balance due: {money(grand_total - tendered_total)}.",
            )
        if tender.method != "cash" and tendered_total != grand_total:
            raise HTTPException(status_code=422, detail="UPI and card payments must match the exact bill total.")
        change_due = money(tendered_total - grand_total) if tender.method == "cash" else ZERO
        payment_records = [(tender, grand_total)]
    else:
        if tendered_total != grand_total:
            raise HTTPException(status_code=422, detail="For split payments, the total of all payment amounts must exactly match the bill.")
        change_due = ZERO
        payment_records = [(payment, payment.amount) for payment in payload.payments]

    points_earned = int((grand_total * POINTS_EARN_RATE).quantize(Decimal("1"), rounding=ROUND_HALF_UP)) if customer else 0
    customer_name = customer.full_name if customer else payload.customer_name
    customer_mobile = customer.mobile if customer else payload.customer_mobile
    card_code = customer.card_code if customer else None

    now = datetime.now(timezone.utc)
    invoice_number = f"INV-{now.strftime('%Y%m%d')}-{secrets.token_hex(4).upper()}"
    sale = Sale(
        business_id=business_id,
        branch_id=payload.branch_id,
        created_by=user.id,
        invoice_number=invoice_number,
        idempotency_key=key,
        request_hash=request_hash,
        customer_id=customer.id if customer else None,
        membership_card_code=card_code,
        customer_name=customer_name,
        customer_mobile=customer_mobile,
        subtotal=subtotal_total,
        tax_total=tax_total,
        discount_amount=discount_total,
        round_off_amount=round_off_amount,
        loyalty_points_redeemed=payload.redeem_points,
        loyalty_points_earned=points_earned,
        grand_total=grand_total,
        amount_received=tendered_total,
        change_due=change_due,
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
            amount=applied_amount, tendered_amount=payment.amount, reference=payment.reference,
        ) for payment, applied_amount in payment_records
    ])

    if customer:
        customer.points_balance = customer.points_balance - payload.redeem_points + points_earned
        if payload.redeem_points:
            db.add(CustomerPointsLedger(
                business_id=business_id, customer_id=customer.id, sale_id=sale.id,
                entry_type="redeem", points_delta=-payload.redeem_points,
                description=f"Redeemed {payload.redeem_points} points on invoice {invoice_number}",
            ))
        if points_earned:
            db.add(CustomerPointsLedger(
                business_id=business_id, customer_id=customer.id, sale_id=sale.id,
                entry_type="earn", points_delta=points_earned,
                description=f"Earned {points_earned} points on invoice {invoice_number}",
            ))

    db.add(AuditLog(
        business_id=business_id, actor_user_id=user.id, branch_id=payload.branch_id,
        action="sale.completed", entity_type="sale", entity_id=sale.id,
        metadata_json={
            "invoice_number": invoice_number, "grand_total": str(grand_total),
            "discount_amount": str(discount_total), "round_off_amount": str(round_off_amount),
            "loyalty_points_redeemed": payload.redeem_points,
            "loyalty_points_earned": points_earned, "change_due": str(change_due),
        },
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
    business_id: uuid.UUID,
    db: Db,
    user: CurrentUser,
    branch_id: uuid.UUID | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    product_id: uuid.UUID | None = None,
    category: str | None = Query(default=None, max_length=100),
    employee_id: uuid.UUID | None = None,
    payment_method: str | None = Query(default=None, pattern="^(cash|upi|card)$"),
    customer_search: str | None = Query(default=None, max_length=100),
):
    membership, conditions = sale_conditions(db, business_id, user, branch_id, from_date, to_date)

    if product_id is not None:
        matching_product_sale = select(SaleItem.id).where(
            SaleItem.business_id == business_id,
            SaleItem.sale_id == Sale.id,
            SaleItem.product_id == product_id,
        ).correlate(Sale).exists()
        conditions.append(matching_product_sale)

    if category:
        matching_category_sale = (
            select(SaleItem.id)
            .join(Product, (Product.id == SaleItem.product_id) & (Product.business_id == SaleItem.business_id))
            .where(
                SaleItem.business_id == business_id,
                SaleItem.sale_id == Sale.id,
                Product.category.ilike(category.strip()),
            )
            .correlate(Sale)
            .exists()
        )
        conditions.append(matching_category_sale)

    if employee_id is not None:
        conditions.append(Sale.created_by == employee_id)

    if payment_method:
        matching_payment = select(SalePayment.id).where(
            SalePayment.business_id == business_id,
            SalePayment.sale_id == Sale.id,
            SalePayment.method == payment_method,
        ).correlate(Sale).exists()
        conditions.append(matching_payment)

    if customer_search:
        term = f"%{customer_search.strip()}%"
        conditions.append(
            Sale.customer_name.ilike(term)
            | Sale.customer_mobile.ilike(term)
            | Sale.membership_card_code.ilike(term)
        )

    totals = db.execute(select(
        func.count(Sale.id),
        func.coalesce(func.sum(Sale.subtotal), 0),
        func.coalesce(func.sum(Sale.tax_total), 0),
        func.coalesce(func.sum(Sale.discount_amount), 0),
        func.coalesce(func.sum(Sale.grand_total), 0),
        func.coalesce(func.sum(Sale.amount_received), 0),
        func.coalesce(func.sum(Sale.change_due), 0),
        func.coalesce(func.sum(Sale.loyalty_points_earned), 0),
        func.coalesce(func.sum(Sale.loyalty_points_redeemed), 0),
    ).where(*conditions)).one()

    matching_sales = select(Sale.id).where(*conditions).correlate(None)
    daily_rows = db.execute(select(
        func.date(Sale.created_at),
        func.count(Sale.id),
        func.coalesce(func.sum(Sale.grand_total), 0),
    ).where(*conditions).group_by(func.date(Sale.created_at)).order_by(func.date(Sale.created_at))).all()

    branch_rows = db.execute(select(
        Branch.id, Branch.name, func.count(Sale.id), func.coalesce(func.sum(Sale.grand_total), 0)
    ).join(Sale, (Sale.branch_id == Branch.id) & (Sale.business_id == Branch.business_id))
     .where(*conditions).group_by(Branch.id, Branch.name).order_by(func.sum(Sale.grand_total).desc())).all()

    payment_rows = db.execute(select(
        SalePayment.method, func.coalesce(func.sum(SalePayment.amount), 0)
    ).join(Sale, (Sale.id == SalePayment.sale_id) & (Sale.business_id == SalePayment.business_id))
     .where(*conditions).group_by(SalePayment.method).order_by(func.sum(SalePayment.amount).desc())).all()

    product_rows = db.execute(select(
        SaleItem.product_id,
        SaleItem.product_name,
        SaleItem.sku,
        func.coalesce(func.sum(SaleItem.quantity), 0),
        func.count(func.distinct(SaleItem.sale_id)),
        func.coalesce(func.sum(SaleItem.subtotal), 0),
        func.coalesce(func.sum(SaleItem.tax_amount), 0),
        func.coalesce(func.sum(SaleItem.line_total), 0),
    ).where(
        SaleItem.business_id == business_id,
        SaleItem.sale_id.in_(matching_sales),
    ).group_by(SaleItem.product_id, SaleItem.product_name, SaleItem.sku)
     .order_by(func.sum(SaleItem.line_total).desc()).limit(20)).all()

    category_rows = db.execute(select(
        func.coalesce(Product.category, "Uncategorised"),
        func.count(func.distinct(SaleItem.sale_id)),
        func.coalesce(func.sum(SaleItem.quantity), 0),
        func.coalesce(func.sum(SaleItem.line_total), 0),
    ).join(SaleItem, (SaleItem.product_id == Product.id) & (SaleItem.business_id == Product.business_id))
     .where(
        Product.business_id == business_id,
        SaleItem.sale_id.in_(matching_sales),
    ).group_by(Product.category)
     .order_by(func.sum(SaleItem.line_total).desc())).all()

    employee_rows = db.execute(select(
        User.id,
        User.full_name,
        func.count(Sale.id),
        func.coalesce(func.sum(Sale.grand_total), 0),
    ).join(Sale, (Sale.created_by == User.id))
     .where(*conditions).group_by(User.id, User.full_name)
     .order_by(func.sum(Sale.grand_total).desc())).all()

    customer_rows = db.execute(select(
        func.coalesce(Sale.customer_name, "Walk-in customer"),
        func.coalesce(Sale.customer_mobile, ""),
        func.count(Sale.id),
        func.coalesce(func.sum(Sale.grand_total), 0),
    ).where(*conditions).group_by(Sale.customer_name, Sale.customer_mobile)
     .order_by(func.sum(Sale.grand_total).desc()).limit(20)).all()

    count, subtotal, tax_total, discount_total, grand_total, received_total, change_total, points_earned, points_redeemed = totals

    # Compare the selected date span with the immediately preceding span of equal length.
    business = db.get(Business, business_id)
    try:
        local_zone = ZoneInfo(business.timezone)
    except (AttributeError, ZoneInfoNotFoundError):
        local_zone = ZoneInfo("Asia/Kolkata")
    today = datetime.now(local_zone).date()
    current_start = from_date or today
    current_end = to_date or today
    span_days = (current_end - current_start).days + 1
    previous_start = current_start - timedelta(days=span_days)
    previous_end = current_start - timedelta(days=1)
    _, previous_conditions = sale_conditions(
        db, business_id, user, branch_id, previous_start, previous_end
    )
    if product_id is not None:
        previous_conditions.append(select(SaleItem.id).where(
            SaleItem.business_id == business_id,
            SaleItem.sale_id == Sale.id,
            SaleItem.product_id == product_id,
        ).exists())
    if category:
        previous_conditions.append(
            select(SaleItem.id)
            .join(Product, (Product.id == SaleItem.product_id) & (Product.business_id == SaleItem.business_id))
            .where(
                SaleItem.business_id == business_id,
                SaleItem.sale_id == Sale.id,
                Product.category.ilike(category.strip()),
            ).exists()
        )
    if employee_id is not None:
        previous_conditions.append(Sale.created_by == employee_id)
    if payment_method:
        previous_conditions.append(select(SalePayment.id).where(
            SalePayment.business_id == business_id,
            SalePayment.sale_id == Sale.id,
            SalePayment.method == payment_method,
        ).exists())
    if customer_search:
        previous_term = f"%{customer_search.strip()}%"
        previous_conditions.append(
            Sale.customer_name.ilike(previous_term)
            | Sale.customer_mobile.ilike(previous_term)
            | Sale.membership_card_code.ilike(previous_term)
        )
    previous = db.execute(select(
        func.count(Sale.id),
        func.coalesce(func.sum(Sale.grand_total), 0),
    ).where(*previous_conditions)).one()
    previous_count, previous_sales = previous
    current_value = Decimal(grand_total)
    previous_value = Decimal(previous_sales)
    change_percent = (
        str(money((current_value - previous_value) * Decimal("100") / previous_value))
        if previous_value else None
    )

    return {
        "filters": {
            "from_date": str(current_start),
            "to_date": str(current_end),
            "branch_id": str(branch_id) if branch_id else None,
            "product_id": str(product_id) if product_id else None,
            "category": category,
            "employee_id": str(employee_id) if employee_id else None,
            "payment_method": payment_method,
            "customer_search": customer_search,
        },
        "order_count": int(count),
        "subtotal": str(money(Decimal(subtotal))),
        "tax_total": str(money(Decimal(tax_total))),
        "discount_total": str(money(Decimal(discount_total))),
        "gross_sales": str(money(current_value)),
        "amount_received": str(money(Decimal(received_total))),
        "change_due": str(money(Decimal(change_total))),
        "loyalty_points_earned": int(points_earned),
        "loyalty_points_redeemed": int(points_redeemed),
        "average_order_value": str(money(current_value / count)) if count else "0.00",
        "comparison": {
            "from_date": str(previous_start),
            "to_date": str(previous_end),
            "order_count": int(previous_count),
            "sales": str(money(previous_value)),
            "sales_change_percent": change_percent,
        },
        "daily": [
            {"date": str(day), "orders": int(orders), "sales": str(money(Decimal(amount)))}
            for day, orders, amount in daily_rows
        ],
        "by_branch": [
            {"branch_id": str(branch_id_value), "branch_name": name, "orders": int(orders), "sales": str(money(Decimal(amount)))}
            for branch_id_value, name, orders, amount in branch_rows
        ],
        "by_payment_method": [
            {"method": method, "amount": str(money(Decimal(amount)))}
            for method, amount in payment_rows
        ],
        "by_product": [
            {
                "product_id": str(product_id_value),
                "product_name": name,
                "sku": sku,
                "units_sold": str(quantity),
                "orders": int(orders),
                "subtotal": str(money(Decimal(product_subtotal))),
                "tax": str(money(Decimal(product_tax))),
                "sales": str(money(Decimal(product_sales))),
            }
            for product_id_value, name, sku, quantity, orders, product_subtotal, product_tax, product_sales in product_rows
        ],
        "by_category": [
            {"category": name, "orders": int(orders), "units_sold": str(quantity), "sales": str(money(Decimal(amount)))}
            for name, orders, quantity, amount in category_rows
        ],
        "by_employee": [
            {"employee_id": str(employee_id_value), "employee_name": name, "orders": int(orders), "sales": str(money(Decimal(amount)))}
            for employee_id_value, name, orders, amount in employee_rows
        ],
        "by_customer": [
            {"customer_name": name, "customer_mobile": mobile, "orders": int(orders), "sales": str(money(Decimal(amount)))}
            for name, mobile, orders, amount in customer_rows
        ],
    }
