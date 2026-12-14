"""Normalize customer mobile identity, preserve merged card aliases and add whole-rupee round-off."""
from collections import defaultdict
import re
import uuid

from alembic import op
import sqlalchemy as sa
from app import models  # noqa: F401

revision = "0005_customer_identity_roundoff"
down_revision = "0004_auth_sessions"
branch_labels = None
depends_on = None


def normalize_mobile(value: str) -> str:
    digits = re.sub(r"\D", "", value or "")
    # Normalize common Indian local/international formats to the same 10-digit number.
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    customer_columns = {column["name"] for column in inspector.get_columns("customers")}
    if "mobile_normalized" not in customer_columns:
        op.add_column("customers", sa.Column("mobile_normalized", sa.String(length=20), nullable=True))

    sale_columns = {column["name"] for column in inspector.get_columns("sales")}
    if "round_off_amount" not in sale_columns:
        op.add_column(
            "sales",
            sa.Column("round_off_amount", sa.Numeric(14, 2), nullable=False, server_default="0"),
        )

    # Keep every previously issued physical card working after duplicate member records
    # are consolidated into one customer. Alias codes point to the canonical customer.
    models.CustomerCardAlias.__table__.create(bind=bind, checkfirst=True)

    rows = bind.execute(sa.text(
        "SELECT id, business_id, card_code, mobile, points_balance "
        "FROM customers ORDER BY created_at, id"
    )).mappings().all()

    groups = defaultdict(list)
    for row in rows:
        normalized = normalize_mobile(row["mobile"])
        if not normalized:
            normalized = str(row["mobile"]).strip()
        bind.execute(
            sa.text("UPDATE customers SET mobile_normalized = :mobile WHERE id = :id"),
            {"mobile": normalized, "id": row["id"]},
        )
        groups[(str(row["business_id"]), normalized)].append(row)

    alias_table = models.CustomerCardAlias.__table__
    for (_, normalized), members in groups.items():
        if len(members) <= 1:
            continue
        canonical = members[0]
        canonical_id = canonical["id"]
        total_points = sum(int(member["points_balance"] or 0) for member in members)
        for duplicate in members[1:]:
            bind.execute(
                sa.text(
                    "UPDATE customer_points_ledger SET customer_id = :canonical "
                    "WHERE customer_id = :duplicate AND business_id = :business"
                ),
                {
                    "canonical": canonical_id,
                    "duplicate": duplicate["id"],
                    "business": canonical["business_id"],
                },
            )
            bind.execute(
                sa.text(
                    "UPDATE sales SET customer_id = :canonical "
                    "WHERE customer_id = :duplicate AND business_id = :business"
                ),
                {
                    "canonical": canonical_id,
                    "duplicate": duplicate["id"],
                    "business": canonical["business_id"],
                },
            )
            bind.execute(alias_table.insert().values(
                business_id=uuid.UUID(str(canonical["business_id"])),
                card_code=duplicate["card_code"],
                customer_id=uuid.UUID(str(canonical_id)),
            ))
            bind.execute(
                sa.text("DELETE FROM customers WHERE id = :id"),
                {"id": duplicate["id"]},
            )

        bind.execute(
            sa.text("UPDATE customers SET points_balance = :points WHERE id = :id"),
            {"points": total_points, "id": canonical_id},
        )

    # All existing rows are populated; keep the column nullable at the database
    # level for SQLite migration compatibility. The application always supplies it.
    inspector = sa.inspect(bind)
    index_names = {item["name"] for item in inspector.get_indexes("customers")}
    constraint_names = {item.get("name") for item in inspector.get_unique_constraints("customers")}
    if (
        "uq_customer_business_mobile_normalized" not in index_names
        and "uq_customer_business_mobile_normalized" not in constraint_names
    ):
        op.create_index(
            "uq_customer_business_mobile_normalized",
            "customers",
            ["business_id", "mobile_normalized"],
            unique=True,
        )


def downgrade() -> None:
    op.drop_index("uq_customer_business_mobile_normalized", table_name="customers")
    op.drop_column("customers", "mobile_normalized")
    op.drop_column("sales", "round_off_amount")
    models.CustomerCardAlias.__table__.drop(bind=op.get_bind(), checkfirst=True)
