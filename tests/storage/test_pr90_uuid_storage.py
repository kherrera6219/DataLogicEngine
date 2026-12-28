"""PR90. Preserve UUID identity through a fresh ORM session and a foreign key."""

from uuid import UUID

from sqlalchemy import Uuid, select, text
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import aliased

from extensions import db
from models import ExternalAPIKey
from tests.conftest import create_test_user


def test_numeric_key_ids_and_rotation_links_remain_distinct(app):
    owner = create_test_user(password=None)
    # These valid v4 IDs coerce to infinity or the same rounded number on
    # a SQLite column with numeric affinity.
    identifiers = [
        UUID("12345678-9012-4123-8123-4567890e1234"),
        UUID("12345678-9012-4123-8123-4567890e1235"),
        UUID("12345678-9012-4123-8123-456789012345"),
        UUID("12345678-9012-4123-8123-456789012346"),
    ]
    for i, key in enumerate(identifiers):
        db.session.add(
            ExternalAPIKey(
                id=key,
                user_id=owner,
                name=f"rotation-{i}",
                key_prefix=f"test-{i}",
                key_hash=f"fixture-{i}",
                rotated_from_id=identifiers[i - 1] if i else None,
            )
        )
        db.session.flush()
    db.session.commit()
    db.session.remove()

    for key in identifiers:
        assert db.session.get(ExternalAPIKey, key).id == key
    previous = aliased(ExternalAPIKey)
    links = db.session.execute(
        select(ExternalAPIKey.id, previous.id)
        .join(previous, previous.id == ExternalAPIKey.rotated_from_id)
        .where(ExternalAPIKey.user_id == owner)
        .order_by(ExternalAPIKey.name)
    ).all()
    assert links == list(zip(identifiers[1:], identifiers[:-1], strict=True))
    if db.engine.dialect.name == "sqlite":
        raw = db.session.execute(
            text(
                "SELECT typeof(id), id FROM external_api_keys "
                "WHERE user_id = :owner ORDER BY name"
            ),
            {"owner": owner},
        ).all()
        assert raw == [("text", key.hex) for key in identifiers]


def test_new_orm_uuid_columns_compile_for_both_dialects():
    columns = [
        column
        for table in db.metadata.tables.values()
        for column in table.columns
        if isinstance(column.type, Uuid)
    ]
    assert any(column is ExternalAPIKey.__table__.c.id for column in columns)
    for column in columns:
        assert column.type.compile(dialect=postgresql.dialect()) == "UUID", column
        assert column.type.compile(dialect=sqlite.dialect()) == "CHAR(32)", column
