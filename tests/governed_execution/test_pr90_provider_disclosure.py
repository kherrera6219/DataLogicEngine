"""PRV-01: compare synthetic governed prompts to wire data and local receipts."""

from __future__ import annotations

import json
from unittest.mock import Mock
from uuid import UUID

import httpx
import httpx2
import pytest

from backend.governed_execution.contracts import (
    EvidenceRecord,
    GovernedContext,
    GovernedRequest,
)
from backend.governed_execution.prompt import build_provider_messages
from backend.governed_execution.web_evidence import (
    apply_web_grounding,
    index_cited_web_sources,
)
from backend.observability.context import bound_observation_context
from backend.llm_gateway.gateway import LLMGateway
from backend.llm_gateway.providers.anthropic import AnthropicProvider
from backend.llm_gateway.providers.google import GoogleProvider
from backend.llm_gateway.providers.openai import OpenAIProvider
from extensions import db
from models import LLMProviderUsage
from tests.governed_execution.test_orchestrator import _Gateway, _orchestrator

_ENDPOINT = "https://models.example"
_KEY = "synthetic-auth-marker"
_ANSWER = "response-marker"
_TITLE = "page-title-marker"
_URL = "https://sources.example/page"
_QUOTE = "page-quote-marker"
_PRIVATE = "local-only-marker"
_HISTORY = [
    {"role": "user", "content": "history-marker"},
    {"role": "assistant", "content": "earlier-answer-marker"},
    {"role": "user", "content": "question-marker"},
]
_SYSTEM_CONTENT = (
    "instruction-marker",
    "excerpt-marker",
    "persona-marker",
    "tool-marker",
)


def _context():
    context = GovernedContext(
        request=GovernedRequest(
            messages=[
                {"role": "system", "content": "instruction-marker"},
                *[dict(item) for item in _HISTORY],
            ],
            session_id="local-session-marker",
            metadata={"private": _PRIVATE},
            temperature=0.4,
            max_tokens=1024,
        ),
        query="question-marker",
        evidence=[
            EvidenceRecord(
                source_id="doc-1",
                citation_label="S1",
                text="excerpt-marker",
                metadata={"private": _PRIVATE},
            )
        ],
        dsqp={
            "profiles": {"8": {"description": "persona-marker", "private": _PRIVATE}}
        },
        truthcore={
            "steps_executed": [{"status": "completed", "output": "tool-marker"}]
        },
    )
    context.provider_messages = build_provider_messages(context)
    return context


def _openai_response(model, search):
    citation = {
        "type": "url_citation",
        "url": _URL,
        "title": _TITLE,
        "start_index": 0,
        "end_index": len(_ANSWER),
    }
    part = {
        "type": "output_text",
        "text": _ANSWER,
        "annotations": [citation] if search else [],
    }
    return httpx.Response(
        200,
        json={
            "id": "resp_fixture",
            "object": "response",
            "status": "completed",
            "model": model,
            "output": [
                {
                    "id": "msg_fixture",
                    "type": "message",
                    "role": "assistant",
                    "content": [part],
                }
            ],
            "usage": {"input_tokens": 7, "output_tokens": 3, "total_tokens": 10},
        },
    )


def _google_response(search):
    candidate = {
        "content": {"role": "model", "parts": [{"text": _ANSWER}]},
        "finishReason": "STOP",
    }
    if search:
        candidate["groundingMetadata"] = {
            "groundingChunks": [{"web": {"uri": _URL, "title": _TITLE}}],
            "groundingSupports": [
                {"segment": {"text": _ANSWER}, "groundingChunkIndices": [0]}
            ],
        }
    return httpx.Response(
        200,
        json={
            "candidates": [candidate],
            "usageMetadata": {
                "promptTokenCount": 7,
                "candidatesTokenCount": 3,
                "totalTokenCount": 10,
            },
        },
    )


def _anthropic_response(model, search):
    # Exercise the same streamed final-message parser as a real Claude call.
    block = {"type": "text", "text": ""}
    if search:
        block["citations"] = [
            {
                "type": "web_search_result_location",
                "url": _URL,
                "title": _TITLE,
                "cited_text": _QUOTE,
                "encrypted_index": "fixture",
            }
        ]
    events = [
        {
            "type": "message_start",
            "message": {
                "id": "msg_fixture",
                "type": "message",
                "role": "assistant",
                "model": model,
                "content": [],
                "usage": {"input_tokens": 7, "output_tokens": 0},
            },
        },
        {"type": "content_block_start", "index": 0, "content_block": block},
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "text_delta", "text": _ANSWER},
        },
        {"type": "content_block_stop", "index": 0},
        {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn", "stop_sequence": None},
            "usage": {"output_tokens": 3},
        },
        {"type": "message_stop"},
    ]
    stream = "".join(
        f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events
    )
    return httpx2.Response(
        200, headers={"content-type": "text/event-stream"}, content=stream.encode()
    )


def _check_request(request, body, provider, model, system, search):
    assert request.method == "POST"
    assert all(marker in system for marker in _SYSTEM_CONTENT)
    assert ("Web search:" in system) is search
    if provider == "openai":
        path = "/responses"
        auth = "authorization"
        expected = {
            "model": model,
            "input": [{"role": "system", "content": system}, *_HISTORY],
            "max_output_tokens": 1024,
            "reasoning": {"effort": "high"},
        }
        tool = {"type": "web_search"}
    elif provider == "google":
        path = f"/v1beta/models/{model}:generateContent"
        auth = "x-goog-api-key"
        expected = {
            "contents": [
                {"parts": [{"text": "history-marker"}], "role": "user"},
                {"parts": [{"text": "earlier-answer-marker"}], "role": "model"},
                {"parts": [{"text": "question-marker"}], "role": "user"},
            ],
            "systemInstruction": {"parts": [{"text": system}], "role": "user"},
            "generationConfig": {"temperature": 0.4, "maxOutputTokens": 1024},
        }
        tool = {"googleSearch": {}}
    else:
        path = "/v1/messages"
        auth = "authorization"
        expected = {
            "model": model,
            "messages": _HISTORY,
            "system": system,
            "max_tokens": 1024,
            "output_config": {"effort": "high"},
            "stream": True,
        }
        tool = {"name": "web_search", "type": "web_search_20250305", "max_uses": 2}
    if search:
        expected["tools"] = [tool]
    assert str(request.url) == _ENDPOINT + path
    assert request.headers[auth] == (
        f"Bearer {_KEY}" if auth == "authorization" else _KEY
    )
    assert [k for k, v in request.headers.items() if _KEY in v] == [auth]
    assert body == expected


def _check_receipts(context, result, provider, model):
    db.session.remove()
    row = LLMProviderUsage.query.filter_by(run_id=UUID(context.trace_id)).one()
    assert (row.provider_type, row.model, row.session_id) == (
        provider,
        model,
        context.request.session_id,
    )
    assert row.success and row.status == "completed"
    assert (row.purpose, row.request_stage, row.attempt_number) == (
        "answer",
        "provider_execution",
        1,
    )
    assert (row.tokens_in, row.tokens_out) == (7, 3)
    assert sorted(row.disclosed_categories) == [
        "persona_content",
        "prior_provider_output",
        "retrieved_text",
        "truthcore_results",
        "user_prompt",
    ]
    fields = {
        column.name: getattr(row, column.name) for column in row.__table__.columns
    }
    assert result["effect_receipt"]
    receipts = json.dumps([fields, result["effect_receipt"]], default=str)
    for marker in (
        *_SYSTEM_CONTENT,
        *(item["content"] for item in _HISTORY),
        _ANSWER,
        _KEY,
        _PRIVATE,
        _TITLE,
        _URL,
        _QUOTE,
    ):
        assert marker not in receipts


def _check_source_index(context, result, provider, model, search):
    assert result["web_search_requested"] is search
    answer = result["answer"]
    if search:
        answer, summary = apply_web_grounding(
            context, answer, result["web_grounding"], provider=provider, model=model
        )
        assert summary["cited_sources"] == 1
    else:
        assert result["web_grounding"] is None
    index = Mock()
    index.store_web_source.return_value = True
    status = index_cited_web_sources(context.evidence, answer, rag_service=index)
    assert status == {"attempted": int(search), "stored": int(search), "failed": 0}
    if not search:
        index.store_web_source.assert_not_called()
        return
    page = context.evidence[-1]
    quoted = provider == "anthropic"
    text = f"{_TITLE}\n{_URL}" + (f"\n{_QUOTE}" if quoted else "")
    index.store_web_source.assert_called_once_with(
        page.source_id,
        text,
        {
            "url": _URL,
            "title": _TITLE,
            "provider": provider,
            "source_text_available": quoted,
            "content_hash": page.content_hash,
            "captured_at": page.retrieved_at,
        },
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("search", [False, True], ids=["without-search", "with-search"])
@pytest.mark.parametrize(
    "provider,model,adapter",
    [
        ("openai", "gpt-6.3-astra", OpenAIProvider),
        ("google", "gemini-4-carbon", GoogleProvider),
        ("anthropic", "claude-sonnet-5-5", AnthropicProvider),
    ],
)
async def test_governed_provider_disclosure(
    app, monkeypatch, tmp_path, provider, model, adapter, search
):
    monkeypatch.setenv("DLE_MEMORY_GRAPH_PATH", str(tmp_path / "memory.json"))
    monkeypatch.setenv("PROVIDER_WEB_SEARCH_ENABLED", str(search).lower())
    monkeypatch.setenv("PROVIDER_WEB_SEARCH_MAX_USES", "2")
    monkeypatch.delenv("AI_PROVIDER_SPEND_USD_PER_MONTH", raising=False)
    captured = []

    async def capture(_transport, request):
        raw = b"".join([chunk async for chunk in request.stream])
        captured.append((request, json.loads(raw)))
        if provider == "openai":
            return _openai_response(model, search)
        if provider == "google":
            return _google_response(search)
        return _anthropic_response(model, search)

    # Intercept below the SDK serializers and the application's endpoint guards.
    for package in (httpx, httpx2):
        monkeypatch.setattr(package.AsyncHTTPTransport, "handle_async_request", capture)

    class Gateway(_Gateway):
        _direct_llm_call = LLMGateway._direct_llm_call
        _record_usage = LLMGateway._record_usage

        async def _get_eligible_providers(self, *args, **kwargs):
            records = await super()._get_eligible_providers()
            records[0].provider_type = provider
            records[0].model_id = model
            return records

        @staticmethod
        def _create_sdk_provider(record):
            return adapter(api_key=_KEY, base_url=_ENDPOINT)

    with app.app_context():
        gateway = Gateway()
        gateway.db = db.session
        context = _context()
        system = context.provider_messages[0]["content"]
        with bound_observation_context(context.request.request_id):
            result = await _orchestrator(gateway)._execute_provider(
                context, save_user_message=False
            )
        assert result["ok"], result
        assert result["answer"] == _ANSWER
        assert len(captured) == 1
        request, body = captured[0]
        for marker in (
            _PRIVATE,
            context.request.session_id,
            context.request.request_id,
            context.trace_id,
        ):
            assert marker not in json.dumps([body, dict(request.headers)])
        assert _KEY not in json.dumps(body)
        _check_request(request, body, provider, model, system, search)
        _check_receipts(context, result, provider, model)
        _check_source_index(context, result, provider, model, search)
