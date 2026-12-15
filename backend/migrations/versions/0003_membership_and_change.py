"""Add customer membership cards, loyalty points and cash change fields."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from app import models  # noqa: F401

revision = "0003_membership_and_change"
down_revision = "0002_sales_pos"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()

    # Create the member directory and ledger before adding the optional sale FK.
    models.Customer.__table__.create(bind=bind, checkfirst=True)
    models.CustomerPointsLedger.__table__.create(bind=bind, checkfirst=True)

    inspector = inspect(bind)
    sale_columns = {column["name"] for column in inspector.get_columns("sales")}
    sale_additions = [
        sa.Column("customer_id", sa.Uuid(), sa.ForeignKey("customers.id"), nullable=True),
        sa.Column("membership_card_code", sa.String(length=24), nullable=True),
        sa.Column("discount_amount", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("loyalty_points_redeemed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("loyalty_points_earned", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("amount_received", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("change_due", sa.Numeric(14, 2), nullable=False, server_default="0"),
    ]
    for column in sale_additions:
        if column.name not in sale_columns:
            op.add_column("sales", column)

    payment_columns = {column["name"] for column in inspector.get_columns("sale_payments")}
    if "tendered_amount" not in payment_columns:
        op.add_column(
            "sale_payments",
            sa.Column("tendered_amount", sa.Numeric(14, 2), nullable=False, server_default="0"),
        )

    # Preserve existing historical sales as exact-payment transactions.
    op.execute("UPDATE sales SET amount_received = grand_total WHERE amount_received = 0")
    op.execute("UPDATE sale_payments SET tendered_amount = amount WHERE tendered_amount = 0")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    payment_columns = {column["name"] for column in inspector.get_columns("sale_payments")}
    if "tendered_amount" in payment_columns:
        op.drop_column("sale_payments", "tendered_amount")

    sale_columns = {column["name"] for column in inspector.get_columns("sales")}
    for name in [
        "change_due", "amount_received", "loyalty_points_earned",
        "loyalty_points_redeemed", "discount_amount", "membership_card_code", "customer_id",
    ]:
        if name in sale_columns:
            op.drop_column("sales", name)

    models.CustomerPointsLedger.__table__.drop(bind=bind, checkfirst=True)
    models.Customer.__table__.drop(bind=bind, checkfirst=True)
