"""CHAT-QC-02. A provider call must return written output to succeed."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from google.genai import types

from backend.governed_execution.contracts import GovernedFailureKind
from backend.llm_gateway.completion import CompletionDisposition, ProviderCompletion
from backend.llm_gateway.gateway import LLMGateway
from backend.llm_gateway.providers.google import GoogleProvider
from models import LLMProviderUsage
from tests.governed_execution.test_orchestrator import _orchestrator, _request
from tests.governed_execution.test_stage3_persona_limits import (
    _MeteredGateway,
    metered_ledger as metered_ledger,
)


async def _dispatch(text, disposition=CompletionDisposition.COMPLETE, **raw):
    response = SimpleNamespace(
        text=text,
        completion=ProviderCompletion(disposition),
        raw=raw,
        usage={"prompt_tokens": 12, "completion_tokens": 0},
    )
    provider = SimpleNamespace(complete=AsyncMock(return_value=response))
    result = await LLMGateway()._direct_llm_call(
        provider, "gpt-6.3-astra", [{"role": "user", "content": "Explain"}], 0.2, 256
    )
    provider.complete.assert_awaited_once()
    return result


@pytest.mark.asyncio
@pytest.mark.parametrize("text", [None, "", " \n\t\u00a0", {"text": "hidden"}])
async def test_missing_written_output_is_not_a_success(text):
    result = await _dispatch(text, web_grounding={"sources": ["source"]})
    assert result["ok"] is False and "answer" not in result
    assert result["failure"]["class"] == "malformed_response"
    assert result["failure"]["replayable"] is result["retryable"] is False
    assert result["usage"] == {"prompt_tokens": 12, "completion_tokens": 0}
    assert "web_grounding" not in result


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "disposition, code",
    [
        (CompletionDisposition.SAFETY_BLOCKED, "PROVIDER_SAFETY_BLOCK"),
        (CompletionDisposition.FAILED, "PROVIDER_COMPLETION_FAILED"),
    ],
)
async def test_missing_text_does_not_mask_a_provider_block(disposition, code):
    result = await _dispatch("", disposition)
    assert result["ok"] is False
    assert result["failure"]["code"] == code
    assert result["completion"]["disposition"] == disposition.value


@pytest.mark.asyncio
async def test_explicit_provider_error_preserves_its_reason_and_usage():
    result = await _dispatch("", ok=False, error="Local model unavailable")
    assert result["ok"] is False and result["error"] == "Local model unavailable"
    assert result["usage"] == {"prompt_tokens": 12, "completion_tokens": 0}


@pytest.mark.asyncio
async def test_written_length_limited_output_keeps_its_format_and_disposition():
    answer = "    First line\n\nSecond line\n"
    result = await _dispatch(answer, CompletionDisposition.LENGTH_LIMITED)
    assert result["ok"] is True and result["answer"] == answer
    assert result["completion"]["disposition"] == "length_limited"


@pytest.mark.asyncio
@pytest.mark.parametrize("text", [None, " \t\n", {"text": "hidden"}])
async def test_gemini_empty_turn_is_metered_once_as_a_failure(
    monkeypatch, ledger, text
):
    monkeypatch.setenv("DSQP_DYNAMIC_PERSONAS", "false")
    generate = AsyncMock(
        return_value=SimpleNamespace(
            text=text,
            candidates=[SimpleNamespace(finish_reason="STOP")],
            usage_metadata=SimpleNamespace(
                prompt_token_count=39, candidates_token_count=0
            ),
        )
    )
    adapter = GoogleProvider.__new__(GoogleProvider)
    adapter.types = types
    adapter.client = SimpleNamespace(
        aio=SimpleNamespace(
            models=SimpleNamespace(generate_content=generate), aclose=AsyncMock()
        )
    )

    class GeminiGateway(_MeteredGateway):
        _direct_llm_call = LLMGateway._direct_llm_call

        async def _get_eligible_providers(self, *args, **kwargs):
            records = await super()._get_eligible_providers(*args, **kwargs)
            records[0].provider_type = "google"
            records[0].model_id = "gemini-4-carbon"
            return records

        @staticmethod
        def _create_sdk_provider(record):
            return adapter

        @staticmethod
        def _provider_max_retries(record):
            return 2

    gateway = GeminiGateway()
    gateway.db = ledger
    result = await _orchestrator(gateway).execute(_request(session_id="missing-output"))
    generate.assert_awaited_once()
    assert result.ok is False and result.answer == ""
    assert result.failure.kind is GovernedFailureKind.PROVIDER_FAILURE
    assert result.failure.retryable is False
    assert result.failure.details["provider_failure"]["replayable"] is False
    assert all(stage.name != "layer_6_evidence_validation" for stage in result.stages)
    ledger.remove()
    receipt = ledger.query(LLMProviderUsage).one()
    assert receipt.status == "failed" and not receipt.success
    assert receipt.error_class == "malformed_response"
    assert (receipt.tokens_in, receipt.tokens_out) == (39, 0)
