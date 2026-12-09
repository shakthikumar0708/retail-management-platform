"""\u007bmessage}

Revision ID: \u007bup_revision}
Revises: \u007bdown_revision | comma,n}
Create Date: \u007bcreate_date}
"""
from alembic import op
import sqlalchemy as sa
\u007bimports if imports else ""}

revision = \u007brepr(up_revision)}
down_revision = \u007brepr(down_revision)}
branch_labels = \u007brepr(branch_labels)}
depends_on = \u007brepr(depends_on)}

def upgrade() -> None:
    \u007bupgrades if upgrades else "pass"}

def downgrade() -> None:
    \u007bdowngrades if downgrades else "pass"}