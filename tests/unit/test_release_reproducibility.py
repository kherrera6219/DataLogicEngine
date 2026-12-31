import json

import pytest

from scripts.compare_release_content_inventories import compare_inventories
from scripts.compare_release_content_inventories import main as compare_files
from scripts.generate_release_content_inventory import main as generate_inventory


def _inventory(digest):
    return {
        "inventories": [
            {"label": "backend", "normalized_sha256": digest, "file_count": 10}
        ]
    }


def test_identical_normalized_inventories_pass():
    result = compare_inventories(_inventory("a" * 64), _inventory("a" * 64))

    assert result["status"] == "pass"


def test_payload_drift_fails_reproducibility_gate():
    result = compare_inventories(_inventory("a" * 64), _inventory("b" * 64))

    assert result["status"] == "fail"


def _generate(root, portable):
    root.mkdir()
    (root / "installer.bin").write_bytes(b"installer")
    (root / "backend").mkdir()
    (root / "backend" / "engine.bin").write_bytes(b"backend")
    if portable is not None:
        (root / "portable").mkdir()
        if portable:
            (root / "portable" / "client.bin").write_bytes(portable)
    output = root / "inventory.json"
    code = generate_inventory(
        [
            "--installer",
            str(root / "installer.bin"),
            "--backend-root",
            str(root / "backend"),
            "--portable-root",
            str(root / "portable"),
            "--output",
            str(output),
        ]
    )
    assert code == (1 if portable is None else 0)
    return output


@pytest.mark.parametrize(
    ("left", "right", "expected"),
    [
        (None, None, "fail"),
        (None, b"client", "fail"),
        (b"", b"", "fail"),
        (b"client", b"change", "fail"),
        (b"client", b"client", "pass"),
    ],
    ids=["both-missing", "one-missing", "empty-trees", "content-drift", "complete"],
)
def test_generated_inventory_cli(tmp_path, left, right, expected):
    first = _generate(tmp_path / "first", left)
    second = _generate(tmp_path / "second", right)
    report = tmp_path / "comparison.json"

    code = compare_files([str(first), str(second), "--output", str(report)])

    assert code == (0 if expected == "pass" else 1)
    result = json.loads(report.read_text(encoding="utf-8"))
    assert result["schema_version"] == "dle.release-reproducibility-comparison.v1"
    assert result["status"] == expected
    matches = {row["label"]: row["matched"] for row in result["comparisons"]}
    assert matches.keys() == {"installer", "backend", "portable"}
    assert matches["portable"] is (expected == "pass")


@pytest.fixture
def manifest(tmp_path):
    return json.loads(
        _generate(tmp_path / "build", b"client").read_text(encoding="utf-8")
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "fail"},
        {"missing": ["portable"]},
        {"schema_version": "unknown"},
        {"inventories": []},
        {"inventories": [None]},
    ],
)
def test_matching_invalid_manifests_fail(manifest, changes):
    manifest.update(changes)
    assert compare_inventories(manifest, manifest)["status"] == "fail"


def test_valid_reordered_and_reused_rows_still_match(manifest):
    other = {**manifest, "inventories": list(reversed(manifest["inventories"]))}
    other["inventories"][0] = {
        **other["inventories"][0],
        "reused_from_prior_signed_payload_inventory": True,
    }
    assert compare_inventories(manifest, other)["status"] == "pass"


def test_matching_omissions_and_duplicate_labels_fail(manifest):
    rows = manifest["inventories"]
    removed = rows.pop()
    assert compare_inventories(manifest, manifest)["status"] == "fail"
    rows.extend([removed, removed])
    assert compare_inventories(manifest, manifest)["status"] == "fail"


@pytest.mark.parametrize(
    "changes",
    [
        {"label": ""},
        {"label": "unexpected"},
        {"present": False},
        {"files": []},
        {"file_count": 2},
        {"size_bytes": 0},
        {"normalized_sha256": "a" * 64},
    ],
)
def test_inconsistent_generated_rows_fail(manifest, changes):
    manifest["inventories"][0].update(changes)
    assert compare_inventories(manifest, manifest)["status"] == "fail"


def test_file_drift_behind_unchanged_summary_fails(manifest):
    manifest["inventories"][0]["files"][0]["sha256"] = "a" * 64
    assert compare_inventories(manifest, manifest)["status"] == "fail"


@pytest.mark.parametrize(
    "changes",
    [
        {"file_count": 0},
        {"file_count": -1},
        {"file_count": True},
        {"file_count": "1"},
        {"normalized_sha256": None},
        {"normalized_sha256": "a" * 63},
        {"normalized_sha256": "x" * 64},
        {"present": False},
    ],
)
def test_matching_invalid_compact_summaries_fail(changes):
    manifest = _inventory("a" * 64)
    manifest["inventories"][0].update(changes)
    assert compare_inventories(manifest, manifest)["status"] == "fail"
