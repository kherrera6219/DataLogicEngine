"""Deterministic 500-point crash, truncation, torn-.tmp, corrupt-.bak, and AEAD fuzz suite.

Asserts 0 resurrected vertices and 0 silent corruptions across:
- 100 primary truncation points
- 100 torn ``.tmp`` artifact scenarios
- 100 corrupt or stale ``.bak`` scenarios
- 100 interrupted ``.rollback`` two-file window scenarios
- 100 CR-E6 AES-256-GCM encrypted envelope bit-flip/truncation/AAD-mismatch scenarios
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
import random
import shutil

import pytest

from backend.memory.unified_memory_service import UnifiedMemoryService
from backend.storage.retention import DeletionSubject, RetentionDeleteError
from backend.storage.user_deletion import LocalJsonUserDeletionAdapter
from core.persona.quad.mathematical_framework import MemoryEdge


FUZZ_SEED = 20270101
FUZZ_POINTS = 500
_POINTS_PER_CLASS = 100


def _seed_post_delete_pair(path: Path, case_id: int) -> tuple[str, str, bytes, bytes]:
    """Create a deleted user-1 vertex, retained user-2 vertex, and return stale/clean bytes."""
    service = UnifiedMemoryService(storage_path=path, auto_load=False, strict=True)
    deleted_v = service.record_release_commit(
        content=f"deleted-secret-{case_id}",
        simulation_id=f"sim-del-{case_id}",
        metadata={"owner_user_id": "user-1", "tenant_id": "tenant-a"},
    )
    retained_v = service.record_release_commit(
        content=f"retained-fact-{case_id}",
        simulation_id=f"sim-keep-{case_id}",
        metadata={"owner_user_id": "user-2", "tenant_id": "tenant-b"},
    )
    service.graph.add_edge(
        MemoryEdge(deleted_v.vertex_id, retained_v.vertex_id, "related")
    )
    service.save()
    service.save()
    stale_bytes = path.read_bytes()

    adapter = LocalJsonUserDeletionAdapter(path)
    result = adapter.delete(DeletionSubject("user", "user-1"))
    assert result.deleted_count == 2
    clean_bytes = path.read_bytes()
    return deleted_v.vertex_id, retained_v.vertex_id, stale_bytes, clean_bytes


def _assert_clean_graph(path: Path, deleted_id: str, retained_id: str) -> None:
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["version"] == UnifiedMemoryService.SCHEMA_VERSION
    assert payload["integrity_sha256"] == UnifiedMemoryService._payload_sha256(payload)
    vertex_ids = [row["vertex_id"] for row in payload["vertices"]]
    assert deleted_id not in vertex_ids
    assert vertex_ids == [retained_id]
    assert payload["edges"] == []


def _flip_base64_byte(value: str, rng: random.Random) -> str:
    raw = bytearray(base64.b64decode(value, validate=True))
    index = rng.randrange(len(raw))
    raw[index] ^= 1 << rng.randrange(8)
    return base64.b64encode(bytes(raw)).decode("ascii")


def _fuzz_primary_truncation(case_dir: Path, case_id: int, rng: random.Random) -> None:
    path = case_dir / "memory_graph.json"
    backup = path.with_suffix(path.suffix + ".bak")
    deleted_id, retained_id, _stale, clean = _seed_post_delete_pair(path, case_id)

    cut = rng.randrange(0, len(clean))
    path.write_bytes(clean[:cut])
    assert backup.read_bytes() == clean

    # Strict reload must recover the exact post-delete state from verified .bak.
    recovered = UnifiedMemoryService(storage_path=path, auto_load=True, strict=True)
    assert deleted_id not in recovered.graph.vertices
    assert list(recovered.graph.vertices.keys()) == [retained_id]
    _assert_clean_graph(path, deleted_id, retained_id)
    _assert_clean_graph(backup, deleted_id, retained_id)


def _fuzz_torn_tmp(case_dir: Path, case_id: int, rng: random.Random) -> None:
    path = case_dir / "memory_graph.json"
    backup = path.with_suffix(path.suffix + ".bak")
    tmp = path.with_suffix(path.suffix + ".tmp")
    deleted_id, retained_id, stale, clean = _seed_post_delete_pair(path, case_id)

    mode = case_id % 4
    if mode == 0:
        tmp.write_bytes(stale[: rng.randrange(1, len(stale))])
    elif mode == 1:
        tmp.write_bytes(stale)
    elif mode == 2:
        tmp.write_bytes(clean[: rng.randrange(0, len(clean))])
    else:
        tmp.write_bytes(rng.randbytes(rng.randrange(1, 256)))

    reloaded = UnifiedMemoryService(storage_path=path, auto_load=True, strict=True)
    assert deleted_id not in reloaded.graph.vertices
    assert list(reloaded.graph.vertices.keys()) == [retained_id]
    _assert_clean_graph(path, deleted_id, retained_id)
    _assert_clean_graph(backup, deleted_id, retained_id)

    # Subsequent deletion check ignores torn .tmp and reports 0 remnants.
    adapter = LocalJsonUserDeletionAdapter(path)
    assert adapter.remnant_count(DeletionSubject("user", "user-1")) == 0
    reloaded.save()
    assert not tmp.exists()
    _assert_clean_graph(path, deleted_id, retained_id)


def _fuzz_corrupt_or_stale_backup(
    case_dir: Path, case_id: int, rng: random.Random
) -> None:
    path = case_dir / "memory_graph.json"
    backup = path.with_suffix(path.suffix + ".bak")
    deleted_id, retained_id, stale, clean = _seed_post_delete_pair(path, case_id)

    mode = case_id % 5
    adapter = LocalJsonUserDeletionAdapter(path)
    subject = DeletionSubject("user", "user-1")

    if mode == 0:
        # Stale valid pre-delete backup: adapter must detect and clean it.
        backup.write_bytes(stale)
        assert adapter.remnant_count(subject) == 1
        assert adapter.delete(subject).deleted_count == 0
        assert adapter.remnant_count(subject) == 0
        _assert_clean_graph(path, deleted_id, retained_id)
        _assert_clean_graph(backup, deleted_id, retained_id)
        # Force recovery from .bak -> still 0 resurrected vertices.
        path.write_text("{corrupt", encoding="utf-8")
        recovered = UnifiedMemoryService(storage_path=path, auto_load=True, strict=True)
        assert deleted_id not in recovered.graph.vertices
        assert list(recovered.graph.vertices.keys()) == [retained_id]
        return

    if mode == 1:
        backup.write_bytes(clean[: rng.randrange(0, len(clean))])
    elif mode == 2:
        tampered = json.loads(clean.decode("utf-8"))
        tampered["integrity_sha256"] = f"{rng.getrandbits(256):064x}"
        backup.write_text(json.dumps(tampered, sort_keys=True), encoding="utf-8")
    elif mode == 3:
        tampered = json.loads(clean.decode("utf-8"))
        tampered["version"] = 99
        backup.write_text(json.dumps(tampered, sort_keys=True), encoding="utf-8")
    else:
        raw = bytearray(clean)
        idx = rng.randrange(len(raw))
        raw[idx] ^= 0x55
        backup.write_bytes(bytes(raw))

    # Strict deletion parity must fail closed on corrupt .bak (never silent pass).
    with pytest.raises(RetentionDeleteError):
        adapter.remnant_count(subject)
    with pytest.raises(RetentionDeleteError):
        adapter.delete(subject)

    # Normal load with intact primary still loads exact clean state.
    reloaded = UnifiedMemoryService(storage_path=path, auto_load=True, strict=True)
    assert deleted_id not in reloaded.graph.vertices
    assert list(reloaded.graph.vertices.keys()) == [retained_id]
    _assert_clean_graph(path, deleted_id, retained_id)


def _fuzz_rollback_window(case_dir: Path, case_id: int, rng: random.Random) -> None:
    path = case_dir / "memory_graph.json"
    backup = path.with_suffix(path.suffix + ".bak")
    rollback = path.with_suffix(path.suffix + ".rollback")
    deleted_id, retained_id, stale, clean = _seed_post_delete_pair(path, case_id)

    if case_id % 2 == 0:
        # Crash mid-two-file-replace: primary still stale, .bak corrupt/stale,
        # valid post-delete .rollback present. Reload must finish .rollback.
        path.write_bytes(stale)
        backup.write_bytes(
            stale[: rng.randrange(0, len(stale))] if case_id % 4 == 0 else stale
        )
        rollback.write_bytes(clean)

        recovered = UnifiedMemoryService(storage_path=path, auto_load=True, strict=True)
        assert not rollback.exists()
        assert deleted_id not in recovered.graph.vertices
        assert list(recovered.graph.vertices.keys()) == [retained_id]
        _assert_clean_graph(path, deleted_id, retained_id)
        _assert_clean_graph(backup, deleted_id, retained_id)
    else:
        # Corrupt .rollback intent: must fail closed and never silently serve stale primary.
        path.write_bytes(stale)
        sub = (case_id // 2) % 3
        if sub == 0:
            rollback.write_bytes(clean[: rng.randrange(0, len(clean))])
        elif sub == 1:
            tampered = json.loads(clean.decode("utf-8"))
            tampered["integrity_sha256"] = f"{rng.getrandbits(256):064x}"
            rollback.write_text(json.dumps(tampered, sort_keys=True), encoding="utf-8")
        else:
            rollback.write_bytes(rng.randbytes(rng.randrange(1, 128)))

        with pytest.raises(ValueError):
            UnifiedMemoryService(storage_path=path, auto_load=True, strict=True)


def _fuzz_encrypted_envelope(case_dir: Path, case_id: int, rng: random.Random) -> None:
    path = case_dir / "memory_graph.json"
    key = rng.randbytes(32)
    scope = f"tenant-fuzz-{case_id % 7}"
    writer = UnifiedMemoryService(
        storage_path=path,
        auto_load=False,
        strict=True,
        encryption_key=key,
        principal_scope=scope,
    )
    writer.record_release_commit(
        content=f"encrypted-secret-{case_id}",
        simulation_id=f"enc-sim-{case_id}",
        metadata={"owner_user_id": "enc-user"},
    )
    # Two saves ensure a valid encrypted .bak exists alongside primary.
    writer.save()
    raw_envelope = path.read_text(encoding="utf-8")
    assert f"encrypted-secret-{case_id}" not in raw_envelope
    envelope = json.loads(raw_envelope)

    mode = case_id % 8
    read_path = path
    read_key: bytes | None = key
    read_scope: str | None = scope

    if mode == 0:
        # Ciphertext/tag bit flip (must NOT fall back to valid .bak).
        envelope["ciphertext"] = _flip_base64_byte(envelope["ciphertext"], rng)
        path.write_text(json.dumps(envelope, sort_keys=True), encoding="utf-8")
    elif mode == 1:
        # Nonce bit flip.
        envelope["nonce"] = _flip_base64_byte(envelope["nonce"], rng)
        path.write_text(json.dumps(envelope, sort_keys=True), encoding="utf-8")
    elif mode == 2:
        # Tampered AAD digest metadata.
        envelope["aad_sha256"] = f"{rng.getrandbits(256):064x}"
        path.write_text(json.dumps(envelope, sort_keys=True), encoding="utf-8")
    elif mode == 3:
        # Truncated ciphertext field.
        ct = base64.b64decode(envelope["ciphertext"], validate=True)
        envelope["ciphertext"] = base64.b64encode(
            ct[: rng.randrange(0, len(ct))]
        ).decode("ascii")
        path.write_text(json.dumps(envelope, sort_keys=True), encoding="utf-8")
    elif mode == 4:
        # Cross-path AAD swap.
        swapped = case_dir / "swapped_memory_graph.json"
        shutil.copy2(path, swapped)
        read_path = swapped
    elif mode == 5:
        # Principal scope AAD mismatch.
        read_scope = f"{scope}-other"
    elif mode == 6:
        # Wrong encryption key.
        read_key = rng.randbytes(32)
        if read_key == key:
            read_key = bytes(b ^ 0xFF for b in key)
    else:
        # Plaintext substitution while encryption key is configured.
        plaintext_payload = {
            "version": UnifiedMemoryService.SCHEMA_VERSION,
            "saved_at": "2027-01-01T00:00:00+00:00",
            "last_recall_timestamp": None,
            "vertices": [],
            "edges": [],
        }
        plaintext_payload["integrity_sha256"] = UnifiedMemoryService._payload_sha256(
            plaintext_payload
        )
        path.write_text(json.dumps(plaintext_payload), encoding="utf-8")

    with pytest.raises(ValueError):
        UnifiedMemoryService(
            storage_path=read_path,
            auto_load=True,
            strict=True,
            encryption_key=read_key,
            principal_scope=read_scope,
        )


def test_deterministic_500_point_memory_crash_fuzz(tmp_path, monkeypatch):
    """Run 500 deterministic crash/corruption fuzz points with 0 resurrections."""
    # Real NTFS DACL enforcement is verified unmocked in test_unified_memory_service.py;
    # avoid spawning 500+ icacls subprocesses inside the tight fuzz loop.
    monkeypatch.setattr(
        UnifiedMemoryService, "_apply_acl", staticmethod(lambda _path: None)
    )
    rng = random.Random(FUZZ_SEED)
    executed = 0

    for case_id in range(FUZZ_POINTS):
        case_dir = tmp_path / f"case_{case_id:03d}"
        case_dir.mkdir()
        bucket = case_id // _POINTS_PER_CLASS
        if bucket == 0:
            _fuzz_primary_truncation(case_dir, case_id, rng)
        elif bucket == 1:
            _fuzz_torn_tmp(case_dir, case_id, rng)
        elif bucket == 2:
            _fuzz_corrupt_or_stale_backup(case_dir, case_id, rng)
        elif bucket == 3:
            _fuzz_rollback_window(case_dir, case_id, rng)
        else:
            _fuzz_encrypted_envelope(case_dir, case_id, rng)
        executed += 1

    assert executed == FUZZ_POINTS
