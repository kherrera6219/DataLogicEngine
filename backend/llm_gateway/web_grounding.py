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
        self._sources: dict[tuple[str, str | None], dict[str, Any]] = {}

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
        quote = cited_text.strip() if isinstance(cited_text, str) else ""
        if len(quote) > 2000:
            # A truncated prefix could merge two distinct source passages.
            # Retain the consulted URL without asserting a supported span.
            quote = ""
            span = None
        entry = self._sources.setdefault(
            (url_text, quote or None),
            {"url": url_text, "title": None, "cited_text": quote or None, "spans": []},
        )
        if title and not entry["title"]:
            entry["title"] = str(title).strip()[:500]
        if span is not None and span[1] > span[0] and list(span) not in entry["spans"]:
            entry["spans"].append([span[0], span[1]])

    def result(self) -> dict[str, Any] | None:
        if not self._sources and not self.queries:
            return None
        return {
            "provider": self.provider,
            "queries": list(self.queries),
            "sources": list(self._sources.values()),
        }


def _attr(value: Any, name: str) -> Any:
    if isinstance(value, dict):
        return value.get(name)
    return getattr(value, name, None)


def _google_parts(candidate: Any, answer: str) -> dict[int, tuple[int, str]]:
    """Map original part indices to their locations in the SDK's visible text."""
    parts = _attr(_attr(candidate, "content"), "parts")
    if not parts:
        return {0: (0, answer)}
    visible: dict[int, tuple[int, str]] = {}
    offset = 0
    for index, part in enumerate(parts):
        text = _attr(part, "text")
        if not isinstance(text, str) or _attr(part, "thought") is True:
            continue
        if not answer.startswith(text, offset):
            return {}
        visible[index] = (offset, text)
        offset += len(text)
    return visible if offset == len(answer) else {}


def _byte_span(
    part: tuple[int, str], start: Any, end: Any, expected: str
) -> tuple[int, int] | None:
    """Require exact UTF-8 boundaries and a matching segment when supplied."""
    offset, text = part
    if start is None:
        start = 0
    if type(start) is not int or type(end) is not int or not 0 <= start < end:
        return None
    try:
        encoded = text.encode("utf-8")
        if end > len(encoded):
            return None
        prefix = encoded[:start].decode("utf-8")
        passage = encoded[start:end].decode("utf-8")
    except UnicodeError:
        return None
    if not passage.strip() or (expected and expected != passage):
        return None
    pos = offset + len(prefix)
    return pos, pos + len(passage)


def _google_spans(
    supports: list[Any], parts: dict[int, tuple[int, str]]
) -> dict[int, tuple[int, int]]:
    """Resolve explicit positions first, then unambiguous text-only supports."""
    spans: dict[int, tuple[int, int]] = {}
    pending: dict[tuple[int | None, str], list[int]] = {}
    for index, support in enumerate(supports):
        segment = _attr(support, "segment")
        part = _attr(segment, "part_index")
        if part is not None and (type(part) is not int or part not in parts):
            continue
        expected = _attr(segment, "text")
        if expected is not None and not isinstance(expected, str):
            continue
        start = _attr(segment, "start_index")
        end = _attr(segment, "end_index")
        if start is None and end is None:
            if expected and expected.strip():
                pending.setdefault((part, expected), []).append(index)
            continue
        # Omitted part and start indices default to zero. An invalid byte
        # range must never be repaired by finding the same words elsewhere.
        target = parts.get(0 if part is None else part)
        if target is not None:
            span = _byte_span(target, start, end, expected or "")
            if span is not None:
                spans[index] = span

    used = set(spans.values())
    # Use part-specific matches before considering unscoped text. Distinct
    # overlapping passages are possible, so advance one character per match.
    for part, excerpt in sorted(pending, key=lambda key: key[0] is None):
        indices = pending[part, excerpt]
        matches: list[tuple[int, int]] = []
        for number, (offset, text) in parts.items():
            if part is not None and number != part:
                continue
            pos = text.find(excerpt)
            while pos >= 0 and len(matches) <= len(indices):
                occurrence = (offset + pos, offset + pos + len(excerpt))
                if occurrence not in used:
                    matches.append(occurrence)
                pos = text.find(excerpt, pos + 1)
        if len(matches) == len(indices):
            spans.update(zip(indices, matches, strict=True))
            used.update(matches)
    return spans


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
    supports = list(_attr(metadata, "grounding_supports") or [])
    spans = _google_spans(supports, _google_parts(candidates[0], text))
    for position, support in enumerate(supports):
        indices = _attr(support, "grounding_chunk_indices")
        if not isinstance(indices, (list, tuple)):
            continue
        for index in indices:
            if type(index) is not int or not 0 <= index < len(chunks):
                continue
            web = chunks[index]
            if web is not None:
                collector.add(
                    _attr(web, "uri"), _attr(web, "title"), span=spans.get(position)
                )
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
                    (offset + start, offset + end)
                    if type(start) is int
                    and type(end) is int
                    and 0 <= start < end <= len(part_text)
                    and part_text[start:end].strip()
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
