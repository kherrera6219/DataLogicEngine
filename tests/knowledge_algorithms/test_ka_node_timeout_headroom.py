"""A KA that briefly overruns its budget estimate must not fail the request.

CI showed intermittent governed-execution failures ("the governed confidence
formula did not produce a measurement", ``L5_CANDIDATE_PLAN_FAILURE``) on both
Linux and Windows. The cause: ``KAPlanExecutor`` used each KA's
``performance_budget_ms`` estimate (250-1000 ms) as a hard wall-clock timeout,
so one scheduler stall failed the whole request. These tests reproduce that
stall deterministically and pin the bounded headroom that replaced it.
"""

from __future__ import annotations

import time

import pytest

from backend.governed_execution.contracts import EvidenceRecord, GovernedMode
from backend.knowledge_algorithms import selection
from tests.governed_execution.test_orchestrator import (
    _Gateway,
    _orchestrator,
    _request,
)


def _stall(monkeypatch, target: str, seconds: float) -> None:
    """Make one KA's controller call block for ``seconds`` (a scheduler stall)."""
    original = selection.KAPlanExecutor._execute_node

    async def wrapped(self, *, canonical_id, plan, **kwargs):
        if canonical_id != target:
            return await original(self, canonical_id=canonical_id, plan=plan, **kwargs)
        execute = self.controller.execute

        def slow(request):
            time.sleep(seconds)
            return execute(request)

        self.controller.execute = slow
        try:
            return await original(self, canonical_id=canonical_id, plan=plan, **kwargs)
        finally:
            self.controller.execute = execute

    monkeypatch.setattr(selection.KAPlanExecutor, "_execute_node", wrapped)


def _with_evidence(monkeypatch) -> None:
    import backend.governed_execution.orchestrator as module

    monkeypatch.setattr(
        module,
        "retrieve_evidence",
        lambda *args, **kwargs: (
            [
                EvidenceRecord(
                    source_id="source-alpha", citation_label="S1", text="alpha evidence"
                )
            ],
            [],
        ),
    )


async def _execute():
    return await _orchestrator(_Gateway()).execute(
        _request(mode=GovernedMode.STANDARD, user_id=1)
    )


@pytest.mark.parametrize(
    "estimate, expected", [(250, 5_000), (750, 7_500), (5_000, 50_000)]
)
def test_hard_timeout_keeps_bounded_headroom_over_the_estimate(estimate, expected):
    assert selection.node_hard_timeout_ms(estimate) == expected


@pytest.mark.asyncio
@pytest.mark.usefixtures("app")
async def test_stall_beyond_the_estimate_does_not_fail_governed_execution(monkeypatch):
    # KA-030's estimate is 250 ms; a 400 ms stall used to fail the request.
    _with_evidence(monkeypatch)
    _stall(monkeypatch, "KA-030", 0.4)
    result = await _execute()
    assert result.ok is True, result.failure


@pytest.mark.asyncio
@pytest.mark.usefixtures("app")
async def test_stall_beyond_the_hard_limit_still_fails_closed(monkeypatch):
    monkeypatch.setattr(selection, "NODE_TIMEOUT_HEADROOM_FACTOR", 1)
    monkeypatch.setattr(selection, "NODE_TIMEOUT_FLOOR_MS", 100)
    _with_evidence(monkeypatch)
    _stall(monkeypatch, "KA-030", 0.4)
    result = await _execute()
    assert result.ok is False
    assert result.status == "internal_failure"
