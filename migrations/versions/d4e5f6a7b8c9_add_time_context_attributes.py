"""Add an attributes JSON column to ukg_time_contexts

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-12

Axis 13 stores a time context's type, granularity, recurrence, parent and
free-form tags in this column. The column is nullable and new, so the
upgrade loses nothing; the downgrade drops only this column.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "d4e5f6a7b8c9"
down_revision = "c3d4e5f6a7b8"
branch_labels = None
depends_on = None


def _column_exists(inspector, table, col):
    return any(c["name"] == col for c in inspector.get_columns(table))


def upgrade():
    inspector = inspect(op.get_bind())
    with op.batch_alter_table("ukg_time_contexts") as batch_op:
        if not _column_exists(inspector, "ukg_time_contexts", "attributes"):
            batch_op.add_column(sa.Column("attributes", sa.JSON(), nullable=True))


def downgrade():
    inspector = inspect(op.get_bind())
    with op.batch_alter_table("ukg_time_contexts") as batch_op:
        if _column_exists(inspector, "ukg_time_contexts", "attributes"):
            batch_op.drop_column("attributes")
