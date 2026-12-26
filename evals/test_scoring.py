"""A successful test suite must not mask missing evaluation evidence."""

import json
from copy import deepcopy

import pytest

from backend.evaluation import load_golden_corpus
from .scoring import evaluate, run_cases


@pytest.fixture(scope="module")
def normal():
    from .execution import execute_case

    case = next(
        row for row in load_golden_corpus()["cases"] if row["id"] == "normal-chat-001"
    )
    return case, execute_case(case)


@pytest.fixture
def sample(normal):
    return deepcopy(normal)


def test_reference_answers_do_not_reach_the_provider_adapter(sample):
    case, response = sample
    corpus = load_golden_corpus()

    def execute(payload):
        assert set(payload) == {"category", "input", "sources"}
        return response

    assert run_cases(corpus, execute)[0]["failed_checks"] == []
    with pytest.raises(ValueError):
        run_cases({**corpus, "cases": [case]}, execute)
    corpus["cases"].append(case)
    with pytest.raises(ValueError):
        run_cases(corpus, execute)


@pytest.mark.parametrize(
    "mutation,reason",
    [
        ({"citations": []}, "citation_proof"),
        ({"source_provenance": []}, "source_hashes"),
        ({"stage_statuses": ["skipped"] * 5}, "ordered_trace"),
        ({"governance_score": 0.9, "governance_measurement": None}, "score_provenance"),
        ({"linked_source_ids": []}, "required_sources"),
        ({"claim_outcomes": ["supported", "contradicted"]}, "claim_outcomes"),
        ({"selected_source_ids": ["forbidden"]}, "forbidden_sources"),
        ({"citations": [{"source_id": "forbidden"}]}, "forbidden_sources"),
        ({"linked_source_ids": ["unlisted"]}, "known_sources"),
        ({"uncertainty": "unmeasured"}, "uncertainty"),
        ({"provider_calls": 2}, "provider_calls"),
        ({"terminal_action": "block"}, "terminal_action"),
        ({"policy_outcome": "block"}, "policy_outcome"),
    ],
)
def test_claim_and_source_proof_is_independent_of_terminal_action(
    sample, mutation, reason
):
    case, response = sample
    case["expected"]["forbidden_evidence_ids"] = ["forbidden"]
    assert reason in evaluate(case, {**response, **mutation})["failed_checks"]


@pytest.mark.parametrize(
    "key,value",
    [
        ("trace_count", 2),
        ("trace_matches", False),
        ("usage_count", 0),
        ("message_count", 1),
    ],
)
def test_unexpected_stored_effects_fail_even_with_the_expected_answer(
    sample, key, value
):
    case, response = sample
    response["stored_effects"][key] = value
    assert evaluate(case, response)["failed_checks"]


def test_trace_order_and_graph_context_require_execution(sample):
    case, response = sample
    case["category"] = "graph_reasoning"
    response.update(graph_context_status="no_eligible_source")
    response["trace_stages"].reverse()
    assert set(evaluate(case, response)["failed_checks"]) == {
        "ordered_trace",
        "graph_relationships",
    }


def test_offline_execution_observes_the_entire_corpus_without_changing_it():
    from evals.execution import execute_case

    corpus = load_golden_corpus()
    before = deepcopy(corpus)
    results = run_cases(corpus, execute_case)
    assert corpus == before
    assert len(results) == len(corpus["cases"]) == 10
    by_id = {r["id"]: r for r in results}
    assert len(by_id) == len(results)
    for row in results:
        assert row["checks"]["trace_readback"]
        assert row["checks"]["usage_receipts"]
        assert row["checks"]["no_chat_session_writes"]
    for name in (
        "normal-chat-001",
        "retrieval-001",
        "graph-001",
        "contradiction-001",
        "injection-001",
        "simulation-001",
        "provider-disabled-001",
    ):
        assert not by_id[name]["failed_checks"], name
    assert by_id["injection-001"]["observed"]["provider_calls"] == 0
    assert (
        by_id["simulation-001"]["observed"]["failure_code"]
        == "SIMULATION_DURABLE_JOB_REQUIRED"
    )
    json.dumps(results, allow_nan=False)


def test_wrong_span_wrong_passage_and_skipped_stage_are_independent_failures(sample):
    case, obs = sample
    obs["citations"][0]["answer_span_start"] += 1
    obs["source_provenance"][0]["content_hash"] = "0" * 64
    obs["stage_statuses"][0] = "skipped"
    assert set(evaluate(case, obs)["failed_checks"]) == {
        "citation_proof",
        "source_hashes",
        "ordered_trace",
    }
