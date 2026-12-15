"""create initial schema

Revision ID: 4e3061d8cf4e
Revises:
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "4e3061d8cf4e"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # We will populate this using Alembic autogeneration.
    pass


def downgrade() -> None:
    pass