"""Provider web search normalization and its conversion into cited evidence."""

from types import SimpleNamespace as NS

import pytest

from backend.governed_execution.contracts import GovernedContext, GovernedRequest
from backend.governed_execution.validation import validate_output
from backend.governed_execution.web_evidence import apply_web_grounding
from backend.llm_gateway.gateway import cited_sources
from backend.llm_gateway.providers.anthropic import AnthropicProvider
from backend.llm_gateway.providers.openai import OpenAIProvider
from backend.llm_gateway.web_grounding import (
    anthropic_answer_and_grounding,
    google_grounding,
    openai_grounding,
    web_search_enabled,
)

ANSWER = "Ion thrusters accelerate xenon ions. They produce very low thrust."


def _context():
    return GovernedContext(
        request=GovernedRequest(
            messages=[{"role": "user", "content": "how does an ion drive work"}]
        ),
        trace_id="run-web-1",
    )


def test_gemini_sources_map_to_the_segments_they_support():
    response = NS(
        candidates=[
            NS(
                grounding_metadata=NS(
                    web_search_queries=["ion thruster xenon"],
                    grounding_chunks=[
                        NS(web=NS(uri="https://nasa.gov/ion", title="nasa.gov")),
                        NS(web=NS(uri="https://esa.int/ion", title="esa.int")),
                    ],
                    grounding_supports=[
                        NS(
                            segment=NS(
                                text="Ion thrusters accelerate xenon ions.",
                                start_index=0,
                                end_index=36,
                            ),
                            grounding_chunk_indices=[0],
                        ),
                        NS(
                            segment=NS(
                                text="They produce very low thrust.",
                                start_index=37,
                                end_index=66,
                            ),
                            grounding_chunk_indices=[0, 1],
                        ),
                    ],
                )
            )
        ]
    )

    grounding = google_grounding(response, ANSWER)

    assert grounding["queries"] == ["ion thruster xenon"]
    by_url = {item["url"]: item for item in grounding["sources"]}
    assert by_url["https://nasa.gov/ion"]["spans"] == [[0, 36], [37, len(ANSWER)]]
    assert by_url["https://esa.int/ion"]["spans"] == [[37, len(ANSWER)]]


def test_openai_url_citations_are_offset_across_text_parts():
    response = NS(
        output=[
            NS(type="web_search_call", action=NS(query="ion drive")),
            NS(
                type="message",
                content=[
                    NS(type="output_text", text="First part. ", annotations=[]),
                    NS(
                        type="output_text",
                        text="Xenon is used.",
                        annotations=[
                            NS(
                                type="url_citation",
                                url="https://example.org/xenon",
                                title="Xenon",
                                start_index=0,
                                end_index=14,
                            )
                        ],
                    ),
                ],
            ),
        ]
    )

    grounding = openai_grounding(response)

    assert grounding["queries"] == ["ion drive"]
    assert grounding["sources"][0]["spans"] == [[12, 26]]


def test_claude_drops_search_narration_and_keeps_quoted_source_text():
    blocks = [
        NS(type="text", text="Let me search for that.", citations=None),
        NS(type="server_tool_use", input={"query": "ion drive"}),
        NS(type="web_search_tool_result", content=[]),
        NS(
            type="text",
            text="Ion drives use xenon.",
            citations=[
                NS(
                    type="web_search_result_location",
                    url="https://nasa.gov/ion",
                    title="NASA",
                    cited_text="Ion engines ionize xenon gas.",
                )
            ],
        ),
    ]

    text, grounding = anthropic_answer_and_grounding(blocks)

    assert text == "Ion drives use xenon."
    assert grounding["queries"] == ["ion drive"]
    assert grounding["sources"][0]["cited_text"] == "Ion engines ionize xenon gas."
    assert grounding["sources"][0]["spans"] == [[0, len(text)]]


def test_web_sources_become_labelled_unverified_evidence():
    context = _context()
    grounding = {
        "queries": ["ion"],
        "sources": [
            {"url": "https://nasa.gov/ion", "title": "NASA", "spans": [[0, 36]]},
            {"url": "https://unused.example/", "title": "Unused", "spans": []},
        ],
    }

    answer, summary = apply_web_grounding(
        context, ANSWER, grounding, provider="google", model="gemini"
    )

    assert answer.startswith("Ion thrusters accelerate xenon ions [S1].")
    assert summary["cited_sources"] == 1
    assert summary["consulted_sources"] == 2
    [record] = context.evidence
    assert record.source_type == "web_search"
    assert record.locator == {"url": "https://nasa.gov/ion"}
    assert record.metadata["provider_reported"] is True
    assert record.metadata["independently_verified"] is False
    assert record.quality_score is None
    assert record.provenance_completeness is None
    # The answer's own sentence is never the evidence text.
    assert "accelerate" not in record.text
    assert cited_sources(answer, context.evidence) == [
        {
            "label": "S1",
            "title": "NASA",
            "url": "https://nasa.gov/ion",
            "source_type": "web_search",
            "source_id": record.source_id,
            "provider_reported": True,
            "independently_verified": False,
        }
    ]


def test_web_labels_continue_after_local_evidence_and_resolve_in_validation():
    from backend.governed_execution.contracts import EvidenceRecord

    context = _context()
    local = EvidenceRecord(source_id="doc-1", citation_label="S1", text="local")
    local.bind_to_trace(context.trace_id)
    context.evidence.append(local)

    answer, _ = apply_web_grounding(
        context,
        ANSWER,
        {"sources": [{"url": "https://nasa.gov/ion", "spans": [[37, len(ANSWER)]]}]},
        provider="openai",
        model="gpt",
    )

    assert answer.endswith("very low thrust [S2].")
    governance = NS(apply_output_controls=lambda text: (text, "public", []))
    validation = validate_output(
        answer, context.evidence, mode="standard", governance_engine=governance
    )
    assert validation["checks"]["citations_known"] is True
    assert validation["cited_labels"] == ["S2"]


def test_non_https_and_missing_grounding_add_nothing():
    context = _context()
    answer, summary = apply_web_grounding(
        context, ANSWER, None, provider="google", model="gemini"
    )
    assert answer == ANSWER
    assert summary["status"] == "no_grounding_returned"
    answer, _ = apply_web_grounding(
        context,
        ANSWER,
        {"sources": [{"url": "file:///etc/passwd", "spans": [[0, 5]]}]},
        provider="google",
        model="gemini",
    )
    assert context.evidence == []
    assert answer == ANSWER


@pytest.mark.parametrize(
    "value, expected", [(None, True), ("false", False), ("1", True)]
)
def test_web_search_is_on_unless_an_operator_turns_it_off(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("PROVIDER_WEB_SEARCH_ENABLED", raising=False)
    else:
        monkeypatch.setenv("PROVIDER_WEB_SEARCH_ENABLED", value)
    assert web_search_enabled() is expected


def test_provider_requests_carry_the_hosted_search_tool():
    openai_request = OpenAIProvider._request(
        [{"role": "user", "content": "hi"}], "gpt-6.3-astra", 0.2, 100, web_search=True
    )
    assert openai_request["tools"] == [{"type": "web_search"}]
    claude_request = AnthropicProvider._request(
        [{"role": "user", "content": "hi"}], "claude-opus-5-5", 100, web_search=True
    )
    assert claude_request["tools"][0]["type"] == "web_search_20250305"
    assert "tools" not in OpenAIProvider._request(
        [{"role": "user", "content": "hi"}], "gpt-6.3-astra", 0.2, 100
    )


class _WebIndexRag:
    SUSPICIOUS_RETRIEVAL_MARKERS = ()

    def __init__(self):
        self.stored = []

    def search_documents(self, query, k=5):
        return []

    def search_knowledge(self, query, k=5):
        return []

    def search_user_chat_history(self, **kwargs):
        return []

    def search_web_sources(self, query, k=3):
        return [
            {
                "id": "web_abc",
                "text": "NASA ion propulsion\nhttps://nasa.gov/ion\nIon engines ionize xenon.",
                "score": 0.9,
                "metadata": {
                    "url": "https://nasa.gov/ion",
                    "title": "NASA ion propulsion",
                },
            }
        ]

    def store_web_source(self, source_id, text, metadata):
        self.stored.append((source_id, text, metadata))
        return True


def test_indexed_web_sources_return_as_low_authority_linked_evidence():
    from backend.governed_execution.retrieval import retrieve_evidence

    request = GovernedRequest(messages=[{"role": "user", "content": "ion xenon"}])
    evidence, warnings = retrieve_evidence(
        request, "ion xenon", rag_service=_WebIndexRag()
    )

    assert not [item for item in warnings if item.startswith("web_source")]
    [record] = evidence
    assert record.source_type == "web_search"
    assert record.locator == {"url": "https://nasa.gov/ion"}
    assert record.title == "NASA ion propulsion"
    assert record.metadata["provider_reported"] is True
    assert record.metadata["independently_verified"] is False
    assert record.metadata["authority"] == "low"


def test_only_new_cited_web_sources_are_indexed():
    from backend.governed_execution.web_evidence import index_cited_web_sources

    context = _context()
    answer, _ = apply_web_grounding(
        context,
        ANSWER,
        {
            "sources": [
                {"url": "https://nasa.gov/ion", "title": "NASA", "spans": [[0, 36]]}
            ]
        },
        provider="google",
        model="gemini",
    )
    rag = _WebIndexRag()

    status = index_cited_web_sources(context.evidence, answer, rag_service=rag)

    assert status == {"attempted": 1, "stored": 1, "failed": 0}
    source_id, text, metadata = rag.stored[0]
    assert metadata["url"] == "https://nasa.gov/ion"
    assert "how does an ion drive work" not in text
    # A released answer that dropped the citation indexes nothing.
    assert index_cited_web_sources(context.evidence, ANSWER, rag_service=rag) == {
        "attempted": 0,
        "stored": 0,
        "failed": 0,
    }
