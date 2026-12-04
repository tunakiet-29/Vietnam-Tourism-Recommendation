"""add persistent recommendation method setting

Revision ID: 8d21a6c45f90
Revises: c3f0a4d2e7b1
Create Date: 2026-12-04 10:08:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "8d21a6c45f90"
down_revision: Union[str, Sequence[str], None] = "c3f0a4d2e7b1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "recommendation_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "method",
            sa.String(length=30),
            nullable=False,
            server_default="euclidean",
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )


def downgrade() -> None:
    op.drop_table("recommendation_settings")
