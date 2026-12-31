"""Prove observable rejection, resource cleanup and bounded work without live providers."""

import asyncio
import hashlib
import io
import json
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from flask import Flask, jsonify, Response, send_file
import pytest

from backend.llm_gateway.gateway import CircuitBreaker
from backend.middleware.etag import etag_middleware
from backend.middleware.owner_admission import install_owner_admission
from backend.observability.latency_slo import latency_slo_prometheus_lines
from backend.security.security_headers import SecurityHeadersMiddleware
from backend.services import document_processor as documents
from backend.services import rag_service as rag
from backend.services.video_service import VideoAnalysisError, VideoService
from backend.storage.data_at_rest import _probe_bitlocker


def test_single_half_open_probe_and_cleanup():
    breaker = CircuitBreaker("synthetic", 1, 60)
    breaker.record_failure()
    breaker.last_failure_time = datetime.now(UTC) - timedelta(minutes=5)
    with ThreadPoolExecutor(max_workers=12) as workers:
        assert sum(workers.map(lambda _: breaker.can_execute(), range(32))) == 1
    with ExitStack() as stack:
        assert breaker.register_probe_cleanup(stack)
        assert not breaker.can_execute()
    assert breaker.state == "OPEN"
    breaker.last_failure_time = datetime.now(UTC) - timedelta(minutes=5)
    assert breaker.can_execute()
    breaker.record_success()
    assert breaker.can_execute() and breaker.state == "CLOSED"


def test_owner_limit_holds_stream_and_releases_on_exception():
    test_app = Flask(__name__)
    test_app.testing = True
    install_owner_admission(test_app, lambda: True)

    @test_app.post("/expensive")
    def process_document():
        return Response(iter([b"payload", b"second"]))

    @test_app.get("/browse")
    def browse():
        return "OK"

    @test_app.post("/fail")
    def analyze_video():
        raise RuntimeError("fixture")

    client = test_app.test_client()
    pending = client.post("/expensive", buffered=False)
    try:
        denied = client.post("/expensive")
        assert denied.status_code == 429 and denied.headers["Retry-After"] == "2"
        assert denied.get_json()["code"] == "OWNER_BUSY"
        assert client.get("/browse").status_code == 200
    finally:
        pending.close()
    with pytest.raises(RuntimeError):
        client.post("/fail")
    assert client.post("/expensive", buffered=True).data == b"payloadsecond"


def test_export_file_can_be_closed_early_and_requested_again():
    app = Flask(__name__)
    install_owner_admission(app, lambda: True)

    @app.get("/export")
    def export_dataset_endpoint():
        return send_file(io.BytesIO(b"data" * 4096), download_name="fixture.csv")

    client = app.test_client()
    for _ in range(2):
        reply = client.get("/export", buffered=False)
        try:
            assert reply.status_code == 200
            assert client.get("/export").status_code == 429
        finally:
            reply.close()


def test_owner_download_etag_conditional_cleanup_and_disconnect():
    app = Flask(__name__)
    app.after_request(etag_middleware())
    install_owner_admission(app, lambda: True)
    payload = b"data" * 8192
    files = []

    @app.get("/export")
    def export_audit_logs_route():
        files.append(io.BytesIO(payload))
        return send_file(files[-1], download_name="fixture.csv")

    client = app.test_client()
    digest = f'"{hashlib.sha256(payload).hexdigest()}"'
    with client.get("/export", buffered=False) as pending:
        assert pending.headers["ETag"] == digest
        assert pending.content_length == len(payload)
        with client.get("/export") as busy:
            assert busy.status_code == 429
            assert busy.headers["Retry-After"] == "2"
            assert busy.get_json()["code"] == "OWNER_BUSY"
    assert files[-1].closed
    with client.get("/export", headers={"If-None-Match": digest}) as unchanged:
        assert unchanged.status_code == 304
        assert unchanged.get_data() == b""
        assert files[-1].closed
        with client.get("/export", headers={"If-None-Match": '"other"'}) as current:
            assert current.status_code == 200
            assert current.get_data() == payload
            # Full consumption frees the slot even before close.
            with client.get("/export") as following:
                assert following.status_code == 200
    assert len(files) == 4 and all(f.closed for f in files)


def test_owner_stream_keeps_automatic_length_and_releases_on_bodyless_response():
    app = Flask(__name__)
    app.after_request(etag_middleware())
    install_owner_admission(app, lambda: True)

    @app.get("/export")
    def export_dataset_endpoint():
        return Response(iter([b"first", b"second"]))

    @app.post("/empty")
    def export_usage_ledger():
        return Response(iter(()), status=204)

    client = app.test_client()
    with client.post("/empty") as empty:
        assert empty.status_code == 204
        with client.get("/export") as response:
            assert response.content_length == len(b"firstsecond")
            assert response.data == b"firstsecond"


def test_owner_stream_releases_on_iterator_failure():
    app = Flask(__name__)
    install_owner_admission(app, lambda: True)

    @app.post("/stream")
    def gateway_chat_stream():
        def parts():
            yield b"first"
            raise RuntimeError("delivery failed")

        return Response(parts())

    client = app.test_client()
    with client.post("/stream") as response:
        with pytest.raises(RuntimeError, match="delivery failed"):
            response.get_data()
        with client.post("/stream") as first, client.post("/stream") as second:
            assert first.status_code == second.status_code == 200
            with client.post("/stream") as third:
                assert third.status_code == 429


def test_owner_stream_processing_error_releases_file_and_slot():
    app = Flask(__name__)
    app.testing = True
    files = []

    @app.after_request
    def stop_first_response(response):
        if len(files) == 1:
            raise RuntimeError("response processing failed")
        return response

    install_owner_admission(app, lambda: True)

    @app.get("/export")
    def export_audit_logs_route():
        files.append(io.BytesIO(b"data" * 8192))
        return send_file(files[-1], download_name="fixture.csv")

    client = app.test_client()
    with pytest.raises(RuntimeError, match="response processing failed"):
        client.get("/export")
    assert files[0].closed
    with client.get("/export") as following:
        assert following.status_code == 200
    assert files[-1].closed


def test_owner_stream_replacement_preserves_source_close_and_length():
    app = Flask(__name__)
    sources = []

    @app.after_request
    def encode(response):
        if response.status_code == 200:
            response.response = iter((b"encoded", b" stream"))
            response.headers.pop("Content-Length", None)
        return response

    install_owner_admission(app, lambda: True)

    @app.post("/export")
    def export_dataset_endpoint():
        sources.append(io.BytesIO(b"source"))
        return send_file(sources[-1], download_name="fixture.csv")

    client = app.test_client()
    with client.post("/export") as pending:
        assert pending.content_length is None
        with client.post("/export") as busy:
            assert busy.status_code == 429
        assert pending.data == b"encoded stream"
    assert sources[0].closed


def test_propagated_request_error_releases_only_its_own_counter(app):
    from app import track_request_metrics_start

    metrics = app.extensions["dle_runtime"].metrics
    before = metrics.inflight_requests
    with pytest.raises(RuntimeError, match="interrupted"):
        with app.test_request_context("/api/v1/gateway/chat", method="POST"):
            track_request_metrics_start()
            assert metrics.inflight_requests == before + 1
            raise RuntimeError("interrupted")
    assert metrics.inflight_requests == before
    with app.test_request_context("/api/v1/gateway/runs"):
        pass
    assert metrics.inflight_requests == before


def test_local_assets_and_no_store_for_json_and_api():
    test_app = Flask(__name__)
    SecurityHeadersMiddleware(test_app)
    test_app.add_url_rule("/api/file", "file", lambda: Response("ok"))
    test_app.add_url_rule("/json", "json", lambda: jsonify({"state": "fixture"}))
    for route in ("/api/file", "/json"):
        headers = test_app.test_client().get(route).headers
        assert "no-store" in headers["Cache-Control"]
        assert "https:" not in headers["Content-Security-Policy"]
        assert "object-src 'none'" in headers["Content-Security-Policy"]


@pytest.mark.parametrize(
    "state,expected",
    [
        ({"ConversionStatus": 1, "ProtectionStatus": 1}, "protected"),
        ({"ConversionStatus": 1, "ProtectionStatus": 0}, "not_protected"),
        ({"ConversionStatus": 2, "ProtectionStatus": 1}, "not_protected"),
        ({"ConversionStatus": True, "ProtectionStatus": 1}, "probe_failed"),
        ({}, "probe_failed"),
    ],
)
def test_volume_protection_requires_numeric_states(state, expected):
    with patch(
        "backend.storage.data_at_rest.subprocess.run",
        return_value=SimpleNamespace(stdout=json.dumps(state)),
    ) as probe:
        assert _probe_bitlocker("C:").status == expected
        assert _probe_bitlocker("unknown").status == "volume_unknown"
        probe.assert_called_once()


def test_inactive_samples_do_not_report_within_target(monkeypatch):
    monkeypatch.setenv("LATENCY_SLO_MIN_SAMPLES", "1000000")
    payload = "\n".join(latency_slo_prometheus_lines())
    assert 'ai_latency_slo_violation{provider="all",percentile="p95"} NaN' in payload
    assert (
        'connector_latency_slo_violation{connector="all",percentile="p99"} NaN'
        in payload
    )


def test_reuse_local_cache_without_spurious_ping(monkeypatch):
    monkeypatch.setenv("USE_REDIS", "true")
    monkeypatch.setattr(
        "backend.storage.runtime_endpoints.runtime_redis_url",
        lambda: "redis://127.0.0.1:6379/0",
    )
    monkeypatch.setattr(rag, "_embedding_clients", {})
    with patch("redis.Redis.from_url") as factory:
        service = rag.RAGService()
        assert service._embedding_cache_key("same", 12) != service._embedding_cache_key(
            "same", 24
        )
        assert service._redis_embedding_client() is service._redis_embedding_client()
        factory.assert_called_once()
        factory.return_value.ping.assert_not_called()
        rag.close_embedding_cache()
        factory.return_value.close.assert_called_once()


def test_word_expansion_and_pdf_text_bounds_before_success(monkeypatch):
    dp = documents.DocumentProcessor()
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("word/document.xml", b"synthetic" * 50)
    monkeypatch.setattr(documents, "MAX_EXPANDED_BYTES", 200)
    with patch("docx.Document") as reader, pytest.raises(ValueError):
        dp.process_file(
            archive.getvalue(),
            "test.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
    reader.assert_not_called()
    with patch("pypdf.PdfReader") as pdf:
        pdf.return_value.is_encrypted = False
        page = MagicMock()
        page.extract_text.return_value = "synthetic"
        pdf.return_value.pages = [page, page]
        monkeypatch.setattr(documents, "MAX_PAGES", 1)
        with pytest.raises(ValueError):
            dp.process_file(b"fixture", "test.pdf", "application/pdf")
        page.extract_text.assert_not_called()
        monkeypatch.setattr(documents, "MAX_PAGES", 2)
        monkeypatch.setattr(documents, "MAX_TEXT_CHARS", 12)
        with pytest.raises(ValueError):
            dp.process_file(b"fixture", "test.pdf", "application/pdf")


def test_failed_video_never_returns_summary_or_detail():
    gateway = SimpleNamespace(
        process=AsyncMock(return_value=SimpleNamespace(ok=False, error="sensitive"))
    )
    service = VideoService(llm_gateway=gateway)
    with patch.object(service, "extract_frames_sync", return_value=[b"synthetic"]):
        with pytest.raises(VideoAnalysisError) as error:
            asyncio.run(service.analyze_video(b"video"))
        assert "sensitive" not in str(error.value)
    with patch("backend.services.video_service.CV2") as cv:
        cap = cv.VideoCapture.return_value
        cap.get.return_value = 30
        cap.read.side_effect = RuntimeError("fixture")
        with pytest.raises(RuntimeError):
            service.extract_frames_sync(b"video")
        cap.release.assert_called_once()
