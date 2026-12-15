"""Add transactional POS sales, immutable invoice items and payment tender records."""
from alembic import op
from app.db import Base
from app import models  # noqa: F401

revision = "0002_sales_pos"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Safe on new installations where the updated initial metadata already
    # created these tables; existing installations receive the missing tables.
    Base.metadata.create_all(
        bind=op.get_bind(),
        tables=[models.Sale.__table__, models.SaleItem.__table__, models.SalePayment.__table__],
    )


def downgrade() -> None:
    Base.metadata.drop_all(
        bind=op.get_bind(),
        tables=[models.SalePayment.__table__, models.SaleItem.__table__, models.Sale.__table__],
    )
