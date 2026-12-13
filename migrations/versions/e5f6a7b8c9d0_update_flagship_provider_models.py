"""Advance saved provider selections to the December 2026 flagship models.

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-12-13

OpenAI gpt-6-sol becomes gpt-6.3-astra and Google gemini-3.8-flash becomes
gemini-4-carbon. Only rows holding exactly those retired defaults change;
owner-pinned models are left alone, and the downgrade restores the old ids.
"""

import sqlalchemy as sa
from alembic import op


revision = "e5f6a7b8c9d0"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None


def _replace_model(old_model: str, new_model: str, provider_type: str) -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "UPDATE llm_providers SET model_id = :new_model "
            "WHERE lower(provider_type) = :provider_type AND model_id = :old_model"
        ),
        {
            "new_model": new_model,
            "provider_type": provider_type,
            "old_model": old_model,
        },
    )
    bind.execute(
        sa.text(
            "UPDATE user_ai_preferences SET preferred_model = :new_model "
            "WHERE lower(preferred_provider) = :provider_type AND preferred_model = :old_model"
        ),
        {
            "new_model": new_model,
            "provider_type": provider_type,
            "old_model": old_model,
        },
    )


def upgrade() -> None:
    _replace_model("gpt-6-sol", "gpt-6.3-astra", "openai")
    _replace_model("gemini-3.8-flash", "gemini-4-carbon", "google")


def downgrade() -> None:
    _replace_model("gpt-6.3-astra", "gpt-6-sol", "openai")
    _replace_model("gemini-4-carbon", "gemini-3.8-flash", "google")
