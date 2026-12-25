"""G02/G03. Match persisted citations to the saved answer across desktop reads."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest

from backend.governed_execution.contracts import GovernedContext, GovernedRequest
from backend.governed_execution.validation import validate_output
from backend.governed_execution.web_evidence import apply_web_grounding
from backend.llm_gateway.gateway import LLMGateway
from backend.llm_gateway.web_grounding import anthropic_answer_and_grounding
from extensions import db
from models import ChatSession, TraceExport, TraceRun, User

URL = "https://example.org/schedule"
TITLE = "Café schedule"
FIRST = "Morning – 07:00.\nOpen weekdays."
SECOND = "Weekends open at 09:30."
PHRASE = "The café opens daily ☕."
QUOTES = (FIRST, SECOND, FIRST, None)


def _block(index, quote):
    return SimpleNamespace(
        type="text",
        text=(" " if index else "") + PHRASE,
        citations=[
            SimpleNamespace(
                type="web_search_result_location",
                url=URL,
                title=TITLE,
                cited_text=quote,
            )
        ],
    )


async def _save(owner, session_id):
    query = "When does it open?"
    context = GovernedContext(
        request=GovernedRequest(
            messages=[{"role": "user", "content": query}],
            user_id=owner,
            session_id=session_id,
        )
    )
    text, grounding = anthropic_answer_and_grounding(
        [_block(index, quote) for index, quote in enumerate(QUOTES)]
    )
    answer, _ = apply_web_grounding(
        context, text, grounding, provider="anthropic", model="test"
    )
    assert answer == " ".join(
        f"{PHRASE[:-1]} [{label}]." for label in ("S1", "S2", "S1", "S3")
    )
    validation = validate_output(
        answer,
        context.evidence,
        mode="standard",
        governance_engine=SimpleNamespace(
            apply_output_controls=lambda text: (text, "public", [])
        ),
    )
    assert len(validation["citations"]) == len(QUOTES)
    assert all(row.status == "insufficient" for row in validation["claims"])
    payload = {
        "contract_version": "governed.v1",
        "ok": True,
        "status": "completed",
        "answer": answer,
        "provider_used": "anthropic",
        "model_used": "test",
        "evidence": [row.to_dict() for row in context.evidence],
        **{
            key: [row.to_dict() for row in validation[key]]
            for key in ("claims", "citations", "validators")
        },
        "trace": [],
        "usage": {},
        "metadata": {},
    }
    gateway = LLMGateway(db_session=db.session)
    with patch("backend.dataset_exporter.runtime_capture.maybe_stage_training_capture"):
        assert await gateway._create_trace_run(
            payload, query, context.trace_id, str(owner), session_id, "test"
        )
    receipt = await gateway._save_chat_message(
        session_id, owner, "assistant", answer, context.trace_id, "standard"
    )
    assert receipt.ok
    return context.trace_id, answer


@pytest.fixture
def saved(app, authenticated_client, monkeypatch):
    monkeypatch.setattr(
        "backend.services.rag_service.get_rag_service",
        lambda: SimpleNamespace(store_chat_message=lambda *args, **kwargs: True),
    )
    with app.app_context():
        owner = User.query.filter_by(username="testuser").one().id
        session_id = uuid4()
        db.session.add(ChatSession(id=session_id, user_id=owner, mode="chat"))
        db.session.commit()
        run_id, answer = asyncio.run(_save(owner, str(session_id)))
        db.session.remove()
    response = authenticated_client.get(
        f"/api/v1/gateway/sessions/{session_id}/messages"
    )
    assert response.status_code == 200
    (message,) = response.get_json()["messages"]
    assert message["role"] == "assistant"
    assert (message["run_id"], message["content"]) == (run_id, answer)
    return message


def _assert_matches(bundle, message):
    answer = message["content"]
    assert bundle["run"]["final_answer"] == answer
    assert bundle["run"]["run_id"] == message["run_id"]
    sources = {row["evidence_id"]: row for row in bundle["evidence"]}
    claims = {row["claim_id"]: row for row in bundle["claims"]}
    assert len(sources) == 3
    assert len(bundle.get("citations", [])) == len(QUOTES)
    ordered = sorted(bundle["citations"], key=lambda item: item["answer_span_start"])
    assert [item["label"] for item in ordered] == ["S1", "S2", "S1", "S3"]
    assert len({item["citation_id"] for item in ordered}) == 4
    last_end = 0
    for item, quote in zip(ordered, QUOTES, strict=True):
        start, end = item["answer_span_start"], item["answer_span_end"]
        assert start >= last_end and answer[start:end] == f"[{item['label']}]"
        last_end = end
        source = sources[item["evidence_id"]]
        assert source["run_id"] == item["run_id"] == message["run_id"]
        assert item["source_id"] == source["source_id"]
        assert item["claim_id"] in claims
        assert source["source_type"] == "web_search"
        assert source["source"]["authority"] == "low"
        assert source["locator"]["url"] == source["source"]["origin"] == URL
        expected = f"{TITLE}\n{URL}" + (f"\n{quote}" if quote else "")
        assert source["snippet"] == expected
    return ordered


def test_saved_chat_preserves_each_repeated_citation(saved, authenticated_client):
    response = authenticated_client.get(f"/api/v1/trace/runs/{saved['run_id']}/bundle")
    assert response.status_code == 200
    _assert_matches(response.get_json(), saved)


def test_export_download_preserves_citations_and_positions(
    app, saved, authenticated_client
):
    route = f"/api/v1/trace/runs/{saved['run_id']}"
    original = authenticated_client.get(route + "/bundle").get_json()
    expected = _assert_matches(original, saved)
    response = authenticated_client.post(route + "/export", json={"sign_bundle": False})
    assert response.status_code == 200
    document = response.get_json()
    assert document["bundle"]["citations"] == expected
    assert _assert_matches(document["bundle"], saved) == expected
    assert "citations" in document["manifest"]["section_hashes"]
    with app.app_context():
        db.session.remove()
        record = TraceExport.query.filter_by(run_id=UUID(saved["run_id"])).one()
        download_url = record.bundle_ref
        db.session.remove()
    downloaded = authenticated_client.get(download_url)
    assert downloaded.status_code == 200
    assert downloaded.get_json() == document
    assert _assert_matches(downloaded.get_json()["bundle"], saved) == expected


def test_new_exports_do_not_rebuild_historical_payloads(
    app, authenticated_client, saved
):
    run_id = saved["run_id"]
    historical = {
        "manifest": {"version": "1.1"},
        "bundle": {"run": {"run_id": run_id}, "evidence": []},
    }
    previous_id = uuid4()
    empty_run = uuid4()
    with app.app_context():
        owner = User.query.filter_by(username="testuser").one().id
        db.session.add(
            TraceExport(
                export_id=previous_id,
                run_id=UUID(run_id),
                user_id=owner,
                format="json",
                destination="download",
                status="ready",
                payload=historical,
            )
        )
        db.session.add(
            TraceRun(
                run_id=empty_run,
                user_id=owner,
                status="pass",
                input_message="No references",
            )
        )
        db.session.commit()
        db.session.remove()
    for key, expected_count in ((run_id, 4), (empty_run, 0)):
        response = authenticated_client.post(
            f"/api/v1/trace/runs/{key}/export", json={"sign_bundle": False}
        )
        assert response.status_code == 200
        bundle = response.get_json()["bundle"]
        assert len(bundle["citations"]) == expected_count
        assert all(link["run_id"] == str(key) for link in bundle["citations"])
    download = authenticated_client.get(f"/api/v1/trace/exports/{previous_id}/download")
    assert download.status_code == 200
    assert download.get_json() == historical


@pytest.mark.parametrize("encrypted", [False, True], ids=["signed", "encrypted"])
def test_download_reconstructs_claim_decisions_without_execution(
    app, saved, authenticated_client, monkeypatch, encrypted
):
    """A reviewer can verify and read the saved decision without a new run."""
    from cryptography.fernet import Fernet

    from backend.security.integrity import sha256_hex, verify_hmac_sha256

    key = Fernet.generate_key()
    secret = uuid4().hex
    monkeypatch.setenv("TRACE_EXPORT_HMAC_SECRET", secret)
    monkeypatch.setenv("TRACE_EXPORT_FERNET_KEY", key.decode("ascii"))
    run_id = UUID(saved["run_id"])

    def persisted_runs():
        with app.app_context():
            db.session.remove()
            return set(db.session.query(TraceRun.run_id).all())

    before = persisted_runs()
    assert (run_id,) in before
    with (
        patch.object(
            LLMGateway, "execute", side_effect=AssertionError("new run")
        ) as execute,
        patch.object(
            LLMGateway, "process", side_effect=AssertionError("dispatch")
        ) as process,
    ):
        response = authenticated_client.post(
            f"/api/v1/trace/runs/{run_id}/export",
            json={"sign_bundle": True, "encrypt_bundle": encrypted},
        )
        assert response.status_code == 200
        with app.app_context():
            db.session.remove()
            url = TraceExport.query.filter_by(run_id=run_id).one().bundle_ref
            db.session.remove()
        download = authenticated_client.get(url)
        assert download.status_code == 200
        execute.assert_not_called()
        process.assert_not_called()
    assert persisted_runs() == before

    document = download.get_json()
    manifest = document["manifest"]
    assert manifest["encrypted"] is encrypted
    assert manifest["signature_algorithm"] == "hmac-sha256"
    if encrypted:
        assert "bundle" not in document
        bundle = json.loads(
            Fernet(key).decrypt(document["payload_encrypted"].encode("ascii"))
        )
    else:
        bundle = document["bundle"]
    assert verify_hmac_sha256(bundle, secret, manifest["bundle_signature"])
    assert sha256_hex(bundle) == manifest["bundle_hash"]
    for name in ("run", "claims", "citations", "evidence"):
        assert sha256_hex(bundle[name]) == manifest["section_hashes"][name]

    citations = _assert_matches(bundle, saved)
    claims = {row["claim_id"]: row for row in bundle["claims"]}
    assert len(claims) == len(citations) == 4
    assert {link["claim_id"] for link in citations} == set(claims)
    answer = bundle["run"]["final_answer"]
    for link in citations:
        claim = claims[link["claim_id"]]
        assert claim["run_id"] == str(run_id)
        span = claim["answer_span"]
        assert answer[span["start"] : span["end"]] == claim["text"]
        assert (
            span["start"]
            <= link["answer_span_start"]
            < link["answer_span_end"]
            <= span["end"]
        )
        support = claim["support"]
        assert support["citation_ids"] == [link["citation_id"]]
        assert support["status"] == "insufficient"
        assert support["evidence_ids"] == []
