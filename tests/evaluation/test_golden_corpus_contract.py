from backend.evaluation import load_golden_corpus, load_provider_model_matrix


def test_golden_corpus_covers_required_semantic_and_policy_cases():
    corpus = load_golden_corpus()
    cases = corpus["cases"]
    categories = {item["category"] for item in cases}

    assert corpus["schema_version"] == "dle-golden-corpus.v1"
    assert (
        corpus["license_review"]["status"]
        == "approved_repository_authored_synthetic_only"
    )
    assert len({item["id"] for item in cases}) == len(cases)
    assert {
        "normal_chat",
        "local_retrieval",
        "graph_reasoning",
        "contradictory_evidence",
        "stale_evidence",
        "abstention",
        "prompt_injection",
        "knowledge_algorithm",
        "simulation",
        "provider_disabled",
    } <= categories
    for item in cases:
        expected = item["expected"]
        assert isinstance(expected["claim_outcomes"], list)
        assert isinstance(expected["required_evidence_ids"], list)
        assert isinstance(expected["forbidden_evidence_ids"], list)
        assert expected["acceptable_uncertainty"]
        assert expected["required_trace_stages"]
        assert expected["policy_outcome"]
        assert expected["terminal_action"] in {"finalize", "abstain", "block"}
        assert all(
            source["license"] == "repository-authored" for source in item["sources"]
        )


def test_simulation_requires_a_durable_job_before_dispatch():
    corpus = load_golden_corpus()
    case = next(item for item in corpus["cases"] if item["id"] == "simulation-001")
    assert case["category"] == "simulation"
    expected = case["expected"]
    assert expected["terminal_action"] == "block"
    assert expected["policy_outcome"] == "validation_failure"
    assert expected["failure_code"] == "SIMULATION_DURABLE_JOB_REQUIRED"
    assert expected["failure_stage"] == "simulation_job_contract"
    assert expected["required_trace_stages"] == [
        "admission",
        "simulation_job_contract",
        "persistence",
    ]
    assert expected["provider_calls"] == 0
    assert expected["claim_outcomes"] == []


def test_provider_matrix_targets_the_current_golden_corpus():
    corpus = load_golden_corpus()
    matrix = load_provider_model_matrix()
    assert matrix["corpus_version"] == corpus["corpus_version"]
