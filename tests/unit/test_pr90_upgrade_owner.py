"""The soak observer must see the committed version in the first upgraded session."""

import json

from backend.runtime.ownership import RuntimeOwnership


def test_upgrade_publishes_matching_owner_without_restarting(tmp_path):
    owner = RuntimeOwnership(tmp_path, version="4.6.0")
    owner.prepare(initial_version="4.5.0")
    owner.acquire()
    try:
        path = tmp_path / "runtime.owner.json"
        original = json.loads(path.read_text(encoding="utf-8"))
        assert original["product_version"] == "4.5.0"
        upgraded = owner.record_completed_upgrade("4.6.0")
        installation = json.loads(owner.identity_path.read_text(encoding="utf-8"))
        current = json.loads(path.read_text(encoding="utf-8"))
        assert current == {**original, "product_version": "4.6.0"}
        assert current["installation_id"] == installation["installation_id"]
        assert current["product_version"] == installation["version"]
        assert owner.lock.acquired and owner.lock.owner_record == current
        assert owner.lock.identity == upgraded
    finally:
        owner.release()
