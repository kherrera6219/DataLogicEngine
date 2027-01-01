"""Verify the canonical single-manifest, single-controller runtime boundary."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.knowledge_algorithms.manifest import KAManifest, load_manifest
from backend.knowledge_algorithms.selection import ManifestKASelector
from scripts.build_ka_selector_fixtures import build_fixture
from scripts.build_ka_runtime_manifest import (
    DEFAULT_OUTPUT_PATH,
    SDK_OUTPUT_PATH,
    TYPESCRIPT_OUTPUT_PATH,
    build_manifest,
    json_text,
    typescript_text,
)

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_EVIDENCE_PATH = (
    ROOT
    / "reports"
    / "production-readiness"
    / "2026"
    / "phase-19"
    / "ka-runtime-authority-current.json"
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _verify_entrypoints(
    manifest_entries: dict[str, Any],
) -> tuple[list[str], dict[str, int]]:
    errors: list[str] = []
    source_owners: dict[str, str] = {}
    adapter_counts: dict[str, int] = {}
    for canonical_id, definition in manifest_entries.items():
        implementation = definition.implementation
        entrypoint = implementation.entrypoint
        if entrypoint is None:
            continue
        source = str(implementation.source)
        prior_owner = source_owners.setdefault(source, canonical_id)
        if prior_owner != canonical_id:
            errors.append(
                f"{source}: implementation owned by both "
                f"{prior_owner} and {canonical_id}"
            )
        path = ROOT / source
        if not path.is_file():
            errors.append(f"{canonical_id}: missing implementation {source}")
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=source)
        except (OSError, UnicodeDecodeError, SyntaxError) as exc:
            errors.append(f"{canonical_id}: unreadable implementation: {exc}")
            continue
        functions = {
            node.name
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        classes = {
            node.name: {
                child.name
                for child in node.body
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
            }
            for node in tree.body
            if isinstance(node, ast.ClassDef)
        }
        adapter_counts[entrypoint.adapter] = (
            adapter_counts.get(entrypoint.adapter, 0) + 1
        )
        if entrypoint.adapter == "module_run":
            if entrypoint.callable not in functions:
                errors.append(f"{canonical_id}: missing function {entrypoint.callable}")
        elif entrypoint.adapter == "class_execute":
            methods = classes.get(entrypoint.class_name or "", set())
            if entrypoint.callable not in methods:
                errors.append(
                    f"{canonical_id}: missing "
                    f"{entrypoint.class_name}.{entrypoint.callable}"
                )
        else:
            errors.append(f"{canonical_id}: unsupported adapter {entrypoint.adapter}")
    return errors, adapter_counts


def _verify_runtime_boundaries() -> list[str]:
    errors: list[str] = []
    canonical_module = "from backend.knowledge_algorithms.controller import"
    adapter_module = ROOT / "core" / "knowledge_algorithm" / "ka_adapter.py"
    adapter_text = adapter_module.read_text(encoding="utf-8")
    core_ports_module = ROOT / "backend" / "core_ports.py"
    core_ports_text = core_ports_module.read_text(encoding="utf-8")
    delegates_via_direct_import = canonical_module in adapter_text and (
        "CanonicalKAController" in adapter_text or "get_ka_controller" in adapter_text
    )
    delegates_via_port = (
        'resolve_port("ka_runtime")' in adapter_text
        and 'register_port("ka_runtime", _load_ka_runtime)' in core_ports_text
        and "backend.knowledge_algorithms.controller" in core_ports_text
        and (
            "CanonicalKAController" in core_ports_text
            or "get_ka_controller" in core_ports_text
        )
    )
    if not (delegates_via_direct_import or delegates_via_port):
        errors.append(
            "core/knowledge_algorithm/ka_adapter.py: "
            "does not delegate to CanonicalKAController"
        )
    for forbidden in ("importlib.import_module", "yaml.safe_load", ".rglob("):
        if forbidden in adapter_text:
            errors.append(
                f"core/knowledge_algorithm/ka_adapter.py: "
                f"private runtime marker remains: {forbidden}"
            )

    adapters = (
        ROOT / "core" / "engine" / "ka_engine.py",
        ROOT / "core" / "knowledge_algorithm" / "ka_loader.py",
    )
    for path in adapters:
        text = path.read_text(encoding="utf-8")
        delegates_direct = canonical_module in text and "CanonicalKAController" in text
        delegates_via_adapter = (
            "from core.knowledge_algorithm.ka_adapter import" in text
            and "load_default_ka_runtime" in text
        )
        if not (delegates_direct or delegates_via_adapter):
            errors.append(
                f"{path.relative_to(ROOT).as_posix()}: "
                "does not delegate to CanonicalKAController"
            )
        for forbidden in ("importlib.import_module", "yaml.safe_load", ".rglob("):
            if forbidden in text:
                errors.append(
                    f"{path.relative_to(ROOT).as_posix()}: "
                    f"private runtime marker remains: {forbidden}"
                )

    sdk_handler_path = (
        ROOT / "sdk" / "UKG_Python_SDK" / "ukg_sdk" / "ka" / "handlers.py"
    )
    if sdk_handler_path.exists():
        errors.append("SDK private KA handler module still exists")
    builtins_path = sdk_handler_path.with_name("builtins.py")
    if "def ka_" in builtins_path.read_text(encoding="utf-8"):
        errors.append("SDK builtins still contains private KA implementations")
    for path in (ROOT / "backend" / "knowledge_algorithms").glob("*.py"):
        if "ukg_sdk.ka.handlers" in path.read_text(encoding="utf-8", errors="replace"):
            errors.append(
                f"{path.relative_to(ROOT).as_posix()}: "
                "imports the removed SDK handler runtime"
            )
    return errors


OBSERVATIONS = ROOT / "reports/evals/algorithm_observations.json"
QUALIFICATION = (
    ROOT / "reports/production-readiness/2026/phase-19/ka-qualification-matrix.json"
)
STANDARD_TEST = (
    "tests/governed_execution/test_orchestrator.py::"
    "test_l10_redacts_pii_without_returning_sensitive_trace_data"
)
SAMPLES = (
    "tests/knowledge_algorithms/test_phase19_per_ka_semantics.py",
    "tests/integration/phase19",
    STANDARD_TEST,
    "tests/governed_execution/test_orchestrator.py::"
    "test_evidence_dsqp_and_ka_are_causal_and_trace_matches_execution",
    "tests/governed_execution/test_stage2_ingestion.py::test_ingested_pair",
)


class _Call(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, str_min_length=1, allow_inf_nan=False
    )

    canonical_id: str
    test: str
    workflow: str
    run: str
    controller_trace: str
    controller_state: Literal["succeeded"]
    mode: Literal["production"]
    duration_ms: float = Field(ge=0)
    controller_effect_count: int = Field(ge=0)


class _Execution(_Call):
    plan: str
    plan_valid: Literal[True]
    selection_reason: str
    execution_trace: str
    states: list[str]


class _Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    canonical_id: str
    semantic: _Call | None
    default: _Execution | None
    conditional: _Execution | None


class _Snapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    digests: dict[str, str]
    passed: list[str]
    rows: list[_Observation]


def _digests(manifest: KAManifest) -> dict[str, str]:
    """Hash inputs using LF so the evidence survives a Windows checkout."""
    sources = {
        ROOT / str(entry.implementation.source)
        for entry in manifest.entries.values()
        if entry.implementation.source
    }
    sources.update({QUALIFICATION, DEFAULT_OUTPUT_PATH, ROOT / "tests/conftest.py"})
    sources.update(
        ROOT / sample.split("::")[0]
        for sample in SAMPLES
        if "::" in sample or sample.endswith(".py")
    )
    sources.update((ROOT / "tests/integration/phase19").glob("*.py"))
    for package, files in {
        "knowledge_algorithms": ("controller", "manifest", "selection", "contracts"),
        "governed_execution": (
            "orchestrator",
            "ten_layers",
            "refinement",
            "knowledge_lifecycle",
            "extended_subsystems",
        ),
    }.items():
        sources.update(ROOT / "backend" / package / f"{name}.py" for name in files)
    return {
        path.relative_to(ROOT).as_posix(): hashlib.sha256(
            path.read_text(encoding="utf-8").encode("utf-8")
        ).hexdigest()
        for path in sorted(sources)
    }


def _validate_execution(execution: _Execution, default: bool, passed: set[str]) -> None:
    expected = ["planned", "candidate", "selected", "admitted", "executing", "executed"]
    if "dependency" in execution.states:
        expected.insert(2, "dependency")
    if "effect_proposed" in execution.states:
        expected.append("effect_proposed")
    if (
        execution.states != expected
        or execution.execution_trace != execution.controller_trace
        or execution.test not in passed
        or default != (execution.test == STANDARD_TEST)
        or execution.workflow == "cp19_k_semantic_qualification"
    ):
        raise ValueError(f"unsupported execution claim in {execution.test}")


def classify_usage(manifest: KAManifest, raw: dict[str, Any]) -> dict[str, Any]:
    """Recompute reachability, independently of the saved controller observations."""
    snapshot = _Snapshot.model_validate(raw)
    records = {row.canonical_id: row for row in snapshot.rows}
    if records.keys() != manifest.entries.keys() or len(records) != len(snapshot.rows):
        raise ValueError("missing, duplicate or unknown observation ID")
    if snapshot.digests != _digests(manifest):
        raise ValueError("stale or incomplete source evidence")
    passed = set(snapshot.passed)
    if STANDARD_TEST not in passed or len(passed) != len(snapshot.passed):
        raise ValueError("missing standard workflow or duplicate test reference")
    targets = json.loads(QUALIFICATION.read_text(encoding="utf-8"))[
        "canonical_capabilities"
    ]
    if (
        len(targets) != len(records)
        or {row["canonical_id"] for row in targets} != records.keys()
    ):
        raise ValueError("missing or duplicate CP19-K target")
    selector = ManifestKASelector(manifest)
    rows = []
    for target in targets:
        key = target["canonical_id"]
        definition = manifest.entries[key]
        observation = records[key]
        refs = target["evidence"]
        semantic_test = refs["semantic_test"]["reference"]
        owner = refs["owning_path_test"]["reference"]
        effect_test = refs["effect_review"]["reference"]
        if (
            any(test not in passed for test in (owner, semantic_test) if test)
            or not (owner and semantic_test)
            or (effect_test and effect_test not in passed)
        ):
            raise ValueError(f"{key}: missing test evidence")
        fixture = build_fixture(key)
        plan = selector.plan(fixture["positive_selector"]["request"])
        reachable = bool(plan.valid and key in plan.selected_ids)
        if any(
            call and call.canonical_id != key
            for call in (
                observation.semantic,
                observation.default,
                observation.conditional,
            )
        ):
            raise ValueError(f"{key}: cross-ID evidence")
        if observation.semantic and observation.semantic.test != semantic_test:
            raise ValueError(f"{key}: wrong semantic test")
        for default, execution in (
            (True, observation.default),
            (False, observation.conditional),
        ):
            if execution:
                _validate_execution(execution, default, passed)
                if not default and (
                    execution.test != owner
                    and execution.test.split("::")[0] != owner.split("::")[0]
                ):
                    raise ValueError(f"{key}: wrong owning workflow")
        if not definition.implementation.entrypoint:
            usage = "unavailable"
        elif not definition.admission.production_enabled:
            usage = "disabled"
        elif observation.default:
            usage = "live-default"
        elif observation.conditional:
            usage = "conditional"
        elif reachable:
            usage = "selector-reachable"
        else:
            usage = "implemented-untested"
        if usage in {"unavailable", "disabled"} and (
            observation.default or observation.conditional or observation.semantic
        ):
            raise ValueError(f"{key}: execution claimed for {usage} entry")
        rows.append(
            {
                **observation.model_dump(),
                "name": target["name"],
                "stage": target["stage"],
                "owner": target["primary_owner"],
                "usage": usage,
                "selector_reachable": reachable,
                "selector_mode": fixture["positive_selector"]["request"]["mode"],
                "selector_reason": plan.entries[key].reason,
                "semantic_test": semantic_test,
                "owning_path_test": owner,
                "effect_class": target["effect_class"],
                "effect_port": target["effect_port"],
                "effect_test": effect_test,
                "committed_effect": "unverified",
                "installed": "unverified",
                "budget_ms": target["performance_budget_ms"],
            }
        )
    return {
        "revision": snapshot.revision,
        "passed_tests": len(passed),
        "counts": dict(Counter(row["usage"] for row in rows)),
        "rows": rows,
    }


class _Observer:
    """Observe a single serial pytest run, including shared owner fixtures."""

    def __init__(self) -> None:
        self.test = ""
        self.passed: set[str] = set()
        self.invalid: set[str] = set()
        self.calls: dict[tuple[str, str, str, str], dict[str, Any]] = {}
        self.plans: dict[str, Any] = {}
        self.executions: dict[str, list[dict[str, Any]]] = {}

    def pytest_runtest_setup(self, item: Any) -> None:
        self.test = item.nodeid

    def pytest_runtest_logreport(self, report: Any) -> None:
        if not report.passed or hasattr(report, "wasxfail"):
            self.invalid.add(report.nodeid)
        elif report.when == "call":
            self.passed.add(report.nodeid)

    def instrument(self, patch: Any) -> None:
        from backend.knowledge_algorithms.controller import CanonicalKAController
        from backend.knowledge_algorithms.selection import KAPlanExecutor

        controller = CanonicalKAController.execute
        selector = ManifestKASelector.plan
        executor = KAPlanExecutor.execute

        def call(instance: Any, request: Any, *args: Any, **kwargs: Any) -> Any:
            result = controller(instance, request, *args, **kwargs)
            if result.success and hasattr(request, "context"):
                self.calls[
                    self.test, result.run_id, result.canonical_id, result.trace_id
                ] = {
                    "test": self.test,
                    "workflow": request.context.workflow,
                    "run": result.run_id,
                    "canonical_id": result.canonical_id,
                    "controller_trace": result.trace_id,
                    "controller_state": result.state.value,
                    "mode": request.mode.value,
                    "duration_ms": result.duration_ms,
                    "controller_effect_count": len(result.effects),
                }
            return result

        def select(instance: Any, request: Any, *args: Any, **kwargs: Any) -> Any:
            plan = selector(instance, request, *args, **kwargs)
            if plan.valid:
                self.plans[plan.plan_id] = plan
            return plan

        async def execute(
            instance: Any, plan: Any, request: Any, *args: Any, **kwargs: Any
        ) -> Any:
            report = await executor(instance, plan, request, *args, **kwargs)
            if (
                report.status.value != "succeeded"
                or self.plans.get(report.plan_id) is not plan
            ):
                return report
            for key in plan.selected_ids:
                events = report.traces[key].events
                terminal = next(
                    (event for event in events if event.state.value == "executed"), None
                )
                if (
                    not terminal
                    or terminal.result_trace_id != report.results[key].trace_id
                ):
                    continue
                observed = self.calls.get(
                    (self.test, report.run_id, key, terminal.result_trace_id)
                )
                if (
                    observed
                    and observed["workflow"] == request.context.workflow
                    and report.run_id == plan.run_id
                ):
                    self.executions.setdefault(key, []).append(
                        {
                            **observed,
                            "plan": plan.plan_id,
                            "plan_valid": plan.valid,
                            "selection_reason": plan.entries[key].reason,
                            "execution_trace": terminal.result_trace_id,
                            "states": [event.state.value for event in events],
                        }
                    )
            return report

        patch.setattr(CanonicalKAController, "execute", call)
        patch.setattr(ManifestKASelector, "plan", select)
        patch.setattr(KAPlanExecutor, "execute", execute)

    def snapshot(self, revision: str) -> dict[str, Any]:
        targets = json.loads(QUALIFICATION.read_text(encoding="utf-8"))[
            "canonical_capabilities"
        ]
        rows = []
        for target in targets:
            key = target["canonical_id"]
            semantic = target["evidence"]["semantic_test"]["reference"]
            owner = target["evidence"]["owning_path_test"]["reference"]
            examples = self.executions.get(key, [])
            # A module-scoped fixture can run during setup of the first sibling test.
            conditional = next(
                (event for event in examples if event["test"] == owner), None
            )
            if not conditional:
                conditional = next(
                    (
                        event
                        for event in examples
                        if event["test"].split("::")[0] == owner.split("::")[0]
                    ),
                    None,
                )
            rows.append(
                {
                    "canonical_id": key,
                    "semantic": next(
                        (
                            v
                            for (test, _, ka, _), v in self.calls.items()
                            if test == semantic and ka == key
                        ),
                        None,
                    ),
                    "conditional": conditional,
                    "default": next(
                        (event for event in examples if event["test"] == STANDARD_TEST),
                        None,
                    ),
                }
            )
        return {
            "revision": revision,
            "digests": _digests(load_manifest()),
            "passed": sorted(self.passed),
            "rows": rows,
        }


def capture_usage(revision: str, output: Path) -> None:
    """Explicit, offline-only regeneration. Normal verification never starts pytest."""
    import pytest

    observer = _Observer()
    with pytest.MonkeyPatch.context() as patch:
        observer.instrument(patch)
        result = pytest.main(
            [*SAMPLES, "--no-cov", "-q", "--tb=short", "-rE"], plugins=[observer]
        )
    if result or observer.invalid:
        raise ValueError(
            f"observation suite failed or skipped: {result}, {sorted(observer.invalid)}"
        )
    snapshot = observer.snapshot(revision)
    classify_usage(load_manifest(), snapshot)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(snapshot, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


def verify() -> dict[str, Any]:
    errors: list[str] = []
    expected = build_manifest()
    expected_json = json_text(expected)
    expected_typescript = typescript_text(expected)
    output_expectations = {
        DEFAULT_OUTPUT_PATH: expected_json,
        SDK_OUTPUT_PATH: expected_json,
        TYPESCRIPT_OUTPUT_PATH: expected_typescript,
    }
    for path, content in output_expectations.items():
        if not path.is_file():
            errors.append(
                f"{path.relative_to(ROOT).as_posix()}: generated catalog missing"
            )
        elif path.read_text(encoding="utf-8") != content:
            errors.append(
                f"{path.relative_to(ROOT).as_posix()}: generated catalog stale"
            )

    manifest = load_manifest(DEFAULT_OUTPUT_PATH)
    entrypoint_errors, adapter_counts = _verify_entrypoints(manifest.entries)
    errors.extend(entrypoint_errors)
    errors.extend(_verify_runtime_boundaries())

    implemented = sum(
        definition.implementation.entrypoint is not None
        for definition in manifest.entries.values()
    )
    missing = manifest.capability_count - implemented
    if manifest.capability_count != 213:
        errors.append(
            f"expected 213 canonical capabilities, got {manifest.capability_count}"
        )
    if implemented + missing != manifest.capability_count:
        errors.append(
            "implementation accounting does not equal the canonical "
            f"capability count: {implemented} + {missing}"
        )
    if implemented < 132:
        errors.append(
            f"implementation count regressed below CP18-B baseline: {implemented}"
        )
    if missing > 81:
        errors.append(f"implementation gaps exceed CP18-B baseline: {missing}")
    if "KA-133" in manifest.entries:
        errors.append("duplicate KA-133 was reintroduced as a canonical capability")
    if manifest.alias_index.get("generated-v1:KA-133") != "KA-1101":
        errors.append("reviewed Chaos Injection alias is missing or misrouted")

    usage = None
    try:
        usage = classify_usage(
            manifest, json.loads(OBSERVATIONS.read_text(encoding="utf-8"))
        )
    except (OSError, ValueError, TypeError, KeyError) as exc:
        errors.append(f"CR-D5 usage evidence: {exc}")
    evidence = {
        "usage": usage,
        "schema_version": "dle.ka-runtime-authority.v1",
        "status": "pass" if not errors else "fail",
        "manifest_version": manifest.manifest_version,
        "canonical_capabilities": manifest.capability_count,
        "existing_implementations": implemented,
        "implementation_gaps": missing,
        "duplicate_canonical_collisions": 0 if not errors else None,
        "reviewed_duplicate_aliases": 1,
        "scoped_aliases": len(manifest.alias_index),
        "adapter_counts": adapter_counts,
        "generated_catalogs": {
            path.relative_to(ROOT).as_posix(): (
                _sha256(path) if path.is_file() else None
            )
            for path in output_expectations
        },
        "single_controller": (
            "backend.knowledge_algorithms.controller.CanonicalKAController"
        ),
        "private_sdk_handler_runtime_present": False,
        "errors": errors,
    }
    return evidence


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--evidence",
        type=Path,
        default=DEFAULT_EVIDENCE_PATH,
        help="Path for machine-readable verification evidence.",
    )
    parser.add_argument("--no-write", action="store_true")
    parser.add_argument(
        "--capture-usage",
        metavar="REVISION",
        help="Refresh source observations in an isolated test checkout at this commit.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.capture_usage:
        if args.no_write or args.evidence == DEFAULT_EVIDENCE_PATH:
            raise SystemExit(
                "--capture-usage requires an explicit --evidence output and allows writes"
            )
        capture_usage(args.capture_usage, args.evidence)
        return 0
    evidence = verify()
    if not args.no_write:
        output = args.evidence
        if not output.is_absolute():
            output = ROOT / output
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            json.dumps(evidence, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    summary = (
        "PASS"
        if evidence["status"] == "pass"
        else "FAIL: " + "; ".join(evidence["errors"])
    )
    print(f"Phase 19 KA runtime authority verification: {summary}")
    return 0 if evidence["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
