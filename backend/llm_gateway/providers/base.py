"""Backend-owned asynchronous provider contract."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, AsyncIterator

from backend.llm_gateway.completion import ProviderCompletion


@dataclass(frozen=True, slots=True)
class LLMResponse:
    text: str
    raw: dict[str, Any]
    model: str
    usage: dict[str, Any]
    completion: ProviderCompletion


class LLMProvider(ABC):
    provider_type: str

    @abstractmethod
    async def complete(
        self,
        *,
        messages: list[dict[str, Any]],
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 1024,
        web_search: bool = False,
    ) -> LLMResponse:
        """Return one completion.

        ``web_search`` asks the provider to run its own hosted web search and
        report the sources in ``raw["web_grounding"]``.
        """

    @abstractmethod
    def stream(
        self,
        *,
        messages: list[dict[str, Any]],
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 1024,
    ) -> AsyncIterator[str]: ...

    async def close(self) -> None:
        return None
