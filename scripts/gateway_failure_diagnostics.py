"""Report bounded failure details for the intermittent Windows gateway test.

This is a pytest plugin, not application code. It preserves the test outcome
and reports only fixed-contract fields from the mocked test response.
"""

from __future__ import annotations

import json
import re

import pytest

TARGET = "test_gateway_persists_full_governed_trace_when_legacy_bypass_is_requested"
GATEWAY_TARGETS = {
    TARGET,
    "test_gateway_does_not_cross_provider_failover",
}
KA_TARGET = "test_ka_1046_owning_path"
GOVERNED_TARGET = "test_l9_blocks_forged_uncommitted_ka_trace"
CP19F_TARGET = "test_cp19f_persona_output_changes_prompt_and_single_candidate"
GOVERNED_TARGETS = {GOVERNED_TARGET, CP19F_TARGET}


def _text(value: object) -> str | None:
    return value[:120] if isinstance(value, str) else None


def _symbol(value: object) -> str | None:
    value = getattr(value, "value", value)
    return (
        value
        if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", value)
        else None
    )


def _ka_diagnostic(call):
    for entry in call.excinfo.traceback:
        report = entry.frame.f_locals.get("report")
        if not hasattr(report, "required_failure") or not hasattr(report, "traces"):
            continue
        traces = getattr(report, "traces", {})
        results = getattr(report, "results", {})
        if not isinstance(traces, dict) or not isinstance(results, dict):
            continue
        nodes = []
        for name, trace in list(traces.items())[:64]:
            if not isinstance(name, str) or not re.fullmatch(r"KA-\d{3,4}", name):
                continue
            result = results.get(name)
            error = getattr(result, "error", None)
            nodes.append(
                {
                    "id": name,
                    "states": [
                        _symbol(getattr(event, "state", None))
                        for event in getattr(trace, "events", [])[:32]
                    ],
                    "error_code": _symbol(getattr(error, "code", None)),
                }
            )
        return {
            "status": _symbol(getattr(report, "status", None)),
            "required_failure": _symbol(getattr(report, "required_failure", None)),
            "nodes": nodes,
        }
    return {"status": "report_unavailable"}


def _governed_result_diagnostic(result: object) -> dict[str, object]:
    failure = getattr(result, "failure", None)
    stages = getattr(result, "stages", [])
    stages = stages if isinstance(stages, list) else []
    return {
        "status": _symbol(getattr(result, "status", None)),
        "failure": {
            key: _symbol(getattr(failure, key, None))
            for key in ("kind", "code", "stage")
        },
        "stages": [
            {
                key: _symbol(getattr(stage, key, None))
                for key in ("name", "status", "error_code")
            }
            for stage in stages[:64]
        ],
    }


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if (
        item.name not in GATEWAY_TARGETS | {KA_TARGET} | GOVERNED_TARGETS
        or call.when != "call"
        or call.excinfo is None
    ):
        return

    if item.name == KA_TARGET:
        report.sections.append(
            ("KA failure diagnostic", json.dumps(_ka_diagnostic(call)))
        )
        return

    if item.name == GOVERNED_TARGET:
        result = None
        for entry in call.excinfo.traceback:
            candidate = entry.frame.f_locals.get("result")
            if candidate is not None and hasattr(candidate, "stages"):
                result = candidate
        if result is None:
            report.sections.append(
                ("Governed failure diagnostic", "Result unavailable")
            )
            return
        report.sections.append(
            (
                "Governed failure diagnostic",
                json.dumps(_governed_result_diagnostic(result)),
            )
        )
        return

    if item.name == CP19F_TARGET:
        candidates: dict[str, dict[str, object]] = {}
        for entry in call.excinfo.traceback:
            for label in ("first", "second", "result"):
                candidate = entry.frame.f_locals.get(label)
                if (
                    candidate is not None
                    and hasattr(candidate, "stages")
                    and hasattr(candidate, "failure")
                ):
                    candidates[label] = _governed_result_diagnostic(candidate)
        if not candidates:
            report.sections.append(
                ("Governed failure diagnostic", "Result unavailable")
            )
            return
        report.sections.append(
            ("Governed failure diagnostic", json.dumps({"candidates": candidates}))
        )
        return

    response = None
    for entry in call.excinfo.traceback:
        candidate = entry.frame.f_locals.get("response")
        if candidate is not None and hasattr(candidate, "failure"):
            response = candidate
    if response is None:
        report.sections.append(("Gateway failure diagnostic", "Response unavailable"))
        return

    failure = getattr(response, "failure", None)
    failure = failure if isinstance(failure, dict) else {}
    trace = getattr(response, "trace", None)
    trace = trace if isinstance(trace, list) else []
    diagnostic = {
        "status": _text(getattr(response, "status", None)),
        "failure": {key: _text(failure.get(key)) for key in ("kind", "code", "stage")},
        "stages": [
            {key: _text(stage.get(key)) for key in ("name", "status", "error_code")}
            for stage in trace[:64]
            if isinstance(stage, dict)
        ],
    }
    report.sections.append(("Gateway failure diagnostic", json.dumps(diagnostic)))
