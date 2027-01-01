"""
Document Processor - PRODUCTION VERSION
---------------------------------------
Document processing using pypdf, OpenCV, local Tesseract and python-docx.
"""

import logging
import io
from io import BytesIO
from pathlib import PureWindowsPath
import zipfile
from functools import partial
from typing import Dict, Any, cast
from datetime import datetime
from enum import Enum
from flask import current_app, has_app_context
from werkzeug.local import LocalProxy

logger = logging.getLogger(__name__)


MAX_PAGES = 500
MAX_ENTRIES = 10_000
MAX_EXPANDED_BYTES = 100 * 1024 * 1024
MAX_TEXT_CHARS = 4_000_000


class DocumentProcessingError(ValueError):
    """A bounded, content-free failure suitable for the requesting owner."""


class DocumentLimit(Enum):
    ENTRIES = "Document entry limit exceeded"
    EXPANSION = "Document expansion limit exceeded"
    TEXT = "Document text limit exceeded"
    PAGES = "Document is encrypted or exceeds the page limit"


class DocumentLimitExceeded(DocumentProcessingError):
    """Distinguish a known budget refusal from a parser or OCR failure."""

    def __init__(self, limit: DocumentLimit):
        super().__init__(limit.value)
        self.limit = limit


def _validate_word_archive(body: bytes):
    # Non-archives are rejected by the DOCX reader. Preflight actual ZIP
    # containers before it can expand XML, images or embedded objects.
    stream = BytesIO(body)
    if not zipfile.is_zipfile(stream):
        return
    with zipfile.ZipFile(stream) as archive:
        members = archive.infolist()
        if len(members) > MAX_ENTRIES:
            raise DocumentLimitExceeded(DocumentLimit.ENTRIES)
        expanded = 0
        for entry in members:
            path = PureWindowsPath(entry.filename)
            if (
                path.anchor
                or ".." in path.parts
                or entry.flag_bits & 1
                or path.suffix.lower() in {".zip", ".docx", ".xlsx", ".pptx"}
            ):
                raise DocumentProcessingError("Unsupported document member")
            expanded += entry.file_size
            if expanded > MAX_EXPANDED_BYTES:
                raise DocumentLimitExceeded(DocumentLimit.EXPANSION)


def _bounded_text(parts, separator):
    accepted = []
    total = 0
    for part in parts:
        if not part:
            continue
        total += len(part) + (len(separator) if accepted else 0)
        if total > MAX_TEXT_CHARS:
            raise DocumentLimitExceeded(DocumentLimit.TEXT)
        accepted.append(part)
    return separator.join(accepted)


class DocumentProcessor:
    """
    Processes documents using real libraries (not mocks).
    """

    def __init__(self):
        self.supported_types = {
            "application/pdf": self._process_pdf,
            "image/png": partial(self._process_image, expected_format="PNG"),
            "image/jpeg": partial(self._process_image, expected_format="JPEG"),
            "image/jpg": partial(self._process_image, expected_format="JPEG"),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document": self._process_docx,
            "text/plain": self._process_text,
        }
        logger.info("DocumentProcessor initialized (PRODUCTION MODE)")

    def process_file(
        self, file_bytes: bytes, filename: str, mime_type: str
    ) -> Dict[str, Any]:
        """
        Process a document file using real libraries.

        Args:
            file_bytes: File content as bytes
            filename: Original filename
            mime_type: MIME type of the file

        Returns:
            Dictionary with extracted text and metadata

        Raises:
            ValueError: If file type not supported or processing fails
        """
        if not file_bytes:
            raise ValueError("File content cannot be empty")

        if mime_type not in self.supported_types:
            raise ValueError(f"Unsupported file type: {mime_type}")

        try:
            processor = self.supported_types[mime_type]
            result = processor(file_bytes, filename)
            if len(result["text"]) > MAX_TEXT_CHARS:
                raise DocumentLimitExceeded(DocumentLimit.TEXT)
            result["processed_at"] = datetime.now().isoformat()
            result["filename"] = filename
            result["mime_type"] = mime_type
            result["size_bytes"] = len(file_bytes)

            logger.info("Document processed (%d bytes)", len(file_bytes))
            return result
        except DocumentProcessingError:
            raise
        except Exception as exc:
            logger.error("Document processing failed (%s)", type(exc).__name__)
            raise ValueError("Failed to process document") from exc

    def _process_pdf(self, file_bytes: bytes, filename: str) -> Dict[str, Any]:
        """Extract text from PDF using pypdf (or PyPDF2 compatibility fallback)."""
        try:
            # Prefer pypdf (actively maintained), but keep PyPDF2 fallback
            # for compatibility with legacy runtimes.
            pdf_reader_cls: Any
            try:
                from pypdf import PdfReader

                pdf_reader_cls = PdfReader
            except ImportError:
                import PyPDF2

                pdf_reader_cls = PyPDF2.PdfReader

            pdf_file = io.BytesIO(file_bytes)
            pdf_reader = pdf_reader_cls(pdf_file)

            if pdf_reader.is_encrypted:
                raise DocumentProcessingError(
                    "Document is encrypted or exceeds the page limit"
                )
            if len(pdf_reader.pages) > MAX_PAGES:
                raise DocumentLimitExceeded(DocumentLimit.PAGES)
            full_text = _bounded_text(
                (page.extract_text() for page in pdf_reader.pages), "\n\n"
            )

            return {
                "text": full_text,
                "metadata": {
                    "type": "pdf",
                    "pages": len(pdf_reader.pages),
                    "encryption": pdf_reader.is_encrypted,
                    "metadata": pdf_reader.metadata
                    if hasattr(pdf_reader, "metadata")
                    else {},
                },
            }
        except ImportError as exc:
            raise RuntimeError("Document reader is unavailable") from exc

    def _process_image(
        self, file_bytes: bytes, filename: str, *, expected_format: str
    ) -> Dict[str, Any]:
        """Load the native image stack only for image requests."""
        from backend.services.image_ocr import (
            InvalidScan,
            OcrUnavailable,
            extract_image_text,
        )

        try:
            return extract_image_text(file_bytes, expected_format)
        except (InvalidScan, OcrUnavailable) as exc:
            raise DocumentProcessingError(f"Image OCR failed: {exc}") from exc
        except (OSError, RuntimeError, ValueError) as exc:
            raise DocumentProcessingError("Image OCR failed") from exc

    def _process_docx(self, file_bytes: bytes, filename: str) -> Dict[str, Any]:
        """Extract text from DOCX using python-docx."""
        try:
            from docx import Document

            _validate_word_archive(file_bytes)
            doc = Document(io.BytesIO(file_bytes))
            full_text = _bounded_text(
                (paragraph.text for paragraph in doc.paragraphs), "\n"
            )

            return {
                "text": full_text,
                "metadata": {
                    "type": "docx",
                    "paragraphs": len(doc.paragraphs),
                    "sections": len(doc.sections) if hasattr(doc, "sections") else 0,
                },
            }
        except ImportError as exc:
            raise RuntimeError("Document reader is unavailable") from exc

    def _process_text(self, file_bytes: bytes, filename: str) -> Dict[str, Any]:
        """Process plain text file."""
        try:
            text = file_bytes.decode("utf-8")
            return {
                "text": text,
                "metadata": {
                    "type": "text",
                    "encoding": "utf-8",
                    "lines": len(text.split("\n")),
                },
            }
        except UnicodeDecodeError as exc:
            # Try other encodings
            for encoding in ["latin-1", "cp1252", "iso-8859-1"]:
                try:
                    text = file_bytes.decode(encoding)
                    return {
                        "text": text,
                        "metadata": {
                            "type": "text",
                            "encoding": encoding,
                            "lines": len(text.split("\n")),
                        },
                    }
                except UnicodeDecodeError:
                    continue
            raise ValueError(
                "Unable to decode text file with any common encoding"
            ) from exc


_fallback_document_processor: DocumentProcessor | None = None


def get_document_processor() -> DocumentProcessor:
    """Return a document processor owned by the active application."""
    if has_app_context():
        processor = current_app.extensions.get("dle_document_processor")
        if processor is None:
            processor = DocumentProcessor()
            current_app.extensions["dle_document_processor"] = processor
        return processor
    global _fallback_document_processor
    if _fallback_document_processor is None:
        _fallback_document_processor = DocumentProcessor()
    return _fallback_document_processor


# The cast only tells mypy which object the proxy forwards to.
document_processor = cast("DocumentProcessor", LocalProxy(get_document_processor))
