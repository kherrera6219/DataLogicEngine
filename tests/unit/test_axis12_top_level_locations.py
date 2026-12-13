"""Axis 12 lists the locations that have no parent as top-level roots."""

import uuid

from core.axes.axis12_location import LocationAxis
from extensions import db
from models import Location


def test_top_level_hierarchy_returns_parentless_locations(app):
    with app.app_context():
        root = Location(uid=f"loc-{uuid.uuid4()}", name="Country")
        db.session.add(root)
        db.session.flush()
        child = Location(
            uid=f"loc-{uuid.uuid4()}", name="City", parent_location_id=root.id
        )
        db.session.add(child)
        db.session.commit()

        result = LocationAxis().get_location_hierarchy()

    assert result["success"] is True
    names = [item["name"] for item in result["hierarchies"]]
    assert "Country" in names
    assert "City" not in names
