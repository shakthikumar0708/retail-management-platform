"""Add persistent rotating refresh sessions with branch-bound access context."""
from alembic import op
from app.models import AuthSession


revision = "0004_auth_sessions"
down_revision = "0003_membership_and_change"
branch_labels = None
depends_on = None


def upgrade() -> None:
    AuthSession.__table__.create(bind=op.get_bind(), checkfirst=True)


def downgrade() -> None:
    AuthSession.__table__.drop(bind=op.get_bind(), checkfirst=True)
