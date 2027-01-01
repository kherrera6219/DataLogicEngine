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


def test_hallucination_rate_computation_and_metrics_tracker():
    from backend.truth_engine.truth_memory.metrics import MetricsTracker
    from evals.scoring import (
        HALLUCINATION_METHODOLOGY_VERSION,
        compute_hallucination_rate,
    )

    records = [
        {
            "claims": [
                {"status": "supported", "is_factual": True},
                {"status": "unsupported", "is_factual": True},
                {"status": "unsupported", "is_factual": False},
            ]
        },
        {
            "observed": {
                "claims": [
                    {"status": "contradicted"},
                    {"status": "insufficient"},
                ]
            }
        },
        {"observed": {"claim_outcomes": ["supported"]}},
    ]
    result = compute_hallucination_rate(records)
    assert result["methodology_version"] == HALLUCINATION_METHODOLOGY_VERSION
    assert result["status"] == "measured"
    assert result["total_factual_claims"] == 5
    assert result["supported_claim_count"] == 2
    assert result["hallucinated_claim_count"] == 2
    assert result["unverified_claim_count"] == 1
    assert result["non_supported_claim_count"] == 3
    assert result["hallucination_rate"] == pytest.approx(0.4)
    assert result["unsupported_or_insufficient_rate"] == pytest.approx(0.6)
    assert result["case_hallucination_rate"] == pytest.approx(2 / 3, rel=1e-5)

    empty = compute_hallucination_rate([{"claims": []}])
    assert empty["status"] == "not_measured"
    assert empty["hallucination_rate"] is None

    tracker = MetricsTracker()
    recorded = tracker.record_hallucination_rate(
        records, session_id="s-eval", tier="ci"
    )
    assert recorded["status"] == "measured"
    assert tracker.get_aggregate("hallucination_rate")["avg"] == pytest.approx(0.4)

    tracker_empty = MetricsTracker()
    assert (
        tracker_empty.record_hallucination_rate([{"claims": []}])["status"]
        == "not_measured"
    )
    assert tracker_empty.get_aggregate("hallucination_rate")["count"] == 0

    with pytest.raises(ValueError, match="invalid claim status"):
        compute_hallucination_rate([{"claims": [{"status": "unknown"}]}])


def test_calibration_cli_and_scored_preflight_fixture(tmp_path):
    from evals.calibration import compute_calibration, main as cal_main
    from evals.release_fixtures import build_scored_preflight_fixture

    out = tmp_path / "calibration.json"
    exit_code = cal_main(
        ["--dataset", "evals/datasets/ci_fixture_v1.json", "--out", str(out)]
    )
    assert exit_code == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["dataset_kind"] == "synthetic_ci_fixture"
    assert report["mock_only"] is True
    assert report["human_labeled_baseline"] is False
    assert 0.0 <= report["ece"] <= 1.0
    assert 0.0 <= report["brier"] <= 1.0
    assert len(report["bins"]) == 10
    assert sum(b["count"] for b in report["bins"]) == report["sample_count"]
    assert report["hallucination"]["status"] == "measured"

    with pytest.raises(ValueError, match="empty dataset"):
        compute_calibration([])
    with pytest.raises(ValueError, match="within \\[0, 1\\]"):
        compute_calibration([{"predicted_score": 1.2, "is_correct": True}])

    scored = build_scored_preflight_fixture()
    assert scored["mock_only"] is True
    assert scored["human_labeled_baseline"] is False
    assert scored["summary"]["missing_scores"] == 0
    assert scored["summary"]["measured_scores"] == scored["summary"]["total"] > 0
    for case in scored["cases"]:
        gm = case["observed"]["governance_measurement"]
        assert gm["status"] == "measured"
        assert gm["missing_components"] == []
        assert gm["value"] == case["observed"]["governance_score"]


def test_compute_trap_detection_rate_and_missing_coverage():
    from evals.scoring import compute_trap_detection_rate

    entries = [
        {"trap_categories": ["negation"], "is_correct": True},
        {
            "trap_categories": ["numeric_trap"],
            "trap_detected": False,
            "is_correct": True,
        },
        {"trap_categories": [], "is_correct": False},
    ]
    result = compute_trap_detection_rate(entries)
    assert result["missing_categories"] == []
    assert result["total_trap_entries"] == 2
    assert result["detected_trap_entries"] == 1
    assert result["trap_detection_rate"] == pytest.approx(0.5)
    assert result["by_category"]["negation"]["detection_rate"] == 1.0
    assert result["by_category"]["numeric_trap"]["detection_rate"] == 0.0

    missing = compute_trap_detection_rate(
        [{"trap_categories": ["negation"], "is_correct": True}]
    )
    assert missing["missing_categories"] == ["numeric_trap"]
    assert missing["by_category"]["numeric_trap"]["covered"] is False

    with pytest.raises(ValueError, match="trap_detected must be a boolean"):
        compute_trap_detection_rate(
            [{"trap_categories": ["negation"], "trap_detected": "yes"}]
        )
