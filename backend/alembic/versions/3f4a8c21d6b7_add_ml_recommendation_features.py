"""add data fields required by ML recommendation features

Revision ID: 3f4a8c21d6b7
Revises: 8d21a6c45f90
Create Date: 2026-12-07 19:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "3f4a8c21d6b7"
down_revision: Union[str, Sequence[str], None] = "8d21a6c45f90"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("cust_segment", sa.String(length=50), nullable=True),
    )
    op.add_column(
        "tours",
        sa.Column("tour_type", sa.String(length=50), nullable=True),
    )
    op.add_column(
        "bookings",
        sa.Column("satisfaction", sa.Float(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("bookings", "satisfaction")
    op.drop_column("tours", "tour_type")
    op.drop_column("users", "cust_segment")
