from copy import deepcopy
from hashlib import sha256

import pytest

from backend.storage.semantic_family_verification import (
    SemanticFamilyVerificationError,
    verify_semantic_family,
    verify_semantic_inventory,
)


def _fixture():
    source = "alpha beta gamma"
    spans = [("alpha beta", 0, 10), ("beta gamma", 6, 16)]
    common = {"user_id": "owner", "source_revision": "revision"}
    parent_hash = sha256(source.encode()).hexdigest()
    metadata = [
        {
            **common,
            "vector_parent_id": "parent",
            "vector_chunk_index": i,
            "vector_chunk_count": 2,
            "source_span_start": start,
            "source_span_end": end,
            "source_span_sha256": sha256(text.encode()).hexdigest(),
            "source_parent_sha256": parent_hash,
        }
        for i, (text, start, end) in enumerate(spans)
    ]
    return (
        source,
        spans,
        common,
        {
            "ids": ["parent", "parent:chunk:1"],
            "documents": [item[0] for item in spans],
            "metadatas": metadata,
            "embeddings": [[0.6, 0.8], [0.8, 0.6]],
        },
    )


class Collection:
    def __init__(self, result, inventory=None):
        self.result = result
        self.inventory = inventory if inventory is not None else result["ids"]

    def count(self):
        return len(self.inventory)

    def get(self, *, limit, include, where=None, offset=0):
        if where is None:
            assert include == []
            return {"ids": self.inventory[offset : offset + limit]}
        assert where == {"vector_parent_id": {"$eq": "parent"}}
        assert limit == 3
        assert "embeddings" in include
        return self.result


@pytest.fixture
def family_inventory():
    source, spans, common, result = _fixture()
    collection = Collection(result, inventory=result["ids"].copy())

    def verify():
        return verify_semantic_family(
            collection,
            parent_id="parent",
            source_text=source,
            spans=spans,
            expected_metadata=common,
            dimensions=2,
            expected_vectors=result["embeddings"],
        )

    return collection, verify


def test_short_last_page_cannot_hide_an_orphan(family_inventory, monkeypatch):
    from backend.storage import semantic_family_verification as module

    collection, verify = family_inventory
    monkeypatch.setattr(module, "_INVENTORY_PAGE_SIZE", 2)
    monkeypatch.setattr(module, "_INVENTORY_LIMIT", 4)
    collection.inventory.extend(["other", "unrelated"])
    assert verify() == 2  # Complete, paginated inventory at the exact bound.

    collection.inventory[-1] = "parent:chunk:2"
    original_get = collection.get

    def truncated_get(**kwargs):
        page = original_get(**kwargs)
        if kwargs.get("offset") == 2:
            page["ids"].pop()
        return page

    monkeypatch.setattr(collection, "get", truncated_get)
    with pytest.raises(SemanticFamilyVerificationError, match="inventory"):
        verify()


@pytest.mark.parametrize("counts", [(2, 3), (2, 1), (1, 1), (2, 2.0)])
def test_inventory_count_must_be_stable_and_complete(family_inventory, counts):
    collection, verify = family_inventory
    reported = iter(counts)
    collection.count = lambda: next(reported)
    with pytest.raises(SemanticFamilyVerificationError, match="inventory"):
        verify()


@pytest.mark.parametrize("invalid", [None, False, -1, 2.0, 100_001])
def test_invalid_inventory_count_prevents_scan(family_inventory, invalid):
    collection, verify = family_inventory
    collection.count = lambda: invalid
    collection.get = lambda **kwargs: pytest.fail("invalid count must prevent reads")
    with pytest.raises(SemanticFamilyVerificationError, match="inventory"):
        verify()


def test_complete_family_passes():
    source, spans, common, result = _fixture()
    assert (
        verify_semantic_family(
            Collection(result),
            parent_id="parent",
            source_text=source,
            spans=spans,
            expected_metadata=common,
            dimensions=2,
            expected_vectors=[[0.6, 0.8], [0.8, 0.6]],
        )
        == 2
    )


def test_inventory_checks_all_parents_independently_of_metadata(monkeypatch):
    from backend.storage import semantic_family_verification as module

    monkeypatch.setattr(module, "_INVENTORY_PAGE_SIZE", 2)
    expected = [("first", 2), ("second", 1)]
    ids = ["first:chunk:1", "second", "first"]
    target = Collection({}, inventory=ids)
    assert verify_semantic_inventory(target, families=iter(expected)) == 3
    ids[1] = "orphan"
    with pytest.raises(SemanticFamilyVerificationError, match="membership_mismatch"):
        verify_semantic_inventory(target, families=expected)
    ids.clear()
    assert verify_semantic_inventory(target, families=[]) == 0
    with pytest.raises(SemanticFamilyVerificationError, match="membership_mismatch"):
        verify_semantic_inventory(target, families=expected)


@pytest.mark.parametrize(
    "families",
    [
        [("p", 1), ("p", 1)],
        [("p", False)],
        [("p", 0)],
        [("p", 1.0)],
        [("p:chunk:1", 1)],
        [("", 1)],
        [("p", 10001)],
    ],
)
def test_inventory_rejects_ambiguous_source_families(families):
    with pytest.raises(SemanticFamilyVerificationError, match="authority_invalid"):
        verify_semantic_inventory(None, families=families)


def test_orphaned_child_is_found_without_parent_metadata():
    source, spans, common, result = _fixture()
    collection = Collection(result, inventory=[*result["ids"], "parent:chunk:2"])
    with pytest.raises(SemanticFamilyVerificationError, match="membership_mismatch"):
        verify_semantic_family(
            collection,
            parent_id="parent",
            source_text=source,
            spans=spans,
            expected_metadata=common,
            dimensions=2,
            expected_vectors=[[0.6, 0.8], [0.8, 0.6]],
        )


def test_inventory_cap_is_fail_closed(monkeypatch):
    from backend.storage import semantic_family_verification as module

    source, spans, common, result = _fixture()
    monkeypatch.setattr(module, "_INVENTORY_LIMIT", 1)
    with pytest.raises(SemanticFamilyVerificationError, match="inventory_over_limit"):
        verify_semantic_family(
            Collection(result),
            parent_id="parent",
            source_text=source,
            spans=spans,
            expected_metadata=common,
            dimensions=2,
            expected_vectors=[[0.6, 0.8], [0.8, 0.6]],
        )


@pytest.mark.parametrize(
    "damage",
    ["missing", "extra", "text", "owner", "offset", "nan", "vector", "wrong_vector"],
)
def test_incomplete_or_tampered_family_fails_closed(damage):
    source, spans, common, result = _fixture()
    result = deepcopy(result)
    if damage == "missing":
        for values in result.values():
            values.pop()
    elif damage == "extra":
        for values in result.values():
            values.append(values[-1])
        result["ids"][-1] = "parent:chunk:2"
    elif damage == "text":
        result["documents"][0] = "changed"
    elif damage == "owner":
        result["metadatas"][0]["user_id"] = "other"
    elif damage == "offset":
        result["metadatas"][0]["source_span_start"] = 1
    elif damage == "nan":
        result["embeddings"][0][0] = float("nan")
    elif damage == "wrong_vector":
        result["embeddings"][0] = [0.8, 0.6]
    else:
        result["embeddings"][0] = None
    with pytest.raises(SemanticFamilyVerificationError):
        verify_semantic_family(
            Collection(result),
            parent_id="parent",
            source_text=source,
            spans=spans,
            expected_metadata=common,
            dimensions=2,
            expected_vectors=[[0.6, 0.8], [0.8, 0.6]],
        )
