"""Raise saved provider timeouts from the retired 30s default to 120s.

Revision ID: a0b1c2d3e4f5
Revises: e5f6a7b8c9d0
Create Date: 2026-12-16

A 30s per-call budget is shorter than a normal reasoning turn on the current
flagship models. Gemini receives the budget as X-Server-Timeout and answers
504 Gateway Timeout when it expires, so governed chats failed on any prompt
that took longer than 30s. The timeout is not exposed in the desktop UI, so
rows still holding exactly 30 (or no value) carry the retired default and
move to 120; any other owner-set value is left alone.
"""

import sqlalchemy as sa
from alembic import op


revision = "a0b1c2d3e4f5"
down_revision = "e5f6a7b8c9d0"
branch_labels = None
depends_on = None

_OLD_DEFAULT = 30
_NEW_DEFAULT = 120


def upgrade() -> None:
    op.get_bind().execute(
        sa.text(
            "UPDATE llm_providers SET timeout_seconds = :new "
            "WHERE timeout_seconds = :old OR timeout_seconds IS NULL"
        ),
        {"new": _NEW_DEFAULT, "old": _OLD_DEFAULT},
    )


def downgrade() -> None:
    op.get_bind().execute(
        sa.text(
            "UPDATE llm_providers SET timeout_seconds = :old "
            "WHERE timeout_seconds = :new"
        ),
        {"new": _NEW_DEFAULT, "old": _OLD_DEFAULT},
    )
