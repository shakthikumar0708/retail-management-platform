"""Add subscription plans, business subscriptions and payment history."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0008_subscriptions"
down_revision = "0007_product_image_url"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "subscription_plans",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.String(1000)),
        sa.Column("price_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="INR"),
        sa.Column("billing_interval", sa.String(16), nullable=False, server_default="monthly"),
        sa.Column("trial_days", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("grace_days", sa.Integer(), nullable=False, server_default="7"),
        sa.Column("limits", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("features", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("code", name="uq_subscription_plan_code"),
        sa.CheckConstraint("billing_interval IN ('monthly','quarterly','yearly')", name="ck_plan_interval"),
        sa.CheckConstraint("price_amount >= 0", name="ck_plan_price_nonnegative"),
    )
    op.create_table(
        "business_subscriptions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("business_id", sa.Uuid(), sa.ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plan_id", sa.Uuid(), sa.ForeignKey("subscription_plans.id"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("current_period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("current_period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("grace_ends_at", sa.DateTime(timezone=True)),
        sa.Column("auto_renew", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('trialing','active','past_due','expired','cancelled')", name="ck_subscription_status"),
    )
    op.create_index("ix_subscriptions_business_status", "business_subscriptions", ["business_id", "status"])
    op.create_table(
        "subscription_payments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("business_id", sa.Uuid(), sa.ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False),
        sa.Column("subscription_id", sa.Uuid(), sa.ForeignKey("business_subscriptions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="INR"),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("provider", sa.String(40)),
        sa.Column("provider_reference", sa.String(160)),
        sa.Column("paid_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('pending','paid','failed','refunded')", name="ck_subscription_payment_status"),
        sa.CheckConstraint("amount >= 0", name="ck_subscription_payment_amount"),
    )
    op.create_index("ix_subscription_payments_business_created", "subscription_payments", ["business_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_subscription_payments_business_created", table_name="subscription_payments")
    op.drop_table("subscription_payments")
    op.drop_index("ix_subscriptions_business_status", table_name="business_subscriptions")
    op.drop_table("business_subscriptions")
    op.drop_table("subscription_plans")
