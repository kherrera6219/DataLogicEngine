"""PersonaProfile.from_dict refuses incomplete records; loaders skip them."""

import json

import pytest

from core.persona.quad.models import PersonaProfile
from core.persona.quad.persona_loader import PersonaLoader


def _record(**overrides):
    record = {
        "persona_id": "p1",
        "axis_number": 8,
        "persona_type": "knowledge",
        "name": "Analyst",
    }
    record.update(overrides)
    return record


def test_complete_record_round_trips():
    profile = PersonaProfile.from_dict(_record())
    assert (profile.axis_number, profile.persona_type, profile.name) == (
        8,
        "knowledge",
        "Analyst",
    )


@pytest.mark.parametrize(
    "overrides",
    [{"axis_number": None}, {"axis_number": "8"}, {"persona_type": None}, {"name": ""}],
)
def test_incomplete_record_is_rejected(overrides):
    with pytest.raises(ValueError):
        PersonaProfile.from_dict(_record(**overrides))


def test_loader_skips_invalid_personas_and_keeps_the_rest(tmp_path):
    path = tmp_path / "personas.json"
    path.write_text(
        json.dumps([_record(), _record(persona_id="p2", name=None)]), encoding="utf-8"
    )
    loader = PersonaLoader(storage_path=str(tmp_path / "missing.json"))

    assert loader.load_from_json(str(path)) == 1
    assert list(loader.personas_by_type["knowledge"]) == ["p1"]
