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


def _write_awaiting_trace(
    service, *, content="Unconfirmed candidate", run_id="draft-run"
):
    from backend.governed_execution.knowledge_lifecycle import (
        KnowledgeLifecycleCoordinator,
    )

    coordinator = KnowledgeLifecycleCoordinator(memory_service=service)
    proposal = coordinator.stage_validated_memory(
        content=content,
        session_id="draft-session",
        source_run_id=run_id,
        source_ids=["draft-source"],
        owner_user_id=7,
        principal_id="desktop",
        tenant_id="local",
    )
    coordinator.commit_validated_memory(proposal, awaiting_trace=True)
    return coordinator, proposal


def test_owner_export_and_health_hide_provisional_records_and_links(
    app, authenticated_client, monkeypatch, tmp_path
):
    from core.persona.quad.mathematical_framework import MemoryEdge

    path = tmp_path / "memory.json"
    writer = UnifiedMemoryService(storage_path=path, strict=True)
    approved = writer.record_release_commit(content="Approved", simulation_id="prior")
    working = writer.consolidate("Working", metadata={"session_id": "working"})
    coordinator, proposal = _write_awaiting_trace(writer)
    pending_id = proposal.receipt["vertex_id"]
    for start, end in (
        (approved.vertex_id, working.vertex_id),
        (pending_id, approved.vertex_id),
        (working.vertex_id, pending_id),
    ):
        writer.graph.add_edge(MemoryEdge(start, end, "related"))
    writer.save()

    reader = UnifiedMemoryService(storage_path=path, strict=True)
    monkeypatch.setitem(app.extensions, "dle_unified_memory_service", reader)

    def owner_data(endpoint):
        response = authenticated_client.get(f"/api/v1/memory/{endpoint}")
        assert response.status_code == 200
        return response.get_json()["data"]

    exported = owner_data("export")
    assert {row["content"] for row in exported["vertices"]} == {"Approved", "Working"}
    assert len(exported["edges"]) == 1
    assert exported["edges"][0]["source_id"] == approved.vertex_id
    assert exported["edges"][0]["target_id"] == working.vertex_id
    assert pending_id not in json.dumps(exported)
    assert "draft-" not in json.dumps(exported)
    # The filtered graph still passes the normal import integrity check.
    imported = UnifiedMemoryService(storage_path=tmp_path / "import.json", strict=True)
    imported.load_graph(exported)
    assert len(imported.review(include_working=True)) == 2

    reviewed = owner_data("review?include_working=true")
    with app.app_context():
        health = app_module._structured_memory_stats()
    for stats in (reviewed["stats"], health):
        assert stats["memory_vertices"] == len(reviewed["items"]) == 2
        assert stats["memory_edges"] == 1

    coordinator.confirm_validated_memory(proposal)
    assert reader.stats()["memory_vertices"] == 3
    released = owner_data("export")
    assert pending_id in {row["vertex_id"] for row in released["vertices"]}
    assert len(released["edges"]) == reader.stats()["memory_edges"] == 3


@pytest.mark.parametrize("reader_method", ["stats", "export_graph"])
def test_preopened_readers_follow_other_writer_trace_decision(tmp_path, reader_method):
    path = tmp_path / "memory.json"
    writer = UnifiedMemoryService(storage_path=path, strict=True)
    reader = UnifiedMemoryService(storage_path=path, strict=True)

    def visible_count():
        if reader_method == "stats":
            return reader.stats()["memory_vertices"]
        return len(reader.export_graph()["vertices"])

    coordinator, proposal = _write_awaiting_trace(writer)
    assert visible_count() == 0
    coordinator.confirm_validated_memory(proposal)
    assert visible_count() == 1
    assert writer.delete(proposal.receipt["vertex_id"])
    assert visible_count() == 0


@pytest.mark.parametrize("restore", ["checkpoint", "backup", "damaged_primary"])
def test_recovery_keeps_pending_record_hidden_but_confirmable(tmp_path, restore):
    path = tmp_path / "memory.json"
    writer = UnifiedMemoryService(storage_path=path, strict=True)
    coordinator, proposal = _write_awaiting_trace(writer)
    writer.checkpoint("pending")
    writer.save()

    if restore == "checkpoint":
        assert writer.restore("pending")
    elif restore == "backup":
        assert writer.recover_from_backup()["memory_vertices"] == 0
    else:
        path.write_text("{corrupt", encoding="utf-8")
    reader = UnifiedMemoryService(storage_path=path, strict=True)
    assert reader.stats()["memory_vertices"] == 0
    assert reader.export_graph()["vertices"] == []
    assert reader.review(include_working=True) == []

    coordinator.confirm_validated_memory(proposal)
    reloaded = UnifiedMemoryService(storage_path=path, strict=True)
    assert [row["source_run_id"] for row in reloaded.review()] == ["draft-run"]


def test_lifecycle_quarantine_without_flag_hides_working_record(tmp_path):
    service = UnifiedMemoryService(storage_path=tmp_path / "memory.json", strict=True)
    service.consolidate(
        "Isolated working memory",
        metadata={"session_id": "s", "lifecycle_state": "quarantined"},
    )
    assert service.recall("Isolated working memory", context={"session_id": "s"}) == []
    assert service.review(include_working=True) == []
    assert service.stats()["memory_vertices"] == 0
    assert service.export_graph()["vertices"] == []


@pytest.mark.parametrize("outcome", ["confirm", "withdraw"])
def test_resolving_one_proposal_keeps_its_neighbor_pending(tmp_path, outcome):
    path = tmp_path / "memory.json"
    first = UnifiedMemoryService(storage_path=path, strict=True)
    second = UnifiedMemoryService(storage_path=path, strict=True)
    coordinator, proposal = _write_awaiting_trace(first)
    other, neighbor = _write_awaiting_trace(
        second, content="Separate fact", run_id="other-run"
    )

    expected = set()
    if outcome == "confirm":
        coordinator.confirm_validated_memory(proposal)
        expected.add("draft-run")
    else:
        assert coordinator.rollback_validated_memory(proposal)
    reopened = UnifiedMemoryService(storage_path=path, strict=True)
    assert reopened.stats()["memory_vertices"] == len(expected)
    assert {
        item["metadata"]["source_run_id"]
        for item in reopened.export_graph()["vertices"]
    } == expected
    other.confirm_validated_memory(neighbor)
    assert {row["source_run_id"] for row in reopened.review()} == expected | {
        "other-run"
    }


def test_delete_matching_atomically_updates_primary_and_backup_hashes(tmp_path):
    from core.persona.quad.mathematical_framework import MemoryEdge

    path = tmp_path / "memory_graph.json"
    backup = path.with_suffix(path.suffix + ".bak")
    service = UnifiedMemoryService(storage_path=path, auto_load=False, strict=True)
    v1 = service.record_release_commit(
        content="delete me",
        simulation_id="sim-del",
        metadata={"owner_user_id": "alice"},
    )
    v2 = service.record_release_commit(
        content="keep me",
        simulation_id="sim-keep",
        metadata={"owner_user_id": "bob"},
    )
    service.graph.add_edge(MemoryEdge(v1.vertex_id, v2.vertex_id, "related"))
    service.save()
    service.save()

    def _predicate(vertex):
        return (vertex.get("metadata") or {}).get("owner_user_id") == "alice"

    assert service.count_matching(_predicate) == 1
    assert service.delete_matching(_predicate) == 2
    assert service.count_matching(_predicate) == 0

    for copy_path in (path, backup):
        payload = json.loads(copy_path.read_text(encoding="utf-8"))
        assert payload["integrity_sha256"] == UnifiedMemoryService._payload_sha256(
            payload
        )
        assert [row["vertex_id"] for row in payload["vertices"]] == [v2.vertex_id]
        assert payload["edges"] == []

    path.write_text("{corrupt", encoding="utf-8")
    recovered = UnifiedMemoryService(storage_path=path, auto_load=True, strict=True)
    assert list(recovered.graph.vertices.keys()) == [v2.vertex_id]


def test_unified_memory_defaults_to_strict_mode(tmp_path):
    path = tmp_path / "memory_graph.json"
    service = UnifiedMemoryService(storage_path=path, auto_load=False)
    assert service.strict is True

    path.write_text("{corrupt-json", encoding="utf-8")
    with pytest.raises(ValueError):
        UnifiedMemoryService(storage_path=path, auto_load=True)

    tampered = {
        "version": UnifiedMemoryService.SCHEMA_VERSION,
        "saved_at": "2026-01-01T00:00:00+00:00",
        "last_recall_timestamp": None,
        "vertices": [],
        "edges": [],
        "integrity_sha256": "0" * 64,
    }
    path.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(ValueError, match="unified_memory_integrity_invalid"):
        UnifiedMemoryService(storage_path=path, auto_load=True)


def test_unified_memory_redacts_secrets_and_pii_before_writing_json(tmp_path):
    path = tmp_path / "memory_graph.json"
    backup = path.with_suffix(path.suffix + ".bak")
    service = UnifiedMemoryService(storage_path=path, auto_load=False)

    secret_openai = "sk-" + "proj-" + "AbCdEfGhIjKlMnOpQrStUvWx"
    secret_aws = "AK" + "IA" + "IOSFODNN7EXAMPLE"
    secret_email = "alice@example.com"
    secret_ssn = "123-45-6789"
    content = (
        f"key={secret_openai} aws={secret_aws} email={secret_email} ssn={secret_ssn}"
    )

    vertex = service.record_release_commit(
        content=content,
        simulation_id="sim-redact",
        metadata={
            "owner_user_id": "owner-1",
            "note": f"contact {secret_email}",
        },
        principal_scope="org-alpha",
    )
    service.save()
    service.save()

    assert secret_openai not in vertex.content
    assert secret_aws not in vertex.content
    assert secret_email not in vertex.content
    assert secret_ssn not in vertex.content

    for copy_path in (path, backup):
        raw = copy_path.read_text(encoding="utf-8")
        assert secret_openai not in raw
        assert secret_aws not in raw
        assert secret_email not in raw
        assert secret_ssn not in raw
        assert "[REDACTED_SECRET]" in raw
        parsed = json.loads(raw)
        assert parsed["integrity_sha256"] == UnifiedMemoryService._payload_sha256(
            parsed
        )

    reloaded = UnifiedMemoryService(storage_path=path, auto_load=True)
    assert reloaded.stats()["memory_vertices"] == 1


def test_unified_memory_enforces_principal_scope_fail_closed(tmp_path):
    path = tmp_path / "memory_graph.json"
    service = UnifiedMemoryService(storage_path=path, auto_load=False)

    with pytest.raises(ValueError, match="unified_memory_principal_scope_invalid"):
        service.consolidate("bad", principal_scope="   ")
    with pytest.raises(ValueError, match="unified_memory_principal_scope_invalid"):
        service.recall("bad", principal_scope="")
    with pytest.raises(ValueError, match="unified_memory_scope_mismatch"):
        service.consolidate(
            "conflict",
            metadata={"owner_user_id": "alice"},
            principal_scope={"owner_user_id": "bob"},
        )
    with pytest.raises(ValueError, match="unified_memory_scope_mismatch"):
        service.recall(
            "conflict",
            context={"owner_user_id": "alice"},
            principal_scope={"owner_user_id": "bob"},
        )

    v_alice = service.record_release_commit(
        content="alpha quarterly compliance note",
        simulation_id="sim-alice",
        metadata={"owner_user_id": "alice"},
        principal_scope="tenant-a",
    )
    service.record_release_commit(
        content="alpha quarterly compliance note",
        simulation_id="sim-unscoped",
    )

    # Scoped recall excludes unscoped and cross-principal records.
    alice_hits = service.recall(
        "alpha quarterly compliance note",
        context={"owner_user_id": "alice"},
        principal_scope="tenant-a",
    )
    assert [v.vertex_id for v in alice_hits] == [v_alice.vertex_id]
    assert (
        service.recall(
            "alpha quarterly compliance note",
            context={"owner_user_id": "alice"},
            principal_scope="tenant-b",
        )
        == []
    )
    assert (
        service.recall(
            "alpha quarterly compliance note",
            principal_scope="tenant-b",
        )
        == []
    )
    alice_full_scope = {"owner_user_id": "alice", "principal_scope": "tenant-a"}
    # Omitting owner_user_id must fail closed (no partial-scope bypass).
    assert service.review(principal_scope="tenant-a") == []
    assert [
        row["vertex_id"] for row in service.review(principal_scope=alice_full_scope)
    ] == [v_alice.vertex_id]
    assert service.review(principal_scope="tenant-b") == []
    assert [
        row["vertex_id"]
        for row in service.export_graph(principal_scope=alice_full_scope)["vertices"]
    ] == [v_alice.vertex_id]

    with pytest.raises(ValueError, match="unified_memory_scope_mismatch"):
        service.delete(v_alice.vertex_id, principal_scope="tenant-b")
    with pytest.raises(ValueError, match="unified_memory_scope_mismatch"):
        service.delete(v_alice.vertex_id, principal_scope="tenant-a")
    assert service.delete(v_alice.vertex_id, principal_scope=alice_full_scope) is True

    # Working memory isolation prevents cross-scope consolidation overwrites.
    w_a = service.consolidate(
        "shared working phrase",
        metadata={"session_id": "s1", "owner_user_id": "alice"},
        principal_scope="tenant-a",
    )
    w_b = service.consolidate(
        "shared working phrase",
        metadata={"session_id": "s1", "owner_user_id": "bob"},
        principal_scope="tenant-b",
    )
    assert w_a.vertex_id != w_b.vertex_id


def test_unified_memory_envelope_encryption_roundtrip_and_ntfs_acl(tmp_path):
    from backend.security.encryption_manager import CryptographyAESGCMProvider

    path = tmp_path / "memory_graph.json"
    backup = path.with_suffix(path.suffix + ".bak")
    key = os.urandom(32)
    secret_content = "confidential encrypted memory payload 987654"
    service = UnifiedMemoryService(
        storage_path=path,
        auto_load=False,
        strict=True,
        encryption_key=key,
        crypto_provider=CryptographyAESGCMProvider(),
        principal_scope="org-secure",
    )
    vertex = service.record_release_commit(
        content=secret_content,
        simulation_id="enc-run-1",
        metadata={"owner_user_id": "alice"},
    )
    service.save()

    for artifact in (path, backup):
        raw = artifact.read_text(encoding="utf-8")
        assert secret_content not in raw
        assert "enc-run-1" not in raw
        envelope = json.loads(raw)
        assert envelope["envelope"] == "dle-memory-aead-v1"
        assert envelope["alg"] == "AES-256-GCM"
        assert envelope["schema_version"] == UnifiedMemoryService.SCHEMA_VERSION
        if os.name == "nt":
            from backend.security.windows_acl import verify_restricted_user_acl

            assert verify_restricted_user_acl(artifact) is True

    reloaded = UnifiedMemoryService(
        storage_path=path,
        auto_load=True,
        strict=True,
        encryption_key=key,
        principal_scope="org-secure",
    )
    assert [row["vertex_id"] for row in reloaded.review()] == [vertex.vertex_id]
    assert reloaded.review()[0]["content"] == secret_content

    # Delete matching updates both encrypted primary and encrypted backup.
    assert (
        reloaded.delete_matching(
            lambda v: (v.get("metadata") or {}).get("owner_user_id") == "alice"
        )
        == 1
    )
    assert reloaded.review() == []
    path.write_text("{corrupt", encoding="utf-8")
    recovered = UnifiedMemoryService(
        storage_path=path,
        auto_load=True,
        strict=True,
        encryption_key=key,
        principal_scope="org-secure",
    )
    assert recovered.review() == []


def test_unified_memory_envelope_fails_closed_on_key_aad_and_tamper(tmp_path):
    import base64
    import shutil

    path = tmp_path / "memory_graph.json"
    key = os.urandom(32)
    wrong_key = os.urandom(32)
    if wrong_key == key:
        wrong_key = bytes(b ^ 0xFF for b in key)

    service = UnifiedMemoryService(
        storage_path=path,
        auto_load=False,
        strict=True,
        encryption_key=key,
        principal_scope="tenant-alpha",
    )
    service.record_release_commit(
        content="bound encrypted memory", simulation_id="sim-bound"
    )
    service.save()  # Creates valid encrypted .bak.

    # Invalid key lengths/formats fail closed at construction.
    with pytest.raises(ValueError, match="unified_memory_encryption_key_invalid"):
        UnifiedMemoryService(
            storage_path=path, auto_load=False, encryption_key=b"short"
        )
    with pytest.raises(ValueError, match="unified_memory_encryption_key_invalid"):
        UnifiedMemoryService(
            storage_path=path, auto_load=False, encryption_key="not-a-valid-key"
        )

    # Opening encrypted file without a key fails closed.
    with pytest.raises(ValueError, match="unified_memory_encryption_key_required"):
        UnifiedMemoryService(storage_path=path, auto_load=True, strict=False)

    # Wrong key fails closed.
    with pytest.raises(ValueError, match="unified_memory_encryption_auth_failed"):
        UnifiedMemoryService(
            storage_path=path,
            auto_load=True,
            strict=False,
            encryption_key=wrong_key,
            principal_scope="tenant-alpha",
        )

    # Mismatched principal_scope AAD fails closed.
    with pytest.raises(ValueError, match="unified_memory_encryption_aad_mismatch"):
        UnifiedMemoryService(
            storage_path=path,
            auto_load=True,
            strict=False,
            encryption_key=key,
            principal_scope="tenant-beta",
        )

    # Omitted principal_scope AAD fails closed.
    with pytest.raises(ValueError, match="unified_memory_encryption_aad_mismatch"):
        UnifiedMemoryService(
            storage_path=path,
            auto_load=True,
            strict=False,
            encryption_key=key,
        )

    # Copied to a different file_path fails AAD binding.
    swapped = tmp_path / "other_memory_graph.json"
    shutil.copy2(path, swapped)
    with pytest.raises(ValueError, match="unified_memory_encryption_aad_mismatch"):
        UnifiedMemoryService(
            storage_path=swapped,
            auto_load=True,
            strict=False,
            encryption_key=key,
            principal_scope="tenant-alpha",
        )

    # Mismatched schema_version fails closed.
    envelope = json.loads(path.read_text(encoding="utf-8"))
    bad_schema = dict(envelope, schema_version=99)
    path.write_text(json.dumps(bad_schema), encoding="utf-8")
    with pytest.raises(ValueError, match="unified_memory_schema_version_incompatible"):
        UnifiedMemoryService(
            storage_path=path,
            auto_load=True,
            strict=False,
            encryption_key=key,
            principal_scope="tenant-alpha",
        )

    # Tampered ciphertext fails closed WITHOUT falling back to valid .bak.
    ct = bytearray(base64.b64decode(envelope["ciphertext"], validate=True))
    ct[-1] ^= 0x01
    bad_ct = dict(envelope, ciphertext=base64.b64encode(bytes(ct)).decode("ascii"))
    path.write_text(json.dumps(bad_ct), encoding="utf-8")
    with pytest.raises(ValueError, match="unified_memory_encryption_auth_failed"):
        UnifiedMemoryService(
            storage_path=path,
            auto_load=True,
            strict=False,
            encryption_key=key,
            principal_scope="tenant-alpha",
        )

    # Plaintext fixture rejected when encryption key is configured.
    legacy_path = tmp_path / "legacy_memory_graph.json"
    legacy = UnifiedMemoryService(storage_path=legacy_path, auto_load=False)
    legacy.record_release_commit(content="legacy note", simulation_id="sim-legacy")
    with pytest.raises(ValueError, match="unified_memory_encryption_required"):
        UnifiedMemoryService(
            storage_path=legacy_path,
            auto_load=True,
            strict=False,
            encryption_key=key,
        )

    # Clean read compatibility for legacy unencrypted fixtures when unconfigured.
    loaded_legacy = UnifiedMemoryService(storage_path=legacy_path, auto_load=True)
    assert [row["source_run_id"] for row in loaded_legacy.review()] == ["sim-legacy"]


def test_unified_memory_accepts_hex_and_base64_env_key_and_custom_provider(
    tmp_path, monkeypatch
):
    import base64
    from backend.security.encryption_manager import CryptographyAESGCMProvider

    class RecordingProvider(CryptographyAESGCMProvider):
        def __init__(self):
            self.encrypt_calls = 0
            self.decrypt_calls = 0

        @property
        def name(self) -> str:
            return "recording-test-aes-256-gcm"

        def encrypt_aead(self, key, nonce, plaintext, associated_data):
            self.encrypt_calls += 1
            return super().encrypt_aead(key, nonce, plaintext, associated_data)

        def decrypt_aead(self, key, nonce, ciphertext, associated_data):
            self.decrypt_calls += 1
            return super().decrypt_aead(key, nonce, ciphertext, associated_data)

    raw_key = os.urandom(32)
    monkeypatch.setenv("DLE_MEMORY_ENCRYPTION_KEY", raw_key.hex())
    monkeypatch.setenv("DLE_MEMORY_PRINCIPAL_SCOPE", "env-scope")

    path = tmp_path / "env_memory.json"
    provider = RecordingProvider()
    writer = UnifiedMemoryService(
        storage_path=path, auto_load=False, crypto_provider=provider
    )
    writer.record_release_commit(content="env secret", simulation_id="sim-env")
    assert provider.encrypt_calls == 1

    monkeypatch.setenv(
        "DLE_MEMORY_ENCRYPTION_KEY", base64.urlsafe_b64encode(raw_key).decode("ascii")
    )
    reader = UnifiedMemoryService(
        storage_path=path, auto_load=True, crypto_provider=provider
    )
    assert provider.decrypt_calls == 1
    assert [row["source_run_id"] for row in reader.review()] == ["sim-env"]
