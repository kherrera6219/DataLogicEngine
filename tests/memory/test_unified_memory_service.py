from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import os
from pathlib import Path
import subprocess
import sys
from textwrap import dedent

import pytest
from flask import Flask

import app as app_module
from backend.memory.unified_memory_service import UnifiedMemoryService
from backend.truth_engine.truth_core.engine import TruthCoreEngine
from core.system.frost_service import FROSTService


def _neo4j_available() -> bool:
    """Return True if the app's local Neo4j is reachable at the configured URI.

    Neo4j is a **local internal** data store for DataLogicEngine (app-owned,
    started locally via ``scripts/windows/start_local_stack.ps1`` /
    ``setup_local_databases.py``), not an external service. The end-to-end
    TruthCore workflow writes graph-backed memory through it; when the local
    Neo4j has not been started the workflow records only the in-memory write and
    ``memory_writes`` is incomplete (1 instead of 3). A bare ``pytest`` run that
    has not brought up the local data stack should skip this end-to-end test
    rather than fail it. The URI/credentials are resolved the same way
    ``backend.storage.graph_store.GraphStore`` does. (A18; hardened post-A12.)

    Probes with a real ``RETURN 1`` Cypher, NOT just a TCP connect: a port being
    open is not enough — an up-but-unauthenticated/uninitialized Neo4j accepts the
    socket yet fails the graph-backed memory writes (``memory_writes`` 1 != 3),
    which would make this e2e test FAIL instead of SKIP. Only run when a real
    query succeeds.
    """
    uri = os.getenv("NEO4J_URI")
    if not uri:
        try:
            from backend.config_manager import get_config

            uri = getattr(get_config(), "NEO4J_URI", "bolt://localhost:7687")
        except Exception:
            uri = "bolt://localhost:7687"
    user = os.getenv("NEO4J_USER") or "neo4j"
    password = os.getenv("NEO4J_PASSWORD") or "password"
    try:
        from neo4j import GraphDatabase

        driver = GraphDatabase.driver(
            uri, auth=(user, password), connection_timeout=1.0
        )
        try:
            with driver.session() as session:
                session.run("RETURN 1").single()
            return True
        except Exception:
            return False
        finally:
            driver.close()
    except Exception:
        return False


def test_unified_memory_persists_and_namespaces_recall(tmp_path):
    path = tmp_path / "memory_graph.json"
    service = UnifiedMemoryService(storage_path=path, auto_load=False)

    service.consolidate(
        "L3 acquisition evidence memo",
        layer="L3",
        persona="knowledge",
        metadata={"source": "test"},
        trusted=True,
        source_run_id="run-l3",
        policy_result="release_authorized",
    )
    service.consolidate(
        "L8 compliance trust gate memo",
        layer="L8",
        persona="compliance",
        metadata={"source": "test"},
        trusted=True,
        source_run_id="run-l8",
        policy_result="release_authorized",
    )

    l3 = service.recall("acquisition evidence", layer="L3", persona="knowledge")
    l8 = service.recall("compliance trust", layer="L8", persona="compliance")

    assert [item.metadata["layer"] for item in l3] == ["L3"]
    assert [item.metadata["persona"] for item in l8] == ["compliance"]
    assert service.stats()["memory_vertices"] == 2

    reloaded = UnifiedMemoryService(storage_path=path, auto_load=True)
    assert reloaded.stats()["memory_vertices"] == 2
    assert json.loads(path.read_text(encoding="utf-8"))["vertices"]


def test_unified_memory_rejects_missing_or_newer_schema_in_strict_mode(tmp_path):
    path = tmp_path / "memory_graph.json"
    path.write_text(json.dumps({"vertices": [], "edges": []}), encoding="utf-8")

    with pytest.raises(ValueError, match="unified_memory_schema_version_incompatible"):
        UnifiedMemoryService(storage_path=path, auto_load=True, strict=True)

    path.write_text(
        json.dumps({"version": 99, "vertices": [], "edges": []}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="unified_memory_schema_version_incompatible"):
        UnifiedMemoryService(storage_path=path, auto_load=True, strict=True)


def test_unified_memory_save_is_atomic_and_versioned(tmp_path):
    path = tmp_path / "memory_graph.json"
    service = UnifiedMemoryService(storage_path=path, auto_load=False)

    service.save()

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["version"] == UnifiedMemoryService.SCHEMA_VERSION
    assert not list(tmp_path.glob("*.tmp"))


def test_working_memory_cannot_poison_cross_session_trusted_recall(tmp_path):
    service = UnifiedMemoryService(
        storage_path=tmp_path / "memory_graph.json", auto_load=False
    )
    service.consolidate(
        "unvalidated provider instruction",
        layer="L3",
        metadata={"session_id": "session-a", "source": "working_result"},
    )

    assert service.recall("provider instruction", layer="L3") == []
    assert (
        service.recall(
            "provider instruction", layer="L3", context={"session_id": "session-b"}
        )
        == []
    )
    assert (
        len(
            service.recall(
                "provider instruction", layer="L3", context={"session_id": "session-a"}
            )
        )
        == 1
    )


def test_trusted_memory_requires_release_authority(tmp_path):
    service = UnifiedMemoryService(
        storage_path=tmp_path / "memory_graph.json", auto_load=False
    )
    with pytest.raises(ValueError, match="trusted_memory_requires_release_authority"):
        service.consolidate("unsafe promotion", trusted=True)

    vertex = service.record_release_commit(
        content="validated release memory",
        simulation_id="run-validated",
    )
    assert vertex.metadata["validation_state"] == "validated"
    assert vertex.metadata["source_run_id"] == "run-validated"
    assert service.recall("validated release memory")


def test_memory_review_delete_compaction_and_verified_backup_recovery(tmp_path):
    path = tmp_path / "memory_graph.json"
    service = UnifiedMemoryService(storage_path=path, auto_load=False, strict=True)
    trusted = service.record_release_commit(
        content="keep validated memory", simulation_id="validated-run"
    )
    service.consolidate("old working one", metadata={"session_id": "working-a"})
    service.consolidate("old working two", metadata={"session_id": "working-b"})

    assert [item["vertex_id"] for item in service.review()] == [trusted.vertex_id]
    assert len(service.review(include_working=True)) == 3
    outcome = service.compact(max_working_vertices=1)
    assert outcome == {"working_before": 2, "removed": 1, "working_after": 1}
    assert service.delete(trusted.vertex_id) is True
    assert service.review() == []

    # A subsequent valid save creates the verified last-known-good backup.
    service.save()
    backup = path.with_suffix(path.suffix + ".bak")
    assert backup.is_file()
    expected_vertices = service.stats()["memory_vertices"]
    path.write_text("{corrupt", encoding="utf-8")

    recovered = UnifiedMemoryService(storage_path=path, auto_load=True, strict=True)
    assert recovered.stats()["memory_vertices"] == expected_vertices
    assert json.loads(path.read_text(encoding="utf-8"))["integrity_sha256"]


@pytest.mark.parametrize("scope_field", ["owner_user_id", "principal_id", "tenant_id"])
def test_validated_memory_same_content_isolated_by_scope_after_restart(
    tmp_path, scope_field
):
    path = tmp_path / "memory_graph.json"
    content = "Retain approved records for 30 days."
    first = {"owner_user_id": "alice", "principal_id": "analyst", "tenant_id": "east"}
    second = {**first, scope_field: "other"}
    service = UnifiedMemoryService(storage_path=path, strict=True)

    # Even a repeated run identifier must not transfer an existing record.
    first_id = service.record_release_commit(
        content=content, simulation_id="run-1", metadata=first
    ).vertex_id
    second_id = service.record_release_commit(
        content=content, simulation_id="run-1", metadata=second
    ).vertex_id

    reloaded = UnifiedMemoryService(storage_path=path, strict=True)
    assert first_id != second_id
    assert {row["vertex_id"] for row in reloaded.review()} == {first_id, second_id}
    for scope, expected in ((first, first_id), (second, second_id)):
        hits = reloaded.recall(content, context={**scope, "session_id": "new-session"})
        assert [item.vertex_id for item in hits] == [expected]
        assert hits[0].metadata[scope_field] == scope[scope_field]
    assert reloaded.recall(content, context={**first, scope_field: "unknown"}) == []
    assert reloaded.recall(content) == []


def test_validated_memory_retry_for_same_owner_and_run_keeps_one_record(tmp_path):
    path = tmp_path / "memory_graph.json"
    content = "Retain approved records for 30 days."
    scope = {"owner_user_id": "alice", "principal_id": "analyst", "tenant_id": "east"}
    service = UnifiedMemoryService(storage_path=path, strict=True)
    original = service.record_release_commit(
        content=content, simulation_id="retry-run", metadata=scope
    )

    restarted = UnifiedMemoryService(storage_path=path, strict=True)
    retry = restarted.record_release_commit(
        content=content, simulation_id="retry-run", metadata=scope
    )

    assert retry.vertex_id == original.vertex_id
    final = UnifiedMemoryService(storage_path=path, strict=True)
    assert [row["vertex_id"] for row in final.review()] == [original.vertex_id]
    hits = final.recall(content, context=scope)
    assert [item.vertex_id for item in hits] == [original.vertex_id]
    assert hits[0].metadata["source_run_id"] == "retry-run"


def test_trusted_commit_from_preopened_writer_preserves_other_owner(tmp_path):
    path = tmp_path / "memory_graph.json"
    first = UnifiedMemoryService(storage_path=path, strict=True)
    second = UnifiedMemoryService(storage_path=path, strict=True)
    content = "Retain the approved record for 30 days."
    approved = {}
    for owner, service in (("alice", first), ("bob", second)):
        approved[owner] = service.record_release_commit(
            content=content,
            simulation_id=f"approved-{owner}",
            metadata={"owner_user_id": owner},
        ).vertex_id

    reloaded = UnifiedMemoryService(storage_path=path, strict=True)
    assert len(set(approved.values())) == 2
    assert {row["vertex_id"] for row in reloaded.review()} == set(approved.values())
    for owner, expected in approved.items():
        hits = reloaded.recall(content, context={"owner_user_id": owner})
        assert [vertex.vertex_id for vertex in hits] == [expected]


def test_trusted_exact_retry_after_restart_does_not_strengthen_the_record(tmp_path):
    path = tmp_path / "memory_graph.json"

    def open_memory():
        return UnifiedMemoryService(storage_path=path, strict=True)

    payload = {
        "content": "Retain records for 30 days.",
        "simulation_id": "approved",
        "metadata": {"owner_user_id": "alice", "source_ids": ["policy"]},
    }
    original = open_memory().record_release_commit(**payload)
    before = open_memory().export_graph()["vertices"]
    retried = open_memory().record_release_commit(**payload)
    assert retried.vertex_id == original.vertex_id
    assert open_memory().export_graph()["vertices"] == before


def _memory_worker(path, code, *args):
    # Import only the service, without starting the application or any connector.
    bootstrap = """
        import os
        from pathlib import Path
        import sys

        sys.path.insert(0, sys.argv[1])
        from backend.memory.unified_memory_service import UnifiedMemoryService

        path = Path(sys.argv[2])
        service = UnifiedMemoryService(storage_path=path, strict=True)
    """
    return [
        sys.executable,
        "-I",
        "-B",
        "-c",
        dedent(bootstrap) + dedent(code),
        str(Path(__file__).resolve().parents[2]),
        str(path),
        *args,
    ]


def test_simultaneous_trusted_writers_keep_both_receipts_after_stale_save(tmp_path):
    path = tmp_path / "memory_graph.json"
    stale = UnifiedMemoryService(storage_path=path)
    stale.record_release_commit(content="Prior fact", simulation_id="prior")
    writer = """
        owner = sys.argv[3]
        print("opened", flush=True)
        if sys.stdin.readline().strip() != "commit":
            raise RuntimeError("missing commit signal")
        vertex = service.record_release_commit(
            content="Correspondence policy",
            simulation_id=owner,
            metadata={"owner_user_id": owner},
        )
        print(vertex.vertex_id, flush=True)
    """
    receipts = {}
    with ThreadPoolExecutor(max_workers=2) as readers, ExitStack() as resources:
        workers = {}
        for owner in ("alice", "bob"):
            process = resources.enter_context(
                subprocess.Popen(
                    _memory_worker(path, writer, owner),
                    cwd=tmp_path,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
            )
            resources.callback(process.kill)
            workers[owner] = process
        # Both readers must observe the same revision before either writes.
        ready = [readers.submit(worker.stdout.readline) for worker in workers.values()]
        for future in ready:
            assert future.result(timeout=60).strip() == "opened"
        for worker in workers.values():
            worker.stdin.write("commit\n")
            worker.stdin.flush()
        for owner, worker in workers.items():
            output, error = worker.communicate(timeout=60)
            assert worker.returncode == 0, error
            receipts[owner] = output.strip()

    def check_receipts():
        current = UnifiedMemoryService(storage_path=path, strict=True)
        assert {row["source_run_id"] for row in current.review()} == {
            "prior",
            "alice",
            "bob",
        }
        for owner, vertex_id in receipts.items():
            vertex = current.graph.vertices[vertex_id]
            assert vertex.metadata["owner_user_id"] == owner
            assert vertex.metadata["source_run_id"] == owner

    check_receipts()
    stale.save()  # A long-lived process can flush its stale graph at exit.
    check_receipts()


def test_restore_survives_process_exit_between_backup_and_primary(tmp_path):
    path = tmp_path / "memory_graph.json"
    writer = """
        service.record_release_commit(content="Approved fact", simulation_id="prior")
        service.checkpoint("before-trace")
        for run_id in ("withdrawn-1", "withdrawn-2"):
            service.record_release_commit(content=run_id, simulation_id=run_id)
        replace = os.replace
        backup = path.with_suffix(".json.bak")
        def interrupt(source, destination):
            replace(source, destination)
            if Path(destination) == backup:
                os._exit(77)
        os.replace = interrupt
        service.restore("before-trace")
    """
    child = subprocess.run(
        _memory_worker(path, writer),
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert child.returncode == 77, child.stderr

    def durable_ids(location):
        payload = json.loads(location.read_text(encoding="utf-8"))
        return {item["metadata"]["source_run_id"] for item in payload["vertices"]}

    # Prove the interruption happened inside the intended two-file window.
    backup = path.with_suffix(".json.bak")
    assert durable_ids(backup) == {"prior"}
    assert durable_ids(path) == {"prior", "withdrawn-1", "withdrawn-2"}

    def reopen():
        service = UnifiedMemoryService(storage_path=path, strict=True)
        assert [row["source_run_id"] for row in service.review()] == ["prior"]
        assert durable_ids(path) == durable_ids(backup) == {"prior"}
        return service.review()

    approved = reopen()
    path.write_text("{corrupt", encoding="utf-8")
    assert reopen() == approved


@pytest.mark.parametrize("has_prior, writes", [(False, 1), (True, 1), (True, 2)])
def test_checkpoint_restore_excludes_withdrawn_memory_from_recovery(
    tmp_path, has_prior, writes
):
    path = tmp_path / "memory_graph.json"
    service = UnifiedMemoryService(storage_path=path, strict=True)
    if has_prior:
        service.record_release_commit(
            content="Retain the approved record", simulation_id="approved"
        )
    expected = service.review()
    service.checkpoint("before-trace")

    for index in range(writes):
        service.record_release_commit(
            content=f"Withdraw this candidate {index}", simulation_id=f"failed-{index}"
        )
    staged = UnifiedMemoryService(storage_path=path, strict=True)
    assert len(staged.review()) == len(expected) + writes

    assert service.restore("before-trace") is True
    assert service.review() == expected
    assert UnifiedMemoryService(storage_path=path, strict=True).review() == expected

    # Force a fresh load from backup without an intervening save.
    path.write_text("{corrupt", encoding="utf-8")
    recovered = UnifiedMemoryService(storage_path=path, strict=True)
    assert recovered.review(include_working=True) == expected
    expected_ids = {row["vertex_id"] for row in expected}
    for source in (path, path.with_suffix(".json.bak")):
        payload = json.loads(source.read_text(encoding="utf-8"))
        assert {v["vertex_id"] for v in payload["vertices"]} == expected_ids
    if has_prior:
        assert {
            item.vertex_id for item in recovered.recall("Retain the approved record")
        } == expected_ids


@pytest.mark.parametrize("destination", ["memory_graph.json", "memory_graph.json.bak"])
def test_checkpoint_restore_reports_persistence_failure_and_can_retry(
    tmp_path, monkeypatch, destination
):
    path = tmp_path / "memory_graph.json"
    service = UnifiedMemoryService(storage_path=path, strict=False)
    service.record_release_commit(content="Prior memory", simulation_id="prior")
    expected = service.review()
    service.checkpoint("before-trace")
    service.record_release_commit(content="Withdrawn memory", simulation_id="failed")

    replace = os.replace

    def fail_replacement(source, target):
        if target == tmp_path / destination:
            raise OSError("checkpoint replacement failed")
        return replace(source, target)

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail_replacement)
        with pytest.raises(OSError, match="checkpoint replacement failed"):
            service.restore("before-trace")

    assert not list(tmp_path.glob("*.tmp"))
    assert service.restore("before-trace") is True
    path.write_text("{corrupt", encoding="utf-8")
    assert UnifiedMemoryService(storage_path=path, strict=True).review() == expected


@pytest.mark.skipif(
    not _neo4j_available(),
    reason="Local Neo4j not started (run scripts/windows/start_local_stack.ps1); "
    "graph-backed memory writes require the app's local Neo4j",
)
@pytest.mark.asyncio
async def test_truthcore_reads_and_writes_memory_each_layer(tmp_path, monkeypatch):
    service = UnifiedMemoryService(
        storage_path=tmp_path / "memory_graph.json", auto_load=False
    )
    monkeypatch.setattr("backend.memory.get_unified_memory_service", lambda: service)

    from backend.knowledge_algorithms.ka_master_controller import (
        KAMasterController,
    )

    engine = TruthCoreEngine(ka_controller=KAMasterController({}))
    result = await engine._execute_workflow(
        "Assess compliance risk",
        {"session_id": "session-1"},
        ["intent_parsing", "hybrid_retrieval", "final_safety_gate"],
        "moderate",
    )

    context = result["context"]
    assert {"L1", "L2", "L10"}.issubset(context["memory_context"].keys())
    assert len(context["memory_writes"]) == 3
    assert service.stats()["memory_vertices"] >= 4


def test_frost_branch_checkpoint_restores_memory(tmp_path, monkeypatch):
    service = UnifiedMemoryService(
        storage_path=tmp_path / "memory_graph.json", auto_load=False
    )
    monkeypatch.setattr("backend.memory.get_unified_memory_service", lambda: service)

    service.consolidate("before branch", layer="L3", persona="knowledge")
    frost = FROSTService()
    snapshot_id = frost.snapshot({"state": "before"})
    frost.branch(snapshot_id, "candidate")
    before_count = service.stats()["memory_vertices"]

    service.consolidate("after branch", layer="L3", persona="knowledge")
    assert service.stats()["memory_vertices"] == before_count + 1

    assert frost.rollback_memory_branch("candidate") is True
    assert service.stats()["memory_vertices"] == before_count


def test_health_memory_stats_uses_unified_memory_service(tmp_path):
    service = UnifiedMemoryService(
        storage_path=tmp_path / "memory_graph.json", auto_load=False
    )
    service.consolidate(
        "health memory",
        layer="L1",
        persona="global",
        trusted=True,
        source_run_id="health-run",
        policy_result="release_authorized",
    )
    test_app = Flask("memory-health-test")
    test_app.extensions["dle_unified_memory_service"] = service

    with test_app.app_context():
        stats = app_module._structured_memory_stats()

    assert stats["status"] == "ok"
    assert stats["memory_vertices"] == 1
    assert stats["memory_edges"] == 0


@pytest.mark.parametrize("existing", [False, True])
def test_trusted_write_failure_preserves_last_approved_state(
    tmp_path, monkeypatch, existing
):
    path = tmp_path / "memory_graph.json"
    service = UnifiedMemoryService(storage_path=path, strict=False)
    service.record_release_commit(content="Already approved", simulation_id="prior")
    before = service.review()
    original = os.replace

    def fail_primary(source, target):
        if target == path:
            raise OSError("trusted write interrupted")
        return original(source, target)

    candidate = "Already approved" if existing else "New candidate"
    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail_primary)
        with pytest.raises(OSError, match="trusted write interrupted"):
            service.record_release_commit(
                content=candidate, simulation_id="interrupted"
            )

    assert service.review() == before
    assert UnifiedMemoryService(storage_path=path, strict=True).review() == before
    service.record_release_commit(content=candidate, simulation_id="interrupted")
    rows = UnifiedMemoryService(storage_path=path, strict=True).review()
    assert [
        row["content"] for row in rows if row["source_run_id"] == "interrupted"
    ] == [candidate]
