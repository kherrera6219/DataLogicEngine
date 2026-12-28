"""PR90 PER-04/05. Exercise interrupted recovery using offline, lazy drivers."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from hashlib import file_digest
from io import BufferedReader
from pathlib import Path
from shutil import copyfileobj
from threading import Barrier
from unittest.mock import Mock

import pytest

from backend import storage
from backend.storage.artifact_materialization import persist_object_artifact
from backend.storage.coordinated_backup import CoordinatedBackupError
from backend.storage.managed_backup import Neo4jLogicalBackupAdapter
from backend.storage.materialization_dispatcher import (
    CrossStoreMaterializationDispatcher,
    MaterializationDeliveryError,
    default_delivery_handlers,
)
from backend.storage.object_store import ObjectStore, S3Backend
from backend.storage.outbox import CrossStoreOutbox
from extensions import db
from models import CrossStoreMaterializationState, CrossStoreOutboxEvent
from tests.storage.test_managed_backup_adapters import (
    FakeNeo4jRestore,
    FakeNeo4jRestoreResult,
    FakeNeo4jRestoreSession,
    FakeNeo4jSession,
)


@pytest.mark.parametrize("count", [64, 640])
def test_graph_stream_recovers_from_interrupted_export(tmp_path, monkeypatch, count):
    archive = tmp_path / "neo4j-logical.json"
    original_open = Path.open
    streams = []

    def observe_archive(path, *args, **kwargs):
        handle = original_open(path, *args, **kwargs)
        if path == archive:
            streams.append(handle)
        return handle

    monkeypatch.setattr(Path, "open", observe_archive)

    def text(index):
        return f"{index:06}" + "x" * 16384

    class Source(FakeNeo4jSession):
        interrupt = True

        def nodes(self):
            for index in range(count):
                # Observe progress before the driver exhausts its input.
                if index == count // 2:
                    assert streams[-1].tell() >= index * 16384
                    if self.interrupt:
                        raise OSError("fixture interruption")
                yield {"backup_id": str(index), "properties": {"text": text(index)}}
            yield super().run("MATCH (n)")[-1]  # schema version

        def run(self, query):
            if query.startswith("MATCH (n)"):
                return self.nodes()
            if query.startswith("MATCH (a)"):
                return (
                    {
                        "backup_id": str(i),
                        "source_backup_id": str(i),
                        "target_backup_id": str((i + 1) % count),
                        "relationship_type": "NEXT",
                    }
                    for i in range(count)
                )
            return super().run(query)

    class Sink(FakeNeo4jRestoreSession):
        # Discard verified data instead of holding another graph in the fixture.
        node_count = edge_count = 0

        def run(self, query, **params):
            if "text" in params.get("properties", {}):
                if not self.node_count:
                    assert streams[-1].buffer.tell() < archive.stat().st_size
                assert params["backup_id"] == str(self.node_count)
                assert params["properties"]["text"] == text(self.node_count)
                self.node_count += 1
            elif "source_backup_id" in params:
                assert params["source_backup_id"] == str(self.edge_count)
                assert params["target_backup_id"] == str((self.edge_count + 1) % count)
                self.edge_count += 1
            elif "count(n)" in query:
                return FakeNeo4jRestoreResult(
                    {"count": self.node_count + len(self.nodes)}
                )
            elif "count(r)" in query:
                return FakeNeo4jRestoreResult({"count": self.edge_count})
            else:
                return super().run(query, **params)

    source = Source()
    driver = Mock()
    driver.session.return_value = source
    writer = Neo4jLogicalBackupAdapter(driver, "v", "dle.neo4j.v1")
    with pytest.raises(OSError, match="fixture interruption"):
        writer.export(tmp_path)
    partial_driver = FakeNeo4jRestore()
    partial_driver.target = Sink()
    partial = Neo4jLogicalBackupAdapter(partial_driver, "v", "dle.neo4j.v1")
    with pytest.raises(CoordinatedBackupError, match="truncated"):
        partial.restore(tmp_path, tmp_path)

    source.interrupt = False
    component = writer.export(tmp_path)
    destination = FakeNeo4jRestore()
    destination.target = Sink()
    reader = Neo4jLogicalBackupAdapter(destination, "v", "dle.neo4j.v1")
    reader.restore(tmp_path, tmp_path)
    result = reader.verify_restore(tmp_path, component)
    assert result["status"] == "pass"
    assert result["item_count"] == component.item_count == 2 * count + 1
    assert component.logical_size_bytes == archive.stat().st_size
    assert destination.target.node_count == destination.target.edge_count == count
    assert len(destination.target.constraints) == len(destination.target.indexes) == 1
    assert all(stream.closed for stream in streams)


@pytest.mark.parametrize("mib", [1, 10])
def test_concurrent_spools_survive_interrupted_ack_and_bad_readback(
    app, tmp_path, monkeypatch, mib
):
    monkeypatch.setitem(app.config, "DLE_DATA_PLANE_DRIVER", "podman")
    monkeypatch.setenv("DATALOGIC_INGESTION_ARTIFACT_SPOOL_ROOT", str(tmp_path))
    bucket = "deliverables"
    destination = tmp_path / bucket
    destination.mkdir()
    overlap = Barrier(2, timeout=30)
    readers = []

    class Readback(BufferedReader):
        def read(self, size=-1):
            assert 0 < size <= 1024 * 1024
            return super().read(size)

    class OfflineClient:
        interrupted = True

        def head_bucket(self, Bucket):
            assert Bucket == bucket

        def head_object(self, Bucket, Key):
            assert (tmp_path / Bucket / Key).stat().st_size == mib * 1024**2

        def upload_fileobj(self, source, bucket_name, key, **kwargs):
            if self.interrupted:
                overlap.wait()
            with (tmp_path / bucket_name / key).open("wb") as target:
                copyfileobj(source, target, length=256 * 1024)
                if self.interrupted and key == "damaged":
                    target.seek(-1, 2)
                    target.write(b"!")  # same size, wrong last byte

        def get_object(self, Bucket, Key):
            stream = Readback((tmp_path / Bucket / Key).open("rb", buffering=0))
            readers.append(stream)
            return {"Body": stream}

    backend = S3Backend(None, "fixture", "fixture")
    client = backend._client = OfflineClient()
    store = ObjectStore(backend)
    monkeypatch.setattr(storage, "get_object_store", lambda: store)
    for key in ("clean", "damaged"):
        spool = tmp_path / key
        with spool.open("wb") as out:
            for _ in range(mib * 16):
                out.write(key.encode()[:1] * 65536)
        persist_object_artifact(
            entity_type="fixture",
            entity_id=key,
            bucket=bucket,
            key=key,
            body_path=spool,
            schema_version="v1",
            content_type="application/octet-stream",
        )

    assert len(CrossStoreOutbox(db.session).claim_batch()) == 2
    db.session.commit()
    events = {row.entity_id: row for row in CrossStoreOutboxEvent.query.all()}
    for row in events.values():
        db.session.expunge(row)  # no shared SQL session in the transfer threads
    deliver = default_delivery_handlers()["minio"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        clean, damaged = (
            pool.submit(deliver, row) for row in (events["clean"], events["damaged"])
        )
        assert clean.result() == events["clean"].source_revision
        with pytest.raises(
            MaterializationDeliveryError, match="minio_object_verification_failed"
        ):
            damaged.result()
    assert len(readers) == 2 and all(stream.closed for stream in readers)

    # A worker stopped between delivery and SQL acknowledgement. Reclaim its lease.
    for row in CrossStoreOutboxEvent.query.all():
        assert row.status == "processing" and (tmp_path / row.entity_id).is_file()
        row.locked_at = datetime.now(UTC) - timedelta(hours=1)
    db.session.commit()
    client.interrupted = False
    dispatcher = CrossStoreMaterializationDispatcher(db.session)
    assert dispatcher.run_once() == {"claimed": 2, "succeeded": 2, "failed": 0}
    assert dispatcher.run_once()["claimed"] == 0
    assert len(readers) == 4 and all(stream.closed for stream in readers)
    receipts = CrossStoreMaterializationState.query.all()
    assert len(receipts) == 2
    for receipt in receipts:
        assert receipt.state == "succeeded" and receipt.attempts == 2
        assert not (tmp_path / receipt.entity_id).exists()
        with (destination / receipt.entity_id).open("rb") as obj:
            digest = file_digest(obj, "sha256").hexdigest()
        assert (
            receipt.observed_revision == receipt.source_revision == f"sha256:{digest}"
        )
