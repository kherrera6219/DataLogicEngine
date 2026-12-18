"""Store each trace stage's design layer (L1-L10) instead of its position.

Revision ID: c7d8e9f0a1b2
Revises: a0b1c2d3e4f5
Create Date: 2026-12-17

Trace persistence wrote ``layer_index = position + 1``, so the trace viewer
labeled stages L1-L14 by order and put each layer's description on the wrong
stage. Stage names carry the real layer (``layer_<n>_<name>``); every other
stage (admission, routing, provider execution, persistence) has no layer.
``step_index`` keeps the run order, which readers now sort by. The upgrade only
rewrites a derived label; the downgrade restores the position numbering from
``step_index``.
"""

import sqlalchemy as sa
from alembic import op


revision = "c7d8e9f0a1b2"
down_revision = "a0b1c2d3e4f5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "UPDATE trace_stages SET layer_index = NULL WHERE name NOT LIKE 'layer%'"
        )
    )
    # Ascending order matters: in LIKE, "_" matches any character, so
    # 'layer_1_%' also matches layer_10_* rows, which the final pass fixes.
    for layer in range(1, 11):
        bind.execute(
            sa.text(
                "UPDATE trace_stages SET layer_index = :layer WHERE name LIKE :pattern"
            ),
            {"layer": layer, "pattern": f"layer_{layer}_%"},
        )


def downgrade() -> None:
    op.get_bind().execute(sa.text("UPDATE trace_stages SET layer_index = step_index"))
