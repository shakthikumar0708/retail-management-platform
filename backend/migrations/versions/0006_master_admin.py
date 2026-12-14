"""Add platform admin accounts and business admin roles.

The initial migration builds metadata from the current models on a clean database.
This migration therefore checks for existing tables/columns/constraints so it also
upgrades databases that were created before the Master Admin models existed.
"""
from alembic import op
import sqlalchemy as sa

revision = "0006_master_admin"
down_revision = "0005_customer_identity_roundoff"
branch_labels = None
depends_on = None


def _checks(table_name: str) -> dict[str, str]:
    return {
        item.get("name"): item.get("sqltext", "")
        for item in sa.inspect(op.get_bind()).get_check_constraints(table_name)
    }


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "platform_admins" not in tables:
        op.create_table(
            "platform_admins",
            sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )

    membership_columns = {item["name"] for item in sa.inspect(bind).get_columns("business_memberships")}
    if "reports_to_membership_id" not in membership_columns:
        op.add_column(
            "business_memberships",
            sa.Column("reports_to_membership_id", sa.Uuid(), sa.ForeignKey("business_memberships.id"), nullable=True),
        )

    invitation_columns = {item["name"] for item in sa.inspect(bind).get_columns("member_invitations")}
    if "reports_to_membership_id" not in invitation_columns:
        op.add_column(
            "member_invitations",
            sa.Column("reports_to_membership_id", sa.Uuid(), sa.ForeignKey("business_memberships.id"), nullable=True),
        )

    membership_check = _checks("business_memberships").get("ck_membership_role", "")
    if membership_check and "'admin'" not in membership_check:
        with op.batch_alter_table("business_memberships") as batch:
            batch.drop_constraint("ck_membership_role", type_="check")
            batch.create_check_constraint(
                "ck_membership_role",
                "role IN ('owner','admin','manager','cashier','staff')",
            )

    invitation_check = _checks("member_invitations").get("ck_invitation_role", "")
    if invitation_check and "'admin'" not in invitation_check:
        with op.batch_alter_table("member_invitations") as batch:
            batch.drop_constraint("ck_invitation_role", type_="check")
            batch.create_check_constraint(
                "ck_invitation_role",
                "role IN ('owner','admin','manager','cashier','staff')",
            )


def downgrade() -> None:
    bind = op.get_bind()
    membership_check = _checks("business_memberships").get("ck_membership_role", "")
    if membership_check and "'admin'" in membership_check:
        with op.batch_alter_table("business_memberships") as batch:
            batch.drop_constraint("ck_membership_role", type_="check")
            batch.create_check_constraint("ck_membership_role", "role IN ('owner','manager','cashier','staff')")

    invitation_check = _checks("member_invitations").get("ck_invitation_role", "")
    if invitation_check and "'admin'" in invitation_check:
        with op.batch_alter_table("member_invitations") as batch:
            batch.drop_constraint("ck_invitation_role", type_="check")
            batch.create_check_constraint("ck_invitation_role", "role IN ('manager','cashier')")

    for table_name in ("member_invitations", "business_memberships"):
        columns = {item["name"] for item in sa.inspect(bind).get_columns(table_name)}
        if "reports_to_membership_id" in columns:
            op.drop_column(table_name, "reports_to_membership_id")

    if "platform_admins" in sa.inspect(bind).get_table_names():
        op.drop_table("platform_admins")
