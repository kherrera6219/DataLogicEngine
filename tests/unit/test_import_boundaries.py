"""UP-4.8 / UP-7.17 AST import boundary gate and adapter-safety tests for core/."""

from __future__ import annotations

import ast
import io
import re
import tokenize
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from scripts.check_circular_deps import analyze_dependencies
from scripts.find_core_backend_inversions import inspect_file

REPO_ROOT = Path(__file__).resolve().parents[2]
_MARKER = re.compile(r"\binversion[:]ok\b")


def _is_backend_import(node: ast.AST) -> bool:
    if isinstance(node, ast.Import):
        return any(alias.name.split(".")[0] == "backend" for alias in node.names)
    return (
        isinstance(node, ast.ImportFrom)
        and node.level == 0
        and (node.module or "").split(".")[0] == "backend"
    )


def _iter_core_files() -> list[Path]:
    return sorted(
        path
        for path in (REPO_ROOT / "core").rglob("*.py")
        if "__pycache__" not in path.parts
    )


def test_core_has_no_backend_imports_or_inversion_markers():
    violations: list[str] = []
    for path in _iter_core_files():
        rel = path.relative_to(REPO_ROOT).as_posix()
        text = path.read_text(encoding="utf-8-sig")
        for item in inspect_file(path, REPO_ROOT):
            violations.append(
                f"{rel}:{item.line} [{item.status}] {item.statement}".rstrip()
            )
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type == tokenize.COMMENT and _MARKER.search(token.string):
                violations.append(
                    f"{rel}:{token.start[0]} [inversion-marker] {token.string}"
                )
    assert not violations, "core -> backend boundary violations:\n" + "\n".join(
        violations
    )


def test_core_has_no_module_level_backend_imports():
    top_level: list[str] = []
    for path in _iter_core_files():
        rel = path.relative_to(REPO_ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=rel)
        for node in tree.body:
            if isinstance(node, (ast.Import, ast.ImportFrom)) and _is_backend_import(
                node
            ):
                top_level.append(f"{rel}:{node.lineno} {ast.unparse(node)}")
    assert not top_level, "module-level core -> backend imports:\n" + "\n".join(
        top_level
    )


def test_python_import_graph_has_zero_cycles():
    result = analyze_dependencies(REPO_ROOT, ("backend", "core"))
    assert result["parse_errors"] == [], result["parse_errors"]
    assert result["cycle_count"] == 0, result["cycles"]
    assert result["cycles"] == []
    assert result["passed"] is True


def test_core_ports_registry_round_trip_and_missing_error():
    from core.ports import (
        PortNotRegisteredError,
        clear_port,
        register_port,
        resolve_port,
    )

    name = "_test_up_7_17_ephemeral_port"
    clear_port(name)
    with pytest.raises(PortNotRegisteredError) as exc_info:
        resolve_port(name)
    assert isinstance(exc_info.value, ImportError)
    sentinel = object()
    try:
        register_port(name, sentinel)
        assert resolve_port(name) is sentinel
    finally:
        clear_port(name)
    with pytest.raises(PortNotRegisteredError):
        resolve_port(name)


def test_ka_compatibility_adapters_injection_and_fallback():
    from core.engine.ka_engine import KAEngine
    from core.knowledge_algorithm.ka_adapter import KARuntimeBundle
    from core.knowledge_algorithm.ka_loader import KALoader

    fake_definition = SimpleNamespace(
        canonical_id="KA-004",
        name="Test KA",
        purpose="Validate",
        version="1.0.0",
        contract=SimpleNamespace(dependencies=[], version="1.0"),
        implementation=SimpleNamespace(status="implemented", entrypoint="test:run"),
        admission=SimpleNamespace(production_enabled=True),
    )
    fake_result = SimpleNamespace(
        canonical_id="KA-004",
        success=True,
        started_at=SimpleNamespace(isoformat=lambda: "2027-01-01T00:00:00+00:00"),
        completed_at=SimpleNamespace(isoformat=lambda: "2027-01-01T00:00:01+00:00"),
        duration_ms=10.0,
        output={"is_valid": True, "confidence": 0.9},
        error=None,
        trace_id="trace-1",
        model_dump=lambda mode="json", exclude_none=True: {"canonical_id": "KA-004"},
    )
    controller = Mock()
    controller.manifest.resolve_id.return_value = "KA-004"
    controller.list_definitions.return_value = [fake_definition]
    controller.execute.return_value = fake_result
    mode_enum = SimpleNamespace(PRODUCTION="production", EVALUATION="evaluation")
    runtime = KARuntimeBundle(
        controller=controller,
        context_factory=lambda **kw: kw,
        mode_enum=mode_enum,
        request_factory=lambda **kw: kw,
        id_normalizer=lambda raw: f"KA-{int(raw):03d}" if raw.isdigit() else raw,
    )

    engine = KAEngine(runtime=runtime)
    assert engine.execute_algorithm("KA-004", {"query": "ok"})["status"] == "completed"
    loader = KALoader(runtime=runtime)
    assert loader.execute_ka(4, {"query": "ok"})["status"] == "success"
    assert controller.execute.call_count == 2

    default_engine = KAEngine()
    assert default_engine.execute_typed("KA-004", {"query": "validate"}).success is True


def test_frost_storage_adapter_injection_and_fallback():
    from core.system.frost_service import FROSTService

    persister = Mock(
        return_value={
            "bucket": "simulation-artifacts",
            "key": "snap.json",
            "status": "ready",
        }
    )
    error_handler = Mock()
    service = FROSTService(
        artifact_persister=persister,
        object_store_error_handler=error_handler,
    )
    snap_id = service.snapshot({"alpha": 1})
    persister.assert_called_once()
    error_handler.assert_not_called()
    assert service.snapshot_metadata[snap_id]["object_store"]["status"] == "ready"

    failing_persister = Mock(side_effect=RuntimeError("boom"))
    sentinel = RuntimeError("required_object_store_simulation_write_failed")

    def rethrow(exc: Exception, op: str) -> None:
        raise sentinel from exc

    failing_service = FROSTService(
        artifact_persister=failing_persister,
        object_store_error_handler=rethrow,
    )
    with pytest.raises(RuntimeError, match="required_object_store_simulation_write"):
        failing_service.snapshot({"alpha": 2})

    # Verify default lazy imports resolve without error when not overridden.
    default_service = FROSTService(persist_objects=False)
    assert default_service.verify_snapshot(default_service.snapshot({"ok": True}))


def test_mcp_policy_primitives_and_acl_helpers_match_backend():
    from backend.child_environment import helper_environment as backend_helper_env
    from backend.mcp_server.policy import (
        SUPPORTED_MCP_PROTOCOL_VERSION as BACKEND_VERSION,
        redact_sensitive_text as backend_redact,
    )
    from core.mcp.policy_primitives import (
        SUPPORTED_MCP_PROTOCOL_VERSION as CORE_VERSION,
        redact_sensitive_text as core_redact,
    )
    from core.security.windows_acl import helper_environment as core_helper_env

    assert CORE_VERSION == BACKEND_VERSION
    sample = "api_key=sk-secret-123 Authorization: Bearer abc.def_ghi"
    assert core_redact(sample) == backend_redact(sample)
    assert core_helper_env() == backend_helper_env()
