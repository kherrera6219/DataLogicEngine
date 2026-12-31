"""SEC-08. Inspect temporary and export roots after synthetic portable recovery."""

import json
from pathlib import Path
import tempfile

import pytest

from backend.storage.coordinated_backup import CoordinatedBackupError
from tests.storage.test_coordinated_backup_restore import RECOVERY_SECRET, _coordinator


def _check_residue(root, archive, markers, *, restored_files=()):
    # Read the disposable tree directly. A filename-only scan would miss an
    # extra staging copy or a cleartext marker under an unexpected extension.
    files = {path for path in root.rglob("*") if path.is_file()}
    assert files == {archive, *restored_files}
    for path in files:
        contents = path.read_bytes()
        assert RECOVERY_SECRET.encode() not in contents
        if path == archive:
            assert all(marker.encode() not in contents for marker in markers)


@pytest.mark.parametrize(
    "reject", [False, True], ids=["clean-restore", "reject-before-activation"]
)
def test_recovery_leaves_no_extra_plaintext_after_cleanup(
    tmp_path, monkeypatch, reject
):
    # Inspection uses the process temp directory, export and restore use
    # separate staging roots beside their respective destinations.
    inspect = tmp_path / "inspection"
    inspect.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(inspect))
    source = _coordinator()
    expected = {}
    markers = []
    for name, adapter in source.adapters.items():
        marker = f"private-{name}-corpus-8f9af83a"
        markers.append(marker)
        adapter.records["synthetic"] = marker
        expected[name] = dict(adapter.records)

    receipt = source.create_backup(
        tmp_path / "exports", recovery_secret=RECOVERY_SECRET
    )
    assert receipt["encrypted"] and receipt["integrity_verified"]
    archive = Path(receipt["artifact_path"])
    _check_residue(tmp_path, archive, markers)

    # Re-open in a distinct coordinator with no access to the source records.
    recovery = _coordinator()
    target = tmp_path / "recovery" / "active"
    if reject:

        def reject_corpus(isolated, _manifest):
            # Refuse after all six stores have materialized, before activation.
            for name, records in expected.items():
                data = (isolated / name / "records.json").read_text(encoding="utf-8")
                assert json.loads(data) == records
            return {"status": "fail"}

        recovery.cross_store_verifier = reject_corpus
        with pytest.raises(
            CoordinatedBackupError, match="backup_cross_store_verification_failed"
        ):
            recovery.restore_to_clean_root(
                archive, target, recovery_secret=RECOVERY_SECRET
            )
        assert not target.exists()
        _check_residue(tmp_path, archive, markers)
        return

    restored = recovery.restore_to_clean_root(
        archive, target, recovery_secret=RECOVERY_SECRET
    )
    assert restored["status"] == "restored"
    assert restored["backup_id"] == receipt["backup_id"]
    assert len(restored["component_checks"]) == len(expected) == 6
    restored_files = set()
    for name, records in expected.items():
        path = target / name / "records.json"
        assert json.loads(path.read_text(encoding="utf-8")) == records
        restored_files.add(path)
    _check_residue(tmp_path, archive, markers, restored_files=restored_files)
