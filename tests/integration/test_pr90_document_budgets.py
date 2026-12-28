"""SEC-05 / API-06. Synthetic document limits at upload, extraction and ingestion."""

from dataclasses import replace
from io import BytesIO
import json
from pathlib import Path
from threading import Event
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

from backend.routes import multimodal_routes
from backend.services import document_processor as documents


ROOT = Path(__file__).resolve().parents[2]
PICKER = json.loads(
    (ROOT / "frontend/lib/chat-upload-policy.json").read_text(encoding="utf-8")
)["document"]
ENDPOINT = "/api/v1/multimodal/document/process"
TEXT = "fixture-only café\nsecond paragraph"


def _file(extension):
    if extension == ".txt":
        return TEXT.encode()
    with BytesIO() as stream:
        if extension == ".pdf":
            from pypdf import PdfWriter

            with PdfWriter() as writer:
                writer.add_blank_page(width=100, height=100)
                writer.add_blank_page(width=100, height=100)
                writer.write(stream)
        elif extension == ".docx":
            from docx import Document

            doc = Document()
            for line in TEXT.splitlines():
                doc.add_paragraph(line)
            doc.save(stream)
        else:
            import cv2
            import numpy as np

            ok, pixels = cv2.imencode(extension, np.zeros((6, 8, 3), dtype=np.uint8))
            assert ok
            return pixels.tobytes()
        return stream.getvalue()


def _word_sizes(data):
    with BytesIO(data) as stream, ZipFile(stream) as archive:
        entries = archive.infolist()
        return len(entries), sum(item.file_size for item in entries)


def _exact_budget(data, limit):
    if limit == "MAX_TEXT_CHARS":
        return len(TEXT)
    if limit == "MAX_PAGES":
        return 2
    entries, expanded = _word_sizes(data)
    return {"MAX_ENTRIES": entries, "MAX_EXPANDED_BYTES": expanded}[limit]


@pytest.fixture
def processor(app, monkeypatch):
    reader = documents.DocumentProcessor()
    monkeypatch.setitem(app.extensions, "dle_document_processor", reader)
    return reader


@pytest.mark.parametrize("extension", sorted(PICKER["mime_by_extension"]))
def test_authenticated_document_part_boundary(
    authenticated_client, processor, monkeypatch, extension
):
    from backend.services import image_ocr

    # Accept using the real reader for each picker format. Keep OCR offline.
    monkeypatch.setattr(image_ocr, "_recognize", lambda data: "fixture scan")
    data = _file(extension)
    name = "fixture" + extension
    mime = PICKER["mime_by_extension"][extension]
    policy = multimodal_routes.DOCUMENT_UPLOAD_POLICY
    assert policy.max_bytes == PICKER["max_bytes"]

    def send(limit):
        monkeypatch.setattr(
            multimodal_routes,
            "DOCUMENT_UPLOAD_POLICY",
            replace(policy, max_bytes=limit),
        )
        with BytesIO(data) as stream:
            return authenticated_client.post(
                ENDPOINT, data={"file": (stream, name, mime)}
            )

    accepted = send(len(data))
    assert accepted.status_code == 200
    result = accepted.get_json()["result"]
    assert result["filename"] == name and result["mime_type"] == mime
    assert result["size_bytes"] == len(data)
    if extension in {".txt", ".docx"}:
        assert result["text"] == TEXT
    elif extension == ".pdf":
        assert result["metadata"]["pages"] == 2
    else:
        assert result["text"] == "fixture scan"

    parser = Mock(side_effect=AssertionError("over-budget document reached parser"))
    monkeypatch.setattr(processor, "process_file", parser)
    refused = send(len(data) - 1)
    assert refused.status_code == 413
    assert refused.get_json() == {
        "error": "File too large",
        "max_size_bytes": len(data) - 1,
    }
    parser.assert_not_called()


@pytest.mark.parametrize(
    "extension,limit,reason",
    [
        (".pdf", "MAX_PAGES", "page limit"),
        (".docx", "MAX_ENTRIES", "entry limit"),
        (".docx", "MAX_EXPANDED_BYTES", "expansion limit"),
        (".docx", "MAX_TEXT_CHARS", "text limit"),
        (".txt", "MAX_TEXT_CHARS", "text limit"),
    ],
)
def test_real_reader_accepts_exact_budget_and_rejects_one_over(
    monkeypatch, extension, limit, reason
):
    data = _file(extension)
    args = data, "fixture" + extension, PICKER["mime_by_extension"][extension]
    reader = documents.DocumentProcessor()
    budget = _exact_budget(data, limit)
    monkeypatch.setattr(documents, limit, budget)
    result = reader.process_file(*args)
    if extension == ".pdf":
        assert result["metadata"]["pages"] == budget
    else:
        assert result["text"] == TEXT
    monkeypatch.setattr(documents, limit, budget - 1)
    with pytest.raises(documents.DocumentProcessingError, match=reason) as rejected:
        reader.process_file(*args)
    assert TEXT.splitlines()[0] not in str(rejected.value)


def _inert_parser(*args):
    Event().wait(timeout=30)


@pytest.fixture
def parser_processes(monkeypatch):
    from multiprocessing import get_context
    from types import SimpleNamespace

    from backend.ingestion import local_ingestion

    # Retain handles for this test's actual children only.
    processes = []

    def tracked_context(method):
        context = get_context(method)

        def new_process(**kwargs):
            child = context.Process(**kwargs)
            processes.append(child)
            return child

        return SimpleNamespace(Process=new_process, Queue=context.Queue)

    monkeypatch.setattr(
        local_ingestion, "multiprocessing", SimpleNamespace(get_context=tracked_context)
    )
    try:
        yield processes
    finally:
        for process in processes:
            if process.is_alive():
                process.terminate()
                process.join(timeout=5)
            process.close()


@pytest.mark.parametrize(
    "limit,reason",
    [
        ("max_pages", "document_page_limit_exceeded"),
        ("max_archive_entries", "archive_entry_limit_exceeded"),
        ("max_decompressed_bytes", "archive_decompression_limit_exceeded"),
        ("parser_timeout_seconds", "document_parser_timeout"),
    ],
)
def test_ingestion_denial_stops_worker_and_preserves_only_rejection_receipts(
    app, tmp_path, monkeypatch, parser_processes, limit, reason
):
    from backend.ingestion import local_ingestion
    from extensions import db
    from models import (
        CrossStoreMaterializationState,
        CrossStoreOutboxEvent,
        IngestionChunk,
        IngestionFile,
        KnowledgeGraphNode,
    )

    staging = tmp_path / "staging"
    spool = tmp_path / "spool"
    monkeypatch.setenv("DATALOGIC_INGESTION_MANIFEST_DIR", str(tmp_path / "manifests"))
    monkeypatch.setenv("DATALOGIC_INGESTION_ARTIFACT_SPOOL_ROOT", str(spool))
    extension = ".pdf" if limit == "max_pages" else ".docx"
    data = _file(extension)
    source = tmp_path / ("fixture" + extension)
    source.write_bytes(data)
    if limit == "parser_timeout_seconds":
        monkeypatch.setattr(
            local_ingestion, "_bounded_binary_document_worker", _inert_parser
        )
        budget = 1
    elif extension == ".pdf":
        budget = 1
    else:
        entries, expanded = _word_sizes(data)
        budget = (entries if limit == "max_archive_entries" else expanded) - 1
    rag = Mock(spec=["chunk_text", "ingest_knowledge_node"])
    service = local_ingestion.LocalKnowledgeIngestionService(
        rag_service=rag, staging_root=staging, **{limit: budget}
    )
    result = service.ingest_path(source)

    assert len(parser_processes) == 1
    child = parser_processes[0]
    assert child.pid and child.exitcode is not None and not child.is_alive()
    assert result.files_scanned == result.files_rejected == 1
    assert result.rejected_files[0].reason == reason
    assert result.files_ingested == result.chunks_created == result.chunks_indexed == 0
    assert result.materializations_pending == 0
    assert source.read_bytes() == data
    assert not (staging / result.ingestion_id).exists()
    assert not any(path.is_file() for path in spool.rglob("*"))
    assert TEXT.splitlines()[0] not in Path(result.manifest_path).read_text(
        encoding="utf-8"
    )
    rag.chunk_text.assert_not_called()
    rag.ingest_knowledge_node.assert_not_called()
    db.session.remove()
    saved = IngestionFile.query.one()
    assert saved.status == "rejected" and saved.error_code == reason
    assert saved.object_key is None and saved.normalized_object_key is None
    for model in (
        IngestionChunk,
        KnowledgeGraphNode,
        CrossStoreOutboxEvent,
        CrossStoreMaterializationState,
    ):
        assert model.query.count() == 0


@pytest.mark.parametrize(
    "extension,limit,message",
    [
        (".txt", "MAX_TEXT_CHARS", "Reduce the document text and try again."),
        (".docx", "MAX_TEXT_CHARS", "Reduce the document text and try again."),
        (
            ".docx",
            "MAX_ENTRIES",
            "Reduce the number of files in the document and try again.",
        ),
        (
            ".docx",
            "MAX_EXPANDED_BYTES",
            "Reduce the expanded document size and try again.",
        ),
        (".pdf", "MAX_PAGES", "Reduce the number of PDF pages and try again."),
    ],
)
def test_supported_document_over_budget_has_actionable_refusal(
    authenticated_client, monkeypatch, extension, limit, message
):
    data = _file(extension)
    monkeypatch.setattr(documents, limit, _exact_budget(data, limit) - 1)
    mime = PICKER["mime_by_extension"][extension]
    with BytesIO(data) as stream:
        reply = authenticated_client.post(
            ENDPOINT, data={"file": (stream, "fixture" + extension, mime)}
        )
    assert reply.status_code == 422
    assert reply.get_json() == {"error": message, "code": "DOCUMENT_LIMIT_EXCEEDED"}


@pytest.mark.parametrize("failure", ["ocr", "encrypted", "unexpected"])
def test_unrelated_failures_keep_the_existing_safe_error(
    authenticated_client, processor, monkeypatch, failure
):
    from backend.services import image_ocr

    if failure == "ocr":
        extension = ".png"
        operation = Mock(side_effect=image_ocr.OcrUnavailable("fixture"))
        monkeypatch.setattr(image_ocr, "_recognize", operation)
    elif failure == "encrypted":
        extension = ".pdf"
        operation = Mock(return_value=Mock(is_encrypted=True))
        monkeypatch.setattr("pypdf.PdfReader", operation)
    else:
        extension = ".txt"
        operation = Mock(side_effect=RuntimeError("Document text limit exceeded"))
        monkeypatch.setattr(processor, "process_file", operation)
    data = _file(extension)
    mime = PICKER["mime_by_extension"][extension]
    with BytesIO(data) as stream:
        reply = authenticated_client.post(
            ENDPOINT, data={"file": (stream, "fixture" + extension, mime)}
        )
    operation.assert_called_once()
    assert reply.status_code == 500
    assert reply.get_json() == {
        "error": "An internal error occurred. Please try again later."
    }
