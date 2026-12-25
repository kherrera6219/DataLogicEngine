"""G02. Each provider attribution must identify the actual answer passage."""

from types import SimpleNamespace

import pytest

from backend.llm_gateway.web_grounding import (
    anthropic_answer_and_grounding,
    google_grounding,
    openai_grounding,
)

URL = "https://example.org/policy"


def _google(text, *segments, parts=None, indices=None):
    response = {
        "candidates": [
            {
                "content": {"parts": parts},
                "grounding_metadata": {
                    "grounding_chunks": [
                        {"web": {"uri": f"{URL}/{n}"}} for n in range(len(segments))
                    ],
                    "grounding_supports": [
                        {
                            "segment": segment,
                            "grounding_chunk_indices": [n]
                            if indices is None
                            else indices,
                        }
                        for n, segment in enumerate(segments)
                    ],
                },
            },
        ]
    }
    result = google_grounding(response, text)
    return {item["url"]: item["spans"] for item in result["sources"]}


def test_repeated_text_only_segments_map_to_separate_occurrences():
    sentence = "Logs expire."
    answer = sentence + " " + sentence
    result = _google(answer, {"text": sentence}, {"text": sentence})
    assert result == {URL + "/0": [[0, 12]], URL + "/1": [[13, 25]]}
    assert _google(answer, {"text": sentence}) == {URL + "/0": []}


def test_out_of_order_support_and_overlapping_spans_keep_exact_offsets():
    assert _google(
        "ababa",
        {"start_index": 2, "end_index": 5, "text": "aba"},
        {"start_index": 0, "end_index": 3, "text": "aba"},
    ) == {URL + "/0": [[2, 5]], URL + "/1": [[0, 3]]}
    assert _google("ababa", {"text": "aba"}, {"text": "aba"}) == {
        URL + "/0": [[0, 3]],
        URL + "/1": [[2, 5]],
    }


def test_text_only_segment_does_not_reuse_an_explicit_occurrence():
    assert _google(
        "Test. Test.",
        {"text": "Test."},
        {"start_index": 0, "end_index": 5, "text": "Test."},
    ) == {URL + "/0": [[6, 11]], URL + "/1": [[0, 5]]}


def test_part_relative_google_bytes_skip_hidden_parts_and_count_characters():
    parts = [
        {"text": "秘密", "thought": True},
        {"text": "🐾 day."},
        {"function_call": {}},
        {"text": "œ 🐾 day."},
    ]
    text = "🐾 day.œ 🐾 day."
    spans = _google(
        text,
        {"part_index": 3, "text": "🐾 day.", "start_index": 3, "end_index": 12},
        {"part_index": 3, "end_index": 2},
        {"part_index": 0, "end_index": 3},
        {"part_index": 2, "end_index": 1},
        {"part_index": 1, "text": "🐾 day."},
        parts=parts,
    )
    assert spans == {
        URL + "/0": [[8, 14]],
        URL + "/1": [[6, 7]],
        URL + "/2": [],
        URL + "/3": [],
        URL + "/4": [[0, 6]],
    }


@pytest.mark.parametrize(
    "segment",
    [
        {"start_index": 1, "end_index": 7},
        {"end_index": 2},
        {"start_index": -1, "end_index": 4},
        {"start_index": 4, "end_index": 4},
        {"start_index": 4, "end_index": 3},
        {"start_index": False, "end_index": 4},
        {"start_index": 0, "end_index": 9, "text": "🐾"},
        {"start_index": 0, "end_index": 4, "text": "abc"},
        {"start_index": "bad", "end_index": 4},
        {"start_index": 0, "end_index": 4.1},
        {"start_index": 0, "text": "🐾"},
        {"part_index": 2, "text": "abc"},
        {"part_index": True, "text": "abc"},
    ],
)
def test_google_invalid_offsets_are_consulted_only(segment):
    assert _google("🐾abc", segment) == {URL + "/0": []}


def test_google_ignores_invalid_chunk_indices_without_dropping_valid_links():
    spans = _google(
        "Test.",
        {"text": "Test."},
        {"text": "absent"},
        indices=[False, "bad", 0.0, -1, 2, 1],
    )
    assert spans == {URL + "/0": [], URL + "/1": [[0, 5]]}


def test_inconsistent_visible_answer_does_not_bind_provider_part_offsets():
    assert _google(
        "abc", {"start_index": 0, "end_index": 3}, parts=[{"text": "xyz"}]
    ) == {URL + "/0": []}


@pytest.mark.parametrize(
    "start,end,expected",
    [
        (1, 3, [[3, 5]]),
        (0, 3, [[2, 5]]),
        (0, 4, []),
        (-1, 2, []),
        (0, True, []),
        (False, 2, []),
        (1, 1, []),
        ("0", 2, []),
    ],
)
def test_openai_annotation_must_fit_its_own_output_part(start, end, expected):
    annotation = {
        "type": "url_citation",
        "url": URL,
        "start_index": start,
        "end_index": end,
    }
    response = {
        "output": [
            {"type": "message", "content": [{"type": "output_text", "text": "🐾 "}]},
            {
                "type": "message",
                "content": [
                    {
                        "type": "output_text",
                        "text": "猫犬鳥",
                        "annotations": [annotation],
                    },
                    {"type": "output_text", "text": "next"},
                ],
            },
        ]
    }
    assert openai_grounding(response)["sources"][0]["spans"] == expected


def _claude_block(text, quote):
    return SimpleNamespace(
        type="text",
        text=text,
        citations=[
            SimpleNamespace(
                type="web_search_result_location",
                url=URL,
                title="Policy",
                cited_text=quote,
            )
        ],
    )


def test_claude_keeps_two_quotes_at_one_url_and_merges_only_exact_repeats():
    text, result = anthropic_answer_and_grounding(
        [
            _claude_block("A.", "First quote."),
            _claude_block("B.", "Second quote."),
            _claude_block("A.", "First quote."),
            _claude_block("C.", None),
        ]
    )
    assert text == "A.B.A.C."
    assert result["sources"] == [
        {
            "url": URL,
            "title": "Policy",
            "cited_text": "First quote.",
            "spans": [[0, 2], [4, 6]],
        },
        {
            "url": URL,
            "title": "Policy",
            "cited_text": "Second quote.",
            "spans": [[2, 4]],
        },
        {"url": URL, "title": "Policy", "cited_text": None, "spans": [[6, 8]]},
    ]


def test_overlength_quotes_do_not_become_a_shared_truncated_passage():
    _, result = anthropic_answer_and_grounding(
        [
            _claude_block("A.", "a" * 2000 + "first"),
            _claude_block("B.", "a" * 2000 + "second"),
        ]
    )
    assert result["sources"] == [
        {"url": URL, "title": "Policy", "cited_text": None, "spans": []}
    ]
