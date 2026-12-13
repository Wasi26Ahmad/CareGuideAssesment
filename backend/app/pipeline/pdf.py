from dataclasses import dataclass
from io import BytesIO
import fitz  # PyMuPDF
import pikepdf

from app.pipeline.image_ocr import ocr_image_bytes

MIN_DIGITAL_TEXT_CHARS = 30


class PDFProcessingError(Exception):
    """Raised when a PDF cannot be opened or is encrypted."""


@dataclass
class ExtractedPage:
    page_number: int
    method: str  # digital | ocr
    text: str
    ocr_confidence: float | None = None


def _open_pdf_with_repair(file_bytes: bytes) -> fitz.Document:
    """Open a PDF with PyMuPDF, falling back to pikepdf repair if needed."""
    try:
        doc = fitz.open(stream=file_bytes, filetype="pdf")
        if doc.is_encrypted:
            doc.close()
            raise PDFProcessingError("encrypted")
        return doc
    except PDFProcessingError:
        raise
    except Exception:
        # Attempt repair via pikepdf
        try:
            repaired = BytesIO()
            with pikepdf.open(BytesIO(file_bytes)) as pdf:
                if pdf.is_encrypted:
                    raise PDFProcessingError("encrypted")
                pdf.save(repaired)
            repaired.seek(0)
            doc = fitz.open(stream=repaired.read(), filetype="pdf")
            if doc.is_encrypted:
                doc.close()
                raise PDFProcessingError("encrypted")
            return doc
        except PDFProcessingError:
            raise
        except Exception as exc:
            raise PDFProcessingError(f"Corrupt or unreadable PDF: {exc}") from exc


def extract_pdf_pages(
    file_bytes: bytes,
    max_pages: int = 1200,
    dpi: int = 220,
    ocr_timeout_seconds: int = 30,
) -> list[ExtractedPage]:
    """Extract text per page; OCR only pages that lack sufficient digital text."""
    doc = _open_pdf_with_repair(file_bytes)
    try:
        if doc.page_count > max_pages:
            raise PDFProcessingError(f"PDF exceeds page limit ({doc.page_count} > {max_pages})")
        if doc.page_count == 0:
            raise PDFProcessingError("PDF has 0 pages")

        pages: list[ExtractedPage] = []
        for idx in range(doc.page_count):
            page = doc.load_page(idx)
            raw_text = (page.get_text("text") or "").strip()
            if len(raw_text) >= MIN_DIGITAL_TEXT_CHARS:
                pages.append(
                    ExtractedPage(
                        page_number=idx + 1,
                        method="digital",
                        text=raw_text,
                        ocr_confidence=None,
                    )
                )
            else:
                # Render page to PNG and OCR it; free pixmap immediately
                pix = page.get_pixmap(dpi=dpi, alpha=False)
                png_bytes = pix.tobytes("png")
                del pix
                ocr_text, confidence = ocr_image_bytes(
                    png_bytes, timeout_seconds=ocr_timeout_seconds
                )
                merged_text = ocr_text if len(ocr_text) >= len(raw_text) else raw_text
                pages.append(
                    ExtractedPage(
                        page_number=idx + 1,
                        method="ocr",
                        text=merged_text,
                        ocr_confidence=confidence,
                    )
                )
        return pages
    finally:
        doc.close()
