"""Exercise the installed document stack without starting the application or services."""

from datetime import UTC, datetime
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory


def verify_documents() -> None:
    for module in ("PIL", "pytesseract", "reportlab"):
        if find_spec(module) is not None:
            raise RuntimeError(f"Unexpected document dependency: {module}")

    import cv2
    import numpy as np
    from pypdf import PdfReader

    from backend.reports.compliance import (
        ComplianceFramework,
        ComplianceReportGenerator,
    )
    from backend.services.document_processor import DocumentProcessor

    processor = DocumentProcessor()
    image = np.full((180, 960, 3), 255, dtype=np.uint8)
    phrase = "SAMPLE DOCUMENT 2026"
    cv2.putText(image, phrase, (30, 110), cv2.FONT_HERSHEY_SIMPLEX, 2, (0, 0, 0), 4)
    for ext, mime in ((".png", "image/png"), (".jpg", "image/jpeg")):
        ok, encoded = cv2.imencode(ext, image)
        if not ok:
            raise RuntimeError(f"Cannot encode {mime} fixture")
        result = processor.process_file(encoded.tobytes(), "sample" + ext, mime)
        if result["text"].strip() != phrase or result["metadata"]["size"] != (960, 180):
            raise RuntimeError(f"Local OCR failed for {mime}")

    with TemporaryDirectory() as directory:
        now = datetime.now(UTC)
        report = ComplianceReportGenerator(directory).generate_report(
            ComplianceFramework.SOC2, now, now, []
        )
        pdf_path = Path(report["pdf_export_path"])
        with pdf_path.open("rb") as stream:
            pages = PdfReader(stream, strict=True).pages
            text = " ".join(page.extract_text() for page in pages)
        if report["report_id"] not in text or "No evidence supplied" not in text:
            raise RuntimeError(
                "Compliance PDF did not preserve report identity and empty state"
            )
    print("Document verification passed: PNG, JPEG, English OCR and PDF export.")
