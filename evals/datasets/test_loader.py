"""Use temporary schema fixtures only. Never load a user's evaluation data."""

from hashlib import sha256
import json

import pytest

from .__main__ import main
from .loader import DatasetError, load_dataset, manifest, verify_manifest
from .test_record import synthetic_record


def _write(tmp_path, *rows):
    file = tmp_path / "input.jsonl"
    file.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return file


def _pair():
    first, second = synthetic_record(), synthetic_record()
    second.update(id="fixture-002", input="[another fixture]", split="development")
    text = "[separate passage]"
    second["sources"][0].update(
        family="other", text=text, sha256=sha256(text.encode()).hexdigest()
    )
    return first, second


def test_private_snapshot_only_reports_aggregates(tmp_path, capsys):
    rows = _pair()
    path = _write(tmp_path, *rows)
    target = tmp_path / "index.json"
    assert load_dataset(path) == list(rows)
    assert main([str(path), "--snapshot", str(target)]) == 0
    assert main([str(path), "--verify", str(target)]) == 0
    payload = verify_manifest(path, target)
    assert payload["total"] == 2
    assert payload["counts"]["development"]["ordinary"] == 1
    assert payload["counts"]["held_out"]["ordinary"] == 1
    assert payload["counts"]["held_out"]["stale"] == 0
    original = target.read_bytes()
    assert main([str(path), "--snapshot", str(target)]) == 1
    assert target.read_bytes() == original
    out, err = capsys.readouterr()
    for value in (
        "fixture-001",
        "[fixture question]",
        "test-labeler",
        "test-reviewer",
        "fixture-family",
        str(path),
    ):
        assert value not in out + err + original.decode()


@pytest.mark.parametrize(
    "change",
    ["review", "source", "rubric", "order", "prompt", "label", "split", "rights"],
)
def test_accepted_edits_change_the_snapshot(tmp_path, change):
    first, second = _pair()
    path = _write(tmp_path, first, second)
    target = tmp_path / "index.json"
    assert main([str(path), "--snapshot", str(target)]) == 0
    if change == "review":
        first["review"]["reviewer_id"] = "another"
    elif change == "source":
        first["sources"][0]["revision"] = "v2"
    elif change == "rights":
        first["sources"][0]["rights"] = "[superseded]"
    elif change == "split":
        first["split"] = "development"
    elif change == "order":
        first, second = second, first
    else:
        first[change + "_version"] = "new"
    _write(tmp_path, first, second)
    with pytest.raises(DatasetError, match="changed"):
        verify_manifest(path, target)


@pytest.mark.parametrize(
    "collision", ["question", "passage", "family", "id", "repeat", "revision"]
)
def test_split_and_identity_violations(tmp_path, collision):
    first, second = _pair()
    left, right = first["sources"][0], second["sources"][0]
    if collision == "question":
        second["input"] = "  " + first["input"].upper()
    elif collision == "passage":
        right["text"] = left["text"].upper() + "  "
        right["sha256"] = sha256(right["text"].encode()).hexdigest()
    elif collision == "family":
        right.update(family=left["family"].upper(), revision="v2")
    elif collision == "id":
        second["id"] = first["id"].upper()
    elif collision == "repeat":
        second = {**first, "id": second["id"]}
    else:
        right["family"] = left["family"]
        second["split"] = first["split"]
    with pytest.raises(DatasetError, match="line 2"):
        load_dataset(_write(tmp_path, first, second))


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"\n",
        b"\xff",
        b'{"a":1,"a":1}',
        b'{"a":NaN}',
        b'{"input":"[private]"}',
        b'{"input":"[private]"',
    ],
)
def test_invalid_input_never_echoes_content_or_writes_a_snapshot(tmp_path, raw, capsys):
    private = tmp_path / "private"
    private.write_bytes(raw)
    output = tmp_path / "index"
    assert main([str(private), "--snapshot", str(output)]) == 1
    captured = capsys.readouterr()
    assert "private" not in captured.err
    assert not captured.out and not output.exists()


def test_order_of_json_object_keys_does_not_change_snapshot(tmp_path):
    record = synthetic_record()
    initial = manifest(_write(tmp_path, record))
    assert manifest(_write(tmp_path, dict(reversed(record.items())))) == initial


def test_synthetic_corpus_cannot_be_loaded_as_human_review(tmp_path):
    from backend.evaluation import load_golden_corpus

    with pytest.raises(DatasetError, match="line 1"):
        load_dataset(_write(tmp_path, *load_golden_corpus()["cases"]))


def test_malformed_snapshot_fails_without_echoing_private_content(tmp_path, capsys):
    source = _write(tmp_path, synthetic_record())
    target = tmp_path / "snapshot"
    target.write_text('{"private":42,"private":43}', encoding="utf-8")
    assert main([str(source), "--verify", str(target)]) == 1
    assert "private" not in capsys.readouterr().err


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("role", ["passage", "question"])
def test_changing_a_passage_to_a_question_cannot_cross_splits(tmp_path, role, reverse):
    first, second = _pair()
    if role == "passage":
        source = second["sources"][0]
        source["text"] = "  " + first["input"].upper() + "  "
        source["sha256"] = sha256(source["text"].encode()).hexdigest()
    else:
        second["input"] = first["sources"][0]["text"].upper() + "  "
    rows = (second, first) if reverse else (first, second)
    with pytest.raises(DatasetError, match="line 2"):
        load_dataset(_write(tmp_path, *rows))


def test_an_alias_of_the_same_passage_does_not_add_a_case(tmp_path):
    first, second = _pair()
    source = first["sources"][0]
    second.update(
        split=first["split"],
        input=first["input"],
        sources=[source, {**source, "id": "duplicate"}],
    )
    with pytest.raises(DatasetError, match="duplicates a question"):
        load_dataset(_write(tmp_path, first, second))
