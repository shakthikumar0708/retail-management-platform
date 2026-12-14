"""Add platform admin accounts and business admin roles."""
from alembic import op
import sqlalchemy as sa

revision = "0006_master_admin"
down_revision = "0005_customer_identity_roundoff"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "platform_admins",
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.add_column("business_memberships", sa.Column("reports_to_membership_id", sa.Uuid(), sa.ForeignKey("business_memberships.id"), nullable=True))
    op.add_column("member_invitations", sa.Column("reports_to_membership_id", sa.Uuid(), sa.ForeignKey("business_memberships.id"), nullable=True))
    with op.batch_alter_table("business_memberships") as batch:
        batch.drop_constraint("ck_membership_role", type_="check")
        batch.create_check_constraint(
            "ck_membership_role",
            "role IN ('owner','admin','manager','cashier','staff')",
        )
    with op.batch_alter_table("member_invitations") as batch:
        batch.drop_constraint("ck_invitation_role", type_="check")
        batch.create_check_constraint(
            "ck_invitation_role",
            "role IN ('owner','admin','manager','cashier','staff')",
        )


def downgrade() -> None:
    with op.batch_alter_table("member_invitations") as batch:
        batch.drop_constraint("ck_invitation_role", type_="check")
        batch.create_check_constraint("ck_invitation_role", "role IN ('manager','cashier')")
    with op.batch_alter_table("business_memberships") as batch:
        batch.drop_constraint("ck_membership_role", type_="check")
        batch.create_check_constraint("ck_membership_role", "role IN ('owner','manager','cashier','staff')")
    op.drop_column("member_invitations", "reports_to_membership_id")
    op.drop_column("business_memberships", "reports_to_membership_id")
    op.drop_table("platform_admins")
