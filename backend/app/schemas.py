from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

class BusinessCreate(StrictModel):
    business_name: str = Field(min_length=2, max_length=120)
    first_branch_name: str = Field(default="Main Store", min_length=2, max_length=120)


class RegisterRequest(StrictModel):
    business_name: str = Field(min_length=2, max_length=120)
    owner_full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    mobile: str | None = Field(default=None, min_length=7, max_length=20)
    first_branch_name: str = Field(default="Main Store", min_length=2, max_length=120)
    @field_validator("email")
    @classmethod
    def normalize_email(cls, value): return str(value).strip().lower()
    @field_validator("password")
    @classmethod
    def reject_common_passwords(cls, value: str) -> str:
        if value.lower() in {"password1234", "qwerty123456", "123456789012"}:
            raise ValueError("Choose a less predictable password.")
        return value

class LoginRequest(StrictModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    branch_id: UUID | None = None
    @field_validator("email")
    @classmethod
    def normalize_email(cls, value): return str(value).strip().lower()

class BranchCreate(StrictModel):
    name: str = Field(min_length=2, max_length=120)
    code: str = Field(min_length=2, max_length=20, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str) -> str: return value.upper()

class MemberInviteCreate(StrictModel):
    email: EmailStr
    role: Literal["owner", "admin", "manager", "cashier", "staff"]
    branch_ids: list[UUID] = Field(default_factory=list, max_length=100)
    reports_to_membership_id: UUID | None = None
    @field_validator("email")
    @classmethod
    def normalize_email(cls, value): return str(value).strip().lower()


class MasterBusinessCreate(StrictModel):
    business_name: str = Field(min_length=2, max_length=120)
    first_branch_name: str = Field(default="Main Store", min_length=2, max_length=120)


class MasterInvitationCreate(StrictModel):
    email: EmailStr
    role: Literal["owner", "admin", "manager", "cashier", "staff"]
    branch_ids: list[UUID] = Field(default_factory=list, max_length=100)
    reports_to_membership_id: UUID | None = None
    @field_validator("email")
    @classmethod
    def normalize_email(cls, value): return str(value).strip().lower()


class AcceptInvitationRequest(StrictModel):
    token: str = Field(min_length=32, max_length=256)
    full_name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=12, max_length=128)
    mobile: str | None = Field(default=None, min_length=7, max_length=20)

class MemberStatusUpdate(StrictModel):
    active: bool

class MemberRoleUpdate(StrictModel):
    role: Literal["manager", "cashier", "staff"]
    reports_to_membership_id: UUID

class MemberBranchesUpdate(StrictModel):
    branch_ids: list[UUID] = Field(min_length=1, max_length=100)

class ProductCreate(StrictModel):
    sku: str = Field(min_length=1, max_length=64)
    barcode: str | None = Field(default=None, max_length=128)
    name: str = Field(min_length=1, max_length=160)
    category: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=2000)
    image_url: str | None = Field(default=None, max_length=500)
    unit_price: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    tax_rate: Decimal = Field(default=Decimal("0"), ge=0, le=100, max_digits=6, decimal_places=3)
    @field_validator("sku")
    @classmethod
    def normalize_sku(cls, value: str) -> str: return value.upper()

class ProductUpdate(StrictModel):
    sku: str | None = Field(default=None, min_length=1, max_length=64)
    barcode: str | None = Field(default=None, max_length=128)
    name: str | None = Field(default=None, min_length=1, max_length=160)
    category: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=2000)
    image_url: str | None = Field(default=None, max_length=500)
    unit_price: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    tax_rate: Decimal | None = Field(default=None, ge=0, le=100, max_digits=6, decimal_places=3)
    active: bool | None = None
    @field_validator("sku")
    @classmethod
    def normalize_sku(cls, value: str | None) -> str | None: return value.upper() if value is not None else None

class InventoryUpsert(StrictModel):
    branch_id: UUID
    product_id: UUID
    quantity: Decimal = Field(ge=0, max_digits=14, decimal_places=3)
    reorder_level: Decimal = Field(default=Decimal("0"), ge=0, max_digits=14, decimal_places=3)


class SaleItemInput(StrictModel):
    product_id: UUID
    quantity: Decimal = Field(gt=0, max_digits=14, decimal_places=3)

    @field_validator("quantity")
    @classmethod
    def quantity_must_be_whole_units(cls, value: Decimal) -> Decimal:
        if value != value.to_integral_value():
            raise ValueError("POS product quantity must be a whole number.")
        return value


class SalePaymentInput(StrictModel):
    method: Literal["cash", "upi", "card"]
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    reference: str | None = Field(default=None, max_length=120)

    @field_validator("amount")
    @classmethod
    def payment_amount_must_be_whole_rupees(cls, value: Decimal) -> Decimal:
        if value != value.to_integral_value():
            raise ValueError("POS payment amounts must be whole rupees; paise are not accepted.")
        return value





class CustomerCreate(StrictModel):
    full_name: str = Field(min_length=2, max_length=120)
    mobile: str = Field(min_length=7, max_length=20)


class SaleCreate(StrictModel):
    branch_id: UUID
    idempotency_key: UUID
    items: list[SaleItemInput] = Field(min_length=1, max_length=100)
    payments: list[SalePaymentInput] = Field(min_length=1, max_length=3)
    customer_name: str | None = Field(default=None, min_length=2, max_length=120)
    customer_mobile: str | None = Field(default=None, min_length=7, max_length=20)
    membership_card_code: str | None = Field(default=None, min_length=8, max_length=24, pattern=r"^[A-Za-z0-9-]+$")
    redeem_points: int = Field(default=0, ge=0, le=1000000)


class SubscriptionPlanCreate(StrictModel):
    code: str = Field(min_length=2, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=1000)
    price_amount: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    billing_interval: Literal["monthly", "quarterly", "yearly"] = "monthly"
    trial_days: int = Field(default=0, ge=0, le=90)
    grace_days: int = Field(default=7, ge=0, le=30)
    limits: dict = Field(default_factory=dict)
    features: dict = Field(default_factory=dict)


class BusinessSubscriptionAssign(StrictModel):
    plan_id: UUID
    starts_at: datetime | None = None
    auto_renew: bool = False


class PlatformAdminCreate(StrictModel):
    email: EmailStr
    @field_validator("email")
    @classmethod
    def normalize_email(cls, value): return str(value).strip().lower()


class PlatformAdminStatusUpdate(StrictModel):
    active: bool
