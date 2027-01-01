"""CR-F2. Local JSONL validation and content-addressed dataset snapshots."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from hashlib import sha256
import json
from pathlib import Path
from typing import Any
from unicodedata import normalize

from .record import (
    CATEGORIES,
    SCHEMA,
    SCHEMA_VERSION,
    SPLITS,
    RecordError,
    validate_record,
)


class DatasetError(ValueError):
    """No question text, evidence, label, filename or reviewer ID in diagnostics."""


def _object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise DatasetError("duplicate JSON key")
    return result


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value,
        separators=(",", ":"),
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def _normalized(text: str) -> str:
    return " ".join(normalize("NFKC", text).casefold().split())


def _validate_groups(rows: list[dict]) -> None:
    seen = set()
    examples = set()
    partitions: dict[tuple[str, str], str] = {}
    references: dict[tuple[str, str, str], str] = {}
    for index, row in enumerate(rows, 1):
        key = row["id"].casefold()
        if key in seen:
            raise DatasetError(f"line {index} has a duplicate case ID")
        seen.add(key)
        question = _normalized(row["input"])
        # A held-out question must not reappear as a development passage.
        anchors = [("text", question)]
        passages = []
        for source in row["sources"]:
            family = source["family"].casefold()
            revision = source["revision"].casefold()
            text = _normalized(source["text"])
            passages.append(text)
            # Keep every revision from a source family in one partition.
            # Comparing text catches renamed copies under a different family.
            anchors.extend([("source family", family), ("text", text)])
            ref = (family, revision, source["id"].casefold())
            if references.setdefault(ref, source["sha256"]) != source["sha256"]:
                raise DatasetError(
                    f"line {index} changes a passage without a new source revision"
                )
        for anchor in anchors:
            if partitions.setdefault(anchor, row["split"]) != row["split"]:
                raise DatasetError(f"line {index} has {anchor[0]} shared across splits")
        identity = (question, frozenset(passages))
        if identity in examples:
            raise DatasetError(f"line {index} duplicates a question and evidence set")
        examples.add(identity)


def load_dataset(path: Path) -> list[dict]:
    """Import private records in memory, with no live I/O apart from the file."""
    with path.open("rb") as stream:
        return _load_records(stream)


def _load_records(stream: Iterable[bytes]) -> list[dict]:
    """Apply the same record and split checks to file and snapshot bytes."""
    records = []
    for number, raw in enumerate(stream, 1):
        try:
            row = json.loads(raw.decode("utf-8"), object_pairs_hook=_object)
            # Also reject escaped, unpaired surrogates and non-finite values.
            _canonical(row)
            records.append(validate_record(row))
        except (DatasetError, RecordError) as exc:
            raise DatasetError(f"line {number}, {exc}") from None
        except (ValueError, RecursionError):
            raise DatasetError(f"line {number} contains invalid UTF-8 JSON") from None
    if not records:
        raise DatasetError("empty dataset")
    _validate_groups(records)
    return records


def manifest(path: Path) -> dict:
    """Hash complete validated records, including private review and source metadata."""
    records = load_dataset(path)
    counts = Counter((r["split"], r["category"]) for r in records)
    return {
        "schema_version": "dle.dataset-snapshot.v1",
        "record_schema": SCHEMA_VERSION,
        "record_schema_sha256": sha256(_canonical(SCHEMA)).hexdigest(),
        "records_sha256": sha256(_canonical(records)).hexdigest(),
        "total": len(records),
        "counts": {
            split: {
                category: counts[split, category] for category in sorted(CATEGORIES)
            }
            for split in sorted(SPLITS)
        },
    }


def verify_manifest(path: Path, snapshot: Path) -> dict:
    current = manifest(path)
    try:
        stored = json.loads(
            snapshot.read_bytes().decode("utf-8"), object_pairs_hook=_object
        )
        matches = _canonical(stored) == _canonical(current)
    except (ValueError, RecursionError):
        raise DatasetError("invalid snapshot") from None
    if not matches:
        raise DatasetError("the input or its schema changed since the snapshot")
    return current
