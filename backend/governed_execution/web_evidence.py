"""Turn provider-reported web sources into cited governed evidence.

The provider searched the web and says which passages each page supports.
Those pages become ``EvidenceRecord`` entries labelled after the locally
retrieved ones (S{n+1}, S{n+2}, ...) and the labels are written inline at the
end of each supported passage, so the answer reads like a cited answer and the
existing claim, citation and trace machinery records them.

Nothing here verifies a page. The records say so (``provider_reported`` and
``independently_verified: False``), carry ``authority: low``, and leave quality,
freshness and provenance scores unmeasured, so the governance score cannot be
lifted by a source nobody checked. Evidence text is the page title, URL and,
when the provider returns it, the page's own quoted text. It is never the
answer's own sentence, which would let the answer validate itself.
"""

from __future__ import annotations

from hashlib import sha256
from typing import Any

from backend.governed_execution.contracts import (
    EvidenceRecord,
    GovernedContext,
    SourceRecord,
)
from backend.security.content_defense import evaluate_untrusted_content

CLOUD_PROVIDER_TYPES = frozenset({"google", "openai", "anthropic"})
WEB_SOURCE_TYPE = "web_search"


def _web_source_id(url: str, quote: str = "") -> str:
    # Preserve the URL-only identity for unquoted references. Two excerpts
    # from one page have distinct IDs but still share a single origin.
    identity = f"{url}\0{quote}" if quote else url
    return "web_" + sha256(identity.encode("utf-8")).hexdigest()[:24]


def _insert_labels(answer: str, inserts: dict[int, list[str]]) -> str:
    """Write ``[S#]`` markers at span ends, last position first."""

    text = answer
    for position in sorted(inserts, reverse=True):
        before = text[:position]
        # Skip a label the model already wrote at this exact spot.
        labels = [
            label
            for label in inserts[position]
            if not before.rstrip(" .!?").endswith(f"[{label}]")
        ]
        if not labels:
            continue
        markers = "".join(f"[{label}]" for label in labels)
        # Keep the marker inside the sentence: "... ion thrust [S3]." not "...thrust. [S3]"
        if before and before[-1] in ".!?" and not before.endswith(("...", "..")):
            text = f"{before[:-1]} {markers}{before[-1]}{text[position:]}"
        else:
            spacer = "" if not before or before[-1].isspace() else " "
            text = f"{before}{spacer}{markers}{text[position:]}"
    return text


def apply_web_grounding(
    context: GovernedContext,
    answer: str,
    grounding: dict[str, Any] | None,
    *,
    provider: str,
    model: str,
) -> tuple[str, dict[str, Any]]:
    """Add cited web sources to ``context.evidence`` and label the answer.

    Only sources the provider tied to a passage of this answer become
    evidence; consulted-but-uncited pages stay in the returned summary, so the
    evidence list never holds a source the answer does not cite.
    """

    summary: dict[str, Any] = {
        "requested": True,
        "provider": provider,
        "queries": [],
        "cited_sources": 0,
        "consulted_sources": 0,
        "flagged_sources": 0,
        "quarantined_sources": 0,
        "quarantined": [],
    }
    if not isinstance(grounding, dict):
        summary["status"] = "no_grounding_returned"
        return answer, summary
    sources = [
        item for item in grounding.get("sources") or [] if isinstance(item, dict)
    ]
    summary["queries"] = [str(query) for query in grounding.get("queries") or []][:10]
    summary["consulted_sources"] = len(sources)

    by_id = {
        item.source_id: item
        for item in context.evidence
        if item.source_type == WEB_SOURCE_TYPE and item.locator.get("url")
    }
    quarantined_ids: set[str] = set()
    next_label = len(context.evidence) + 1
    inserts: dict[int, list[str]] = {}
    cited = 0
    for source in sources:
        raw_spans = source.get("spans")
        if not isinstance(raw_spans, (list, tuple)):
            continue
        spans = [
            span
            for span in raw_spans
            if isinstance(span, (list, tuple))
            and len(span) == 2
            and type(span[0]) is int
            and type(span[1]) is int
            and 0 <= span[0] < span[1] <= len(answer)
            and answer[span[0] : span[1]].strip()
        ]
        url = str(source.get("url") or "").strip()
        if not spans or not url.startswith(("https://", "http://")):
            continue
        cited_text = str(source.get("cited_text") or "").strip()
        if len(cited_text) > 2000:
            continue
        source_id = _web_source_id(url, cited_text)
        if source_id in quarantined_ids:
            continue
        record = by_id.get(source_id)
        if record is None:
            title = str(source.get("title") or url)[:500]
            defended_input = "\n".join(part for part in (title, cited_text) if part)
            normalized_content, defense = evaluate_untrusted_content(defended_input)
            flagged = (
                defense.disposition != "approved" or not defense.safe_for_retrieval
            )
            quarantined = not defense.safe_for_retrieval
            if quarantined:
                quarantined_ids.add(source_id)
                summary["quarantined_sources"] += 1
                summary["flagged_sources"] += 1
                summary["quarantined"].append(
                    {
                        "source_id": source_id,
                        "url": url,
                        "disposition": defense.disposition,
                        "categories": list(defense.categories),
                    }
                )
                continue
            if flagged:
                summary["flagged_sources"] += 1
                text = "\n".join(part for part in (url, normalized_content) if part)
            else:
                text = "\n".join(part for part in (title, url, cited_text) if part)
            record = EvidenceRecord(
                source_id=source_id,
                citation_label=f"S{next_label}",
                text=text,
                source_type=WEB_SOURCE_TYPE,
                title=title,
                locator={"url": url},
                metadata={
                    "origin": "provider_web_search",
                    "provider": provider,
                    "model": model,
                    "provider_reported": True,
                    "independently_verified": False,
                    "authority": "low",
                    "retrieval_method": "provider_web_search",
                    "source_text_available": bool(cited_text),
                    "content_defense": defense.to_dict(),
                    "content_defense_disposition": defense.disposition,
                    "content_defense_safe": defense.safe_for_retrieval,
                    "content_flagged": flagged,
                    "quarantined": False,
                },
                source=SourceRecord(
                    source_id=source_id,
                    source_type=WEB_SOURCE_TYPE,
                    origin=url,
                    title=title,
                ),
            )
            record.bind_to_trace(context.trace_id)
            context.evidence.append(record)
            by_id[source_id] = record
            next_label += 1
            cited += 1
        for span in spans:
            inserts.setdefault(int(span[1]), [])
            if record.citation_label not in inserts[int(span[1])]:
                inserts[int(span[1])].append(record.citation_label)
    summary["cited_sources"] = cited
    summary["status"] = "cited" if cited else "no_cited_sources"
    return _insert_labels(answer, inserts), summary


def index_cited_web_sources(
    evidence: list[EvidenceRecord],
    answer: str,
    *,
    rag_service: Any | None = None,
) -> dict[str, Any]:
    """Save the web sources a released answer cites into the local index.

    They land in the ``web_sources`` collection, apart from the trusted
    validated-memory store, so later questions can retrieve them as
    low-authority, provider-reported evidence. Only the page title, link and
    the page text the provider quoted are stored, never the user's question.
    """

    cited = [
        item
        for item in evidence
        if item.source_type == WEB_SOURCE_TYPE
        and not item.metadata.get("from_local_web_index")
        and not item.metadata.get("quarantined")
        and item.metadata.get("content_defense_safe") is not False
        and f"[{item.citation_label}]" in answer
    ]
    status: dict[str, Any] = {"attempted": len(cited), "stored": 0, "failed": 0}
    if not cited:
        return status
    if rag_service is None:
        from backend.services.rag_service import get_rag_service

        rag_service = get_rag_service()
    for item in cited:
        stored = rag_service.store_web_source(
            item.source_id,
            item.text,
            {
                "url": item.locator.get("url"),
                "title": item.title,
                "provider": item.metadata.get("provider"),
                "source_text_available": bool(
                    item.metadata.get("source_text_available")
                ),
                "content_hash": item.content_hash,
                "captured_at": item.retrieved_at,
            },
        )
        status["stored" if stored else "failed"] += 1
    return status
