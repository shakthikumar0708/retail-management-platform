import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, JSON, Numeric, String, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class Business(Base):
    __tablename__ = "businesses"
    __table_args__ = (CheckConstraint("operating_mode IN ('single_store','multi_branch')", name="ck_business_operating_mode"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    operating_mode: Mapped[str] = mapped_column(String(20), nullable=False, default="single_store")
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Kolkata")
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Branch(Base):
    __tablename__ = "branches"
    __table_args__ = (
        CheckConstraint("status IN ('active','temporarily_closed','archived')", name="ck_branch_status"),
        UniqueConstraint("business_id", "code", name="uq_branch_business_code"),
        UniqueConstraint("business_id", "id", name="uq_branch_business_id"),
        Index("ix_branches_business_status", "business_id", "status"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("businesses.id"), nullable=False)
    code: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    address: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("status IN ('active','disabled')", name="ck_user_status"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    mobile: Mapped[str | None] = mapped_column(String(20))
    password_hash: Mapped[str] = mapped_column(String(512), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    token_version: Mapped[int] = mapped_column(nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PlatformAdmin(Base):
    __tablename__ = "platform_admins"
    __table_args__ = (CheckConstraint("role IN ('super_admin','platform_admin')", name="ck_platform_admin_role"),)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role: Mapped[str] = mapped_column(String(24), nullable=False, default="platform_admin")
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class BusinessMembership(Base):
    __tablename__ = "business_memberships"
    __table_args__ = (
        CheckConstraint("role IN ('owner','admin','manager','cashier','staff')", name="ck_membership_role"),
        CheckConstraint("status IN ('active','revoked','suspended')", name="ck_membership_status"),
        UniqueConstraint("business_id", "user_id", name="uq_membership_business_user"),
        UniqueConstraint("business_id", "id", name="uq_membership_business_id"),
        Index("ix_memberships_user_status", "user_id", "status"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("businesses.id"), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    reports_to_membership_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("business_memberships.id"))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class UserBranchAccess(Base):
    __tablename__ = "user_branch_access"
    __table_args__ = (
        ForeignKeyConstraint(["business_id", "membership_id"], ["business_memberships.business_id", "business_memberships.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["business_id", "branch_id"], ["branches.business_id", "branches.id"], ondelete="CASCADE"),
    )
    business_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    membership_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    branch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint("unit_price >= 0", name="ck_product_price_nonnegative"),
        CheckConstraint("tax_rate >= 0 AND tax_rate <= 100", name="ck_product_tax_rate"),
        UniqueConstraint("business_id", "sku", name="uq_product_business_sku"),
        UniqueConstraint("business_id", "barcode", name="uq_product_business_barcode"),
        UniqueConstraint("business_id", "id", name="uq_product_business_id"),
        Index("ix_products_business_active_name", "business_id", "active", "name"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("businesses.id"), nullable=False)
    sku: Mapped[str] = mapped_column(String(64), nullable=False)
    barcode: Mapped[str | None] = mapped_column(String(128))
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    category: Mapped[str | None] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(String(2000))
    image_url: Mapped[str | None] = mapped_column(String(500))
    unit_price: Mapped[object] = mapped_column(Numeric(14, 2), nullable=False)
    tax_rate: Mapped[object] = mapped_column(Numeric(6, 3), nullable=False, default=0)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class BranchInventory(Base):
    __tablename__ = "branch_inventory"
    __table_args__ = (
        CheckConstraint("quantity >= 0 AND reorder_level >= 0", name="ck_inventory_quantities_nonnegative"),
        UniqueConstraint("branch_id", "product_id", name="uq_inventory_branch_product"),
        ForeignKeyConstraint(["business_id", "branch_id"], ["branches.business_id", "branches.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["business_id", "product_id"], ["products.business_id", "products.id"], ondelete="CASCADE"),
        Index("ix_inventory_business_branch", "business_id", "branch_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    branch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    quantity: Mapped[object] = mapped_column(Numeric(14, 3), nullable=False, default=0)
    reorder_level: Mapped[object] = mapped_column(Numeric(14, 3), nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_business_created", "business_id", "created_at"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("businesses.id"), nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"))
    branch_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True))
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True))
    metadata_json: Mapped[dict] = mapped_column("metadata", JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class MemberInvitation(Base):
    __tablename__ = "member_invitations"
    __table_args__ = (
        CheckConstraint("role IN ('owner','admin','manager','cashier','staff')", name="ck_invitation_role"),
        Index("ix_member_invites_business_email", "business_id", "email"),
        Index("ix_member_invites_expires", "expires_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("businesses.id"), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    branch_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    reports_to_membership_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("business_memberships.id"))
    invited_by: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Sale(Base):
    __tablename__ = "sales"
    __table_args__ = (
        UniqueConstraint("business_id", "id", name="uq_sale_business_id"),
        UniqueConstraint("business_id", "invoice_number", name="uq_sale_business_invoice"),
        UniqueConstraint("business_id", "idempotency_key", name="uq_sale_business_idempotency"),
        ForeignKeyConstraint(["business_id", "branch_id"], ["branches.business_id", "branches.id"], ondelete="RESTRICT"),
        CheckConstraint("subtotal >= 0 AND tax_total >= 0 AND grand_total >= 0", name="ck_sale_amounts_nonnegative"),
        CheckConstraint("status IN ('paid')", name="ck_sale_status"),
        Index("ix_sales_business_created", "business_id", "created_at"),
        Index("ix_sales_branch_created", "branch_id", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("businesses.id"), nullable=False)
    branch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False)
    invoice_number: Mapped[str] = mapped_column(String(40), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(36), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("customers.id"))
    membership_card_code: Mapped[str | None] = mapped_column(String(24))
    customer_name: Mapped[str | None] = mapped_column(String(120))
    customer_mobile: Mapped[str | None] = mapped_column(String(20))
    subtotal: Mapped[object] = mapped_column(Numeric(14, 2), nullable=False)
    tax_total: Mapped[object] = mapped_column(Numeric(14, 2), nullable=False)
    discount_amount: Mapped[object] = mapped_column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    round_off_amount: Mapped[object] = mapped_column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    loyalty_points_redeemed: Mapped[int] = mapped_column(nullable=False, default=0, server_default="0")
    loyalty_points_earned: Mapped[int] = mapped_column(nullable=False, default=0, server_default="0")
    grand_total: Mapped[object] = mapped_column(Numeric(14, 2), nullable=False)
    amount_received: Mapped[object] = mapped_column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    change_due: Mapped[object] = mapped_column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="paid")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class SaleItem(Base):
    __tablename__ = "sale_items"
    __table_args__ = (
        ForeignKeyConstraint(["business_id", "sale_id"], ["sales.business_id", "sales.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["business_id", "product_id"], ["products.business_id", "products.id"], ondelete="RESTRICT"),
        CheckConstraint("quantity > 0", name="ck_sale_item_quantity_positive"),
        CheckConstraint("unit_price >= 0 AND tax_rate >= 0 AND tax_rate <= 100", name="ck_sale_item_price_tax"),
        CheckConstraint("subtotal >= 0 AND tax_amount >= 0 AND line_total >= 0", name="ck_sale_item_amounts"),
        Index("ix_sale_items_sale", "business_id", "sale_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    sale_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    product_name: Mapped[str] = mapped_column(String(160), nullable=False)
    sku: Mapped[str] = mapped_column(String(64), nullable=False)
    quantity: Mapped[object] = mapped_column(Numeric(14, 3), nullable=False)
    unit_price: Mapped[object] = mapped_column(Numeric(14, 2), nullable=False)
    tax_rate: Mapped[object] = mapped_column(Numeric(6, 3), nullable=False)
    subtotal: Mapped[object] = mapped_column(Numeric(14, 2), nullable=False)
    tax_amount: Mapped[object] = mapped_column(Numeric(14, 2), nullable=False)
    line_total: Mapped[object] = mapped_column(Numeric(14, 2), nullable=False)


class SalePayment(Base):
    __tablename__ = "sale_payments"
    __table_args__ = (
        ForeignKeyConstraint(["business_id", "sale_id"], ["sales.business_id", "sales.id"], ondelete="CASCADE"),
        CheckConstraint("method IN ('cash','upi','card')", name="ck_sale_payment_method"),
        CheckConstraint("amount > 0", name="ck_sale_payment_amount_positive"),
        Index("ix_sale_payments_sale", "business_id", "sale_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    sale_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    method: Mapped[str] = mapped_column(String(12), nullable=False)
    amount: Mapped[object] = mapped_column(Numeric(14, 2), nullable=False)
    tendered_amount: Mapped[object] = mapped_column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    reference: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)



class Customer(Base):
    __tablename__ = "customers"
    __table_args__ = (
        UniqueConstraint("business_id", "id", name="uq_customer_business_id"),
        UniqueConstraint("business_id", "card_code", name="uq_customer_business_card"),
        UniqueConstraint("business_id", "mobile_normalized", name="uq_customer_business_mobile_normalized"),
        CheckConstraint("points_balance >= 0", name="ck_customer_points_nonnegative"),
        CheckConstraint("status IN ('active','blocked')", name="ck_customer_status"),
        Index("ix_customers_business_name", "business_id", "full_name"),
        Index("ix_customers_business_mobile", "business_id", "mobile"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("businesses.id"), nullable=False)
    card_code: Mapped[str] = mapped_column(String(24), nullable=False)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    mobile: Mapped[str] = mapped_column(String(20), nullable=False)
    mobile_normalized: Mapped[str] = mapped_column(String(20), nullable=False)
    points_balance: Mapped[int] = mapped_column(nullable=False, default=0, server_default="0")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active", server_default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)




class CustomerCardAlias(Base):
    __tablename__ = "customer_card_aliases"
    __table_args__ = (
        ForeignKeyConstraint(
            ["business_id", "customer_id"],
            ["customers.business_id", "customers.id"],
            ondelete="CASCADE",
        ),
        Index("ix_customer_card_alias_customer", "business_id", "customer_id"),
    )
    business_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    card_code: Mapped[str] = mapped_column(String(24), primary_key=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class CustomerPointsLedger(Base):
    __tablename__ = "customer_points_ledger"
    __table_args__ = (
        ForeignKeyConstraint(["business_id", "customer_id"], ["customers.business_id", "customers.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["business_id", "sale_id"], ["sales.business_id", "sales.id"]),
        CheckConstraint("points_delta <> 0", name="ck_points_ledger_delta_nonzero"),
        CheckConstraint("entry_type IN ('earn','redeem','gift_redeem','adjustment')", name="ck_points_ledger_type"),
        Index("ix_points_ledger_customer_created", "business_id", "customer_id", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    sale_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True))
    entry_type: Mapped[str] = mapped_column(String(16), nullable=False)
    points_delta: Mapped[int] = mapped_column(nullable=False)
    description: Mapped[str] = mapped_column(String(240), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    __table_args__ = (
        UniqueConstraint("refresh_token_hash", name="uq_auth_session_refresh_hash"),
        ForeignKeyConstraint(["business_id", "branch_id"], ["branches.business_id", "branches.id"]),
        Index("ix_auth_sessions_user_expiry", "user_id", "expires_at"),
        CheckConstraint(
            "(owner_access = true AND business_id IS NULL AND branch_id IS NULL) OR "
            "(owner_access = false AND business_id IS NOT NULL AND branch_id IS NOT NULL)",
            name="ck_auth_session_scope",
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    refresh_token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    business_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True))
    branch_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True))
    owner_access: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    token_version: Mapped[int] = mapped_column(nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SubscriptionPlan(Base):
    __tablename__ = "subscription_plans"
    __table_args__ = (
        UniqueConstraint("code", name="uq_subscription_plan_code"),
        CheckConstraint("billing_interval IN ('monthly','quarterly','yearly')", name="ck_plan_interval"),
        CheckConstraint("price_amount >= 0", name="ck_plan_price_nonnegative"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(String(1000))
    price_amount: Mapped[object] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    billing_interval: Mapped[str] = mapped_column(String(16), nullable=False, default="monthly")
    trial_days: Mapped[int] = mapped_column(nullable=False, default=0)
    grace_days: Mapped[int] = mapped_column(nullable=False, default=7)
    limits_json: Mapped[dict] = mapped_column("limits", JSON, nullable=False, default=dict)
    features_json: Mapped[dict] = mapped_column("features", JSON, nullable=False, default=dict)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class BusinessSubscription(Base):
    __tablename__ = "business_subscriptions"
    __table_args__ = (
        CheckConstraint("status IN ('trialing','active','past_due','expired','cancelled')", name="ck_subscription_status"),
        Index("ix_subscriptions_business_status", "business_id", "status"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False)
    plan_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("subscription_plans.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    current_period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    current_period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    grace_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    auto_renew: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class SubscriptionPayment(Base):
    __tablename__ = "subscription_payments"
    __table_args__ = (
        CheckConstraint("status IN ('pending','paid','failed','refunded')", name="ck_subscription_payment_status"),
        CheckConstraint("amount >= 0", name="ck_subscription_payment_amount"),
        Index("ix_subscription_payments_business_created", "business_id", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False)
    subscription_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("business_subscriptions.id", ondelete="CASCADE"), nullable=False)
    amount: Mapped[object] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    provider: Mapped[str | None] = mapped_column(String(40))
    provider_reference: Mapped[str | None] = mapped_column(String(160))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
