# ruff: noqa: E402

import pytest
from unittest.mock import MagicMock, patch
from base64 import b64decode
import sys
import logging

from backend.services.analytics_service import AnalyticsService
from backend.services.document_processor import DocumentProcessor
from backend.services.rag_service import RAGService, RetrievalError
from backend.services.video_service import VideoService

# --- Analytics Service Tests ---


@patch("backend.services.analytics_service.db")
@patch("backend.services.analytics_service.TraceRun")
@patch("backend.services.analytics_service.Node")
@patch("backend.services.analytics_service.Edge")
def test_analytics_service_dashboard(mock_edge, mock_node, mock_trace, mock_db, caplog):
    # Setup mocks
    # Handle SQLAlchemy operator overloading for mocks
    mock_trace.created_at.__ge__.return_value = MagicMock()

    # Configure query chain to support multiple .filter() calls
    mock_query = mock_db.session.query.return_value
    mock_query.filter.return_value = mock_query

    # Set return values for sequential .count() calls:
    # 1. request_count (50)
    # 2. node_count (100)
    # 3. edge_count (200)
    mock_query.count.side_effect = [50, 100, 200]

    with patch("backend.storage.get_uskd_memory_graph") as get_memory_graph:
        get_memory_graph.return_value.stats.return_value = MagicMock(
            node_count=0, edge_count=0
        )
        with caplog.at_level(logging.ERROR):
            summary = AnalyticsService.get_dashboard_overview(tenant_id="tenant1")

    if summary is None:
        print(f"Analytics Error Logs: {caplog.text}")

    assert summary is not None
    assert summary["api_requests_24h"] == 50
    assert summary["kg_nodes"] == 100
    assert summary["kg_edges"] == 200


# --- Document Processor Tests ---


def test_document_processor_process_text():
    dp = DocumentProcessor()
    content = b"Hello World"
    result = dp.process_file(content, "test.txt", "text/plain")
    assert result["text"] == "Hello World"
    assert result["metadata"]["type"] == "text"


def test_document_processor_unsupported():
    dp = DocumentProcessor()
    with pytest.raises(ValueError, match="Unsupported file type"):
        dp.process_file(b"data", "test.exe", "application/octet-stream")


def test_document_processor_empty():
    dp = DocumentProcessor()
    with pytest.raises(ValueError, match="empty"):
        dp.process_file(b"", "test.txt", "text/plain")


def test_document_processor_pdf_mock():
    mock_pdf = MagicMock()
    mock_page = MagicMock()
    mock_page.extract_text.return_value = "PDF Content"
    mock_pdf.PdfReader.return_value.pages = [mock_page]
    mock_pdf.PdfReader.return_value.is_encrypted = False
    mock_pdf.PdfReader.return_value.metadata = {}

    with patch.dict(sys.modules, {"pypdf": mock_pdf}):
        dp = DocumentProcessor()
        result = dp.process_file(b"fake_pdf", "test.pdf", "application/pdf")
        assert result["text"] == "PDF Content"


@patch("backend.services.image_ocr._recognize", return_value="OCR Text")
def test_document_processor_image_mock(mock_ocr):
    image = b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAgAAAAGCAYAAAD+Bd/7AAAAI0lEQVQIHX3BMQEAAACCML3o"
        "31gSuBXlKMpRlKMoR1GOohwDTaMAr+SZMigAAAAASUVORK5CYII="
    )
    result = DocumentProcessor().process_file(image, "test.png", "image/png")
    mock_ocr.assert_called_once()
    assert result["text"] == "OCR Text"
    assert result["metadata"] == {
        "type": "image",
        "format": "PNG",
        "mode": "RGBA",
        "size": (8, 6),
    }


@patch("backend.services.document_processor.io.BytesIO")
def test_document_processor_docx_mock(mock_bytes_io):
    mock_docx = MagicMock()
    mock_doc = MagicMock()
    mock_para = MagicMock()
    mock_para.text = "Docx Para"
    mock_doc.paragraphs = [mock_para]
    mock_docx.Document.return_value = mock_doc

    with patch.dict(sys.modules, {"docx": mock_docx}):
        dp = DocumentProcessor()
        result = dp.process_file(
            b"fake_docx",
            "test.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        assert result["text"] == "Docx Para"


# --- RAG Service Tests ---


def test_rag_service_flow():
    mock_store = MagicMock()
    mock_store.search.return_value = []
    mock_embed = MagicMock(return_value=[0.1, 0.2, 0.3])

    service = RAGService(vector_store=mock_store, embedding_provider=mock_embed)

    results = service.search_documents("query")
    assert results == []
    mock_store.search.assert_called()


def test_rag_basic_chunking():
    service = RAGService()
    text = "Hello. " * 100  # Long text
    chunks = service._basic_chunk_text(text, chunk_size=50, overlap=10)
    assert len(chunks) > 1
    assert "Hello" in chunks[0]


def test_rag_chunk_text_uses_local_sentence_boundaries():
    service = RAGService()
    assert service.chunk_text(
        "First sentence. Second sentence.", chunk_size=4, overlap=0
    ) == ["First sentence.", "Second sentence."]


def test_rag_default_embedding_is_deterministic_and_has_no_hidden_clients():
    service = RAGService()

    # Mock imports failure for OpenAI and Google, but success for sentence_transformers
    mock_st_module = MagicMock()
    mock_model = MagicMock()
    mock_model.encode.return_value.tolist.return_value = [0.1, 0.2]
    mock_st_module.SentenceTransformer.return_value = mock_model

    with patch.dict(
        sys.modules,
        {
            "openai": None,
            "google": None,
            "google.genai": None,
            "sentence_transformers": mock_st_module,
        },
    ):
        first = service._default_embedding("test")
        second = service._default_embedding("test")
        assert first == second
        assert len(first) == 384
        mock_st_module.SentenceTransformer.assert_not_called()


def test_rag_embedding_total_failover():
    # Test Layer 4 (Mock fallback). The service fails closed in production and
    # only falls back to a mock embedding when explicitly permitted
    # (ALLOW_MOCK_EMBEDDINGS=true or a development/testing FLASK_ENV), so enable
    # that flag here to exercise the development/testing fallback path.
    service = RAGService()
    with (
        patch.dict(
            sys.modules, {"openai": None, "google": None, "sentence_transformers": None}
        ),
        patch.dict("os.environ", {"ALLOW_MOCK_EMBEDDINGS": "true"}),
    ):
        emb = service._default_embedding("test")
        assert len(emb) == 384  # Mock embedding size


def test_rag_ingest_document():
    mock_store = MagicMock()
    mock_store.add_embeddings.side_effect = lambda **kwargs: kwargs["ids"]
    service = RAGService(vector_store=mock_store)

    # Use mock embedding to avoid overhead
    service.set_embedding_provider(lambda x: [0.1] * 10)

    count = service.ingest_document("doc1", "content " * 50, {}, chunk_size=20)
    assert count > 0
    mock_store.add_embeddings.assert_called()


@pytest.mark.parametrize("acknowledgment", [[], ["doc1_chunk_0"]])
def test_rag_ingest_document_rejects_incomplete_write_acknowledgment(acknowledgment):
    mock_store = MagicMock()
    mock_store.add_embeddings.return_value = acknowledgment
    service = RAGService(vector_store=mock_store)
    service.set_embedding_provider(lambda text: [0.1] * 10)

    with pytest.raises(RetrievalError, match="document_index_write_incomplete"):
        service.ingest_document("doc1", "content " * 50, {}, chunk_size=20)


def test_rag_ingest_document_reports_store_error_without_leaking_details(caplog):
    mock_store = MagicMock()
    mock_store.add_embeddings.side_effect = RuntimeError(
        "synthetic-sensitive-write-error"
    )
    service = RAGService(vector_store=mock_store)
    service.set_embedding_provider(lambda text: [0.1] * 10)

    with pytest.raises(RetrievalError, match="document_index_unavailable"):
        service.ingest_document("doc1", "content " * 50, {}, chunk_size=20)
    assert "synthetic-sensitive-write-error" not in caplog.text


def test_chat_index_failure_logs_do_not_expose_exception(caplog):
    mock_store = MagicMock()
    mock_store.add_embeddings.side_effect = RuntimeError("synthetic-secret-index-error")
    service = RAGService(vector_store=mock_store)
    service.set_embedding_provider(lambda text: [0.1] * 10)

    assert service.store_chat_message("session", "message", "user", "text") is False
    assert "synthetic-secret-index-error" not in caplog.text


def test_get_context_for_query():
    mock_store = MagicMock()
    # Mock search results
    mock_result = MagicMock()
    mock_result.text = "Relevant info"
    mock_result.score = 0.9
    # Mimic dict-like interface if that's what context builder expects,
    # but the code says: text = r.get("text", "") -> implying results are Dicts
    # Wait, search_documents returns List[Dict]. The code snippet above mocks search returning objects.
    # Let me double check search_documents implementation.
    # It returns [{"id":..., "text":...}]

    mock_store.search.return_value = [
        MagicMock(text="Relevant info", score=0.9, metadata={})
    ]
    # Oh wait, search_documents wrapper converts it to Dict.
    # So if I mock store.search, I should assume store.search returns objects, and service.search_documents converts them.
    # The current test_rag_service_flow mocks it returning [] so no conversion logic runs.

    # Let's verify the code:
    # results = store.search(...)
    # return [{ "id": r.id ... } for r in results]

    # So the mock return value MUST act like an object with attributes .id, .text etc.
    mock_obj = MagicMock()
    mock_obj.id = "1"
    mock_obj.text = "Relevant info"
    mock_obj.score = 0.9
    mock_obj.metadata = {}
    mock_store.search.return_value = [mock_obj]

    service = RAGService(vector_store=mock_store)
    service.set_embedding_provider(lambda x: [0.1])

    context = service.get_context_for_query("Ask", k=1)
    assert "Relevant info" in context


def test_rag_chat_history():
    mock_store = MagicMock()
    mock_store.add_embeddings.side_effect = lambda **kwargs: kwargs["ids"]
    service = RAGService(vector_store=mock_store)
    service.set_embedding_provider(lambda x: [0.1])

    success = service.store_chat_message("sess1", "msg1", "user", "Hello")
    assert success is True
    mock_store.add_embeddings.assert_called_with(
        collection=service.COLLECTION_CHAT_HISTORY,
        ids=["msg1"],
        texts=["Hello"],
        embeddings=[[0.1]],
        metadata=[{"session_id": "sess1", "role": "user", "user_id": ""}],
    )

    # Test Search
    mock_store.search.return_value = []
    service.search_chat_history("sess1", "query")
    mock_store.search.assert_called()


def test_rag_chat_history_requires_the_written_id_acknowledgment():
    store = MagicMock()
    store.add_embeddings.return_value = []
    service = RAGService(vector_store=store, embedding_provider=lambda _text: [0.1])
    assert service.store_chat_message("session", "message", "user", "content") is False
    store.add_embeddings.return_value = ["different-message"]
    assert service.store_chat_message("session", "message", "user", "content") is False
    store.add_embeddings.return_value = ["message"]
    assert service.store_chat_message("session", "message", "user", "content") is True


def test_rag_knowledge_node():
    mock_store = MagicMock()
    mock_store.add_embeddings.side_effect = lambda **kwargs: kwargs["ids"]
    service = RAGService(vector_store=mock_store)
    service.set_embedding_provider(lambda x: [0.1])

    success = service.ingest_knowledge_node("node1", "content", "concept")
    assert success is True
    mock_store.add_embeddings.assert_called()

    # Test Search
    mock_store.search.return_value = []
    service.search_knowledge("query", node_type="concept")
    mock_store.search.assert_called()


@pytest.mark.parametrize(
    "acknowledgment", [[], ["other-node"], ["node1", "other-node"]]
)
def test_rag_knowledge_node_rejects_incorrect_acknowledgment(acknowledgment):
    store = MagicMock()
    store.add_embeddings.return_value = acknowledgment
    service = RAGService(vector_store=store, embedding_provider=lambda _text: [0.1])
    assert service.ingest_knowledge_node("node1", "content", "concept") is False


# --- Video Service Tests ---


@pytest.mark.asyncio
async def test_video_service_analyze():
    mock_cv2 = MagicMock()
    mock_cap = MagicMock()
    mock_cv2.VideoCapture.return_value = mock_cap
    mock_cap.read.side_effect = [(True, "frame1"), (True, "frame2"), (False, None)]
    mock_cap.get.return_value = 30
    mock_cv2.imencode.return_value = (True, MagicMock(tobytes=lambda: b"encoded_frame"))

    mock_gateway = MagicMock()

    async def async_process(*args, **kwargs):
        return MagicMock(ok=True, content="Video Summary")

    mock_gateway.process.side_effect = async_process

    with patch("backend.services.video_service.CV2", mock_cv2):
        with patch("tempfile.NamedTemporaryFile") as mock_temp:
            mock_temp.return_value.__enter__.return_value.name = "temp.mp4"
            vs = VideoService(llm_gateway=mock_gateway)
            result = await vs.analyze_video(b"video_bytes")

            # Debug outcome
            if "error" in result:
                print(f"Video Error: {result['error']}")

            assert result["status"] == "completed"
            assert result["summary"] == "Video Summary"


# --- Audio Service Tests ---
from backend.services.audio_service import AudioCapabilityUnavailable, AudioService


@pytest.mark.asyncio
async def test_audio_service_requires_governed_transcription_adapter():
    service = AudioService(api_key="ignored")
    with pytest.raises(AudioCapabilityUnavailable):
        await service.transcribe(b"audio", "test.wav")


@pytest.mark.asyncio
async def test_audio_service_uses_only_injected_governed_transcription_adapter():
    calls = []

    async def transcriber(audio: bytes, filename: str) -> str:
        calls.append((audio, filename))
        return "Governed transcript"

    service = AudioService(transcriber=transcriber)
    transcript = await service.transcribe(b"audio", "test.wav")

    assert transcript == "Governed transcript"
    assert calls == [(b"audio", "test.wav")]


@pytest.mark.asyncio
async def test_audio_service_synthesize():
    service = AudioService(synthesizer=lambda text, voice: b"audio_content")
    audio = await service.synthesize("Hello")
    assert audio == b"audio_content"
