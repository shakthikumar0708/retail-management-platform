"""Add product image URL for catalogue cards."""
from alembic import op
import sqlalchemy as sa

revision = "0007_product_image_url"
down_revision = "0006_master_admin"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {item["name"] for item in sa.inspect(op.get_bind()).get_columns("products")}
    if "image_url" not in columns:
        op.add_column("products", sa.Column("image_url", sa.String(length=500), nullable=True))


def downgrade() -> None:
    columns = {item["name"] for item in sa.inspect(op.get_bind()).get_columns("products")}
    if "image_url" in columns:
        op.drop_column("products", "image_url")
