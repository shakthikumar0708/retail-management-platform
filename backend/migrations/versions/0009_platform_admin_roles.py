"""Distinguish Super Platform Master from Platform Master."""
from alembic import op
import sqlalchemy as sa

revision = "0009_platform_admin_roles"
down_revision = "0008_subscriptions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {item["name"] for item in sa.inspect(bind).get_columns("platform_admins")}
    if "role" not in columns:
        op.add_column("platform_admins", sa.Column("role", sa.String(length=24), nullable=False, server_default="platform_admin"))
    if "created_by_user_id" not in columns:
        op.add_column("platform_admins", sa.Column("created_by_user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=True))
    checks = {item.get("name") for item in sa.inspect(bind).get_check_constraints("platform_admins")}
    if "ck_platform_admin_role" not in checks:
        with op.batch_alter_table("platform_admins") as batch:
            batch.create_check_constraint("ck_platform_admin_role", "role IN ('super_admin','platform_admin')")


def downgrade() -> None:
    with op.batch_alter_table("platform_admins") as batch:
        batch.drop_constraint("ck_platform_admin_role", type_="check")
        batch.drop_column("created_by_user_id")
        batch.drop_column("role")
