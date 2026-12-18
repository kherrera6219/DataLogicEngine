"""Provider-hosted web search: request tools and normalize returned sources.

Each cloud provider runs the search on its own servers (Gemini Google Search
grounding, the OpenAI Responses ``web_search`` tool, Claude's server-side
``web_search`` tool). The application still talks only to the configured model
endpoint, so no new egress destination is opened here.

Every adapter returns the same shape in ``LLMResponse.raw["web_grounding"]``::

    {
        "provider": "google",
        "queries": ["..."],
        "sources": [
            {"url": "...", "title": "...", "cited_text": "...", "spans": [[s, e]]}
        ],
    }

``spans`` are character offsets into the returned answer text marking the
passage the provider says the source supports. ``cited_text`` is source text
only when the provider returns it (Claude does; Gemini and OpenAI do not).
"""

from __future__ import annotations

import os
from typing import Any

WEB_SEARCH_ENV = "PROVIDER_WEB_SEARCH_ENABLED"
ANTHROPIC_WEB_SEARCH_TOOL = "web_search_20250305"
DEFAULT_MAX_SEARCHES = 5


def web_search_enabled() -> bool:
    """Web search is on for cloud providers unless an operator turns it off."""

    value = os.environ.get(WEB_SEARCH_ENV, "true").strip().lower()
    return value not in {"0", "false", "no", "off"}


def max_searches() -> int:
    raw = os.environ.get("PROVIDER_WEB_SEARCH_MAX_USES", str(DEFAULT_MAX_SEARCHES))
    try:
        return max(1, min(10, int(raw)))
    except ValueError:
        return DEFAULT_MAX_SEARCHES


class _SourceCollector:
    def __init__(self, provider: str) -> None:
        self.provider = provider
        self.queries: list[str] = []
        self._by_url: dict[str, dict[str, Any]] = {}

    def add_query(self, query: Any) -> None:
        text = str(query or "").strip()
        if text and text not in self.queries:
            self.queries.append(text)

    def add(
        self,
        url: Any,
        title: Any = None,
        *,
        span: tuple[int, int] | None = None,
        cited_text: Any = None,
    ) -> None:
        url_text = str(url or "").strip()
        if not url_text.startswith(("https://", "http://")):
            return
        entry = self._by_url.setdefault(
            url_text,
            {"url": url_text, "title": None, "cited_text": None, "spans": []},
        )
        if title and not entry["title"]:
            entry["title"] = str(title).strip()[:500]
        if cited_text and not entry["cited_text"]:
            entry["cited_text"] = str(cited_text).strip()[:2000]
        if span is not None and span[1] > span[0] and list(span) not in entry["spans"]:
            entry["spans"].append([span[0], span[1]])

    def result(self) -> dict[str, Any] | None:
        if not self._by_url and not self.queries:
            return None
        return {
            "provider": self.provider,
            "queries": list(self.queries),
            "sources": list(self._by_url.values()),
        }


def _attr(value: Any, name: str) -> Any:
    if isinstance(value, dict):
        return value.get(name)
    return getattr(value, name, None)


def _char_offset(text: str, byte_offset: int) -> int:
    encoded = text.encode("utf-8")
    return len(encoded[: max(0, byte_offset)].decode("utf-8", errors="ignore"))


def google_grounding(response: Any, text: str) -> dict[str, Any] | None:
    """Normalize Gemini ``grounding_metadata`` into the shared shape."""

    candidates = _attr(response, "candidates") or []
    metadata = _attr(candidates[0], "grounding_metadata") if candidates else None
    if metadata is None:
        return None
    collector = _SourceCollector("google")
    for query in _attr(metadata, "web_search_queries") or []:
        collector.add_query(query)
    chunks = [
        _attr(chunk, "web") for chunk in _attr(metadata, "grounding_chunks") or []
    ]
    search_from = 0
    for support in _attr(metadata, "grounding_supports") or []:
        segment = _attr(support, "segment")
        segment_text = str(_attr(segment, "text") or "") if segment else ""
        span: tuple[int, int] | None = None
        # Gemini offsets are UTF-8 byte offsets within one part; locating the
        # segment text in the joined answer is exact and immune to part splits.
        if segment_text:
            found = text.find(segment_text, search_from)
            if found < 0:
                found = text.find(segment_text)
            if found >= 0:
                span = (found, found + len(segment_text))
                search_from = found
        if span is None and segment is not None and _attr(segment, "end_index"):
            start = _char_offset(text, int(_attr(segment, "start_index") or 0))
            span = (start, _char_offset(text, int(_attr(segment, "end_index"))))
        for index in _attr(support, "grounding_chunk_indices") or []:
            if 0 <= int(index) < len(chunks) and chunks[int(index)] is not None:
                web = chunks[int(index)]
                collector.add(_attr(web, "uri"), _attr(web, "title"), span=span)
    for web in chunks:
        if web is not None:
            collector.add(_attr(web, "uri"), _attr(web, "title"))
    return collector.result()


def openai_grounding(response: Any) -> dict[str, Any] | None:
    """Normalize Responses API ``url_citation`` annotations.

    ``output_text`` concatenates every ``output_text`` content part in order,
    so annotation offsets are shifted by the length of the parts before them.
    """

    collector = _SourceCollector("openai")
    offset = 0
    for item in _attr(response, "output") or []:
        item_type = _attr(item, "type")
        if item_type == "web_search_call":
            action = _attr(item, "action")
            collector.add_query(_attr(action, "query") if action else None)
            continue
        if item_type != "message":
            continue
        for part in _attr(item, "content") or []:
            if _attr(part, "type") != "output_text":
                continue
            part_text = str(_attr(part, "text") or "")
            for annotation in _attr(part, "annotations") or []:
                if _attr(annotation, "type") != "url_citation":
                    continue
                start = _attr(annotation, "start_index")
                end = _attr(annotation, "end_index")
                span = (
                    (offset + int(start), offset + int(end))
                    if isinstance(start, int) and isinstance(end, int)
                    else None
                )
                collector.add(
                    _attr(annotation, "url"), _attr(annotation, "title"), span=span
                )
            offset += len(part_text)
    return collector.result()


def anthropic_answer_and_grounding(
    content: list[Any],
) -> tuple[str, dict[str, Any] | None]:
    """Join Claude's answer text and collect its web citations.

    Text written before the last search result is the model narrating its
    searches ("Let me look that up"), not the answer, so it is dropped.
    """

    blocks = list(content or [])
    last_result = max(
        (
            index
            for index, block in enumerate(blocks)
            if _attr(block, "type") == "web_search_tool_result"
        ),
        default=-1,
    )
    collector = _SourceCollector("anthropic")
    for block in blocks:
        if _attr(block, "type") == "server_tool_use":
            tool_input = _attr(block, "input")
            collector.add_query(_attr(tool_input, "query") if tool_input else None)
    text = ""
    for index, block in enumerate(blocks):
        if _attr(block, "type") != "text" or index < last_result:
            continue
        block_text = str(_attr(block, "text") or "")
        start = len(text)
        text += block_text
        for citation in _attr(block, "citations") or []:
            if _attr(citation, "type") != "web_search_result_location":
                continue
            collector.add(
                _attr(citation, "url"),
                _attr(citation, "title"),
                span=(start, len(text)) if block_text.strip() else None,
                cited_text=_attr(citation, "cited_text"),
            )
    return text, collector.result()
