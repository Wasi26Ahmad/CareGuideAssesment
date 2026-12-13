from datetime import date, datetime, timezone
from decimal import Decimal
import json
import logging
from pathlib import Path
import time
from typing import Any, Callable
import uuid

from sqlalchemy import delete, func, select, text as sql_text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import (
    Chunk,
    Document,
    DocumentPage,
    Invoice,
    LineItem,
    ProcessingEvent,
    ValidationError,
)
from app.pipeline.embedder import chunk_text, embed_text
from app.pipeline.extractor import extract_invoice_fields
from app.pipeline.image_ocr import OCRProcessingError, extract_image_pages
from app.pipeline.pdf import ExtractedPage, PDFProcessingError, extract_pdf_pages
from app.pipeline.splitter import split_pages_into_invoices
from app.pipeline.spreadsheet import SpreadsheetError, parse_spreadsheet, rows_to_invoice_dicts
from app.pipeline.validator import to_decimal, validate_invoice

logger = logging.getLogger(__name__)


def _update_redis_progress(
    redis_url: str,
    document_id: uuid.UUID,
    step: str,
    percent: int,
    pages_done: int,
    page_count: int | None,
) -> None:
    try:
        import redis

        r = redis.from_url(redis_url, socket_connect_timeout=1, socket_timeout=1)
        payload = json.dumps(
            {
                "step": step,
                "percent": percent,
                "pages_done": pages_done,
                "page_count": page_count,
            }
        )
        r.setex(f"doc:progress:{document_id}", 3600, payload)
    except Exception:
        pass


def get_redis_progress(redis_url: str, document_id: uuid.UUID) -> dict[str, Any] | None:
    try:
        import redis

        r = redis.from_url(redis_url, socket_connect_timeout=1, socket_timeout=1)
        raw = r.get(f"doc:progress:{document_id}")
        if raw:
            return json.loads(raw)
    except Exception:
        pass
    return None


def _log_event(
    db: Session,
    document_id: uuid.UUID,
    step: str,
    status: str,
    detail: dict[str, Any] | None = None,
    duration_ms: int | None = None,
) -> None:
    db.add(
        ProcessingEvent(
            document_id=document_id,
            step=step,
            status=status,
            detail=detail,
            duration_ms=duration_ms,
        )
    )
    db.flush()


def process_document_sync(
    db: Session,
    document_id: uuid.UUID,
    llm_callable: Callable[[str], str] | None = None,
) -> Document:
    """
    Full idempotent document processing pipeline.
    Used by Celery workers and directly in integration tests.
    """
    settings = get_settings()
    doc = db.get(Document, document_id)
    if doc is None:
        raise ValueError(f"Document {document_id} not found")

    t0 = time.monotonic()
    doc.status = "processing"
    doc.error_message = None
    db.commit()

    # Clear old derived rows for idempotent reprocessing
    db.execute(delete(DocumentPage).where(DocumentPage.document_id == document_id))
    db.execute(delete(Invoice).where(Invoice.document_id == document_id))
    db.execute(delete(Chunk).where(Chunk.document_id == document_id))
    db.commit()

    _update_redis_progress(settings.redis_url, document_id, "extract_text", 10, 0, doc.page_count)
    _log_event(db, document_id, "extract_text", "started")
    db.commit()

    try:
        file_bytes = Path(doc.storage_path).read_bytes()
    except Exception as exc:
        doc.status = "failed"
        doc.error_message = f"Could not read stored file: {exc}"
        _log_event(db, document_id, "extract_text", "failed", {"error": doc.error_message})
        db.commit()
        return doc

    extracted_pages: list[ExtractedPage] = []
    parsed_sheets = []

    try:
        step_t0 = time.monotonic()
        if doc.file_type == "pdf":
            extracted_pages = extract_pdf_pages(
                file_bytes,
                max_pages=settings.max_pdf_pages,
                ocr_timeout_seconds=settings.ocr_timeout_seconds,
            )
            doc.page_count = len(extracted_pages)
            for p in extracted_pages:
                db.add(
                    DocumentPage(
                        document_id=document_id,
                        page_number=p.page_number,
                        method=p.method,
                        text=p.text,
                        ocr_confidence=p.ocr_confidence,
                    )
                )
        elif doc.file_type == "image":
            img_pages = extract_image_pages(
                file_bytes, timeout_seconds=settings.ocr_timeout_seconds
            )
            doc.page_count = len(img_pages)
            for p in img_pages:
                extracted_pages.append(
                    ExtractedPage(
                        page_number=p.page_number,
                        method="ocr",
                        text=p.text,
                        ocr_confidence=p.confidence,
                    )
                )
                db.add(
                    DocumentPage(
                        document_id=document_id,
                        page_number=p.page_number,
                        method="ocr",
                        text=p.text,
                        ocr_confidence=p.confidence,
                    )
                )
        elif doc.file_type in ("xlsx", "xls", "csv"):
            parsed_sheets = parse_spreadsheet(file_bytes, doc.file_type)
            doc.page_count = len(parsed_sheets)
            for idx, sheet in enumerate(parsed_sheets, start=1):
                db.add(
                    DocumentPage(
                        document_id=document_id,
                        page_number=idx,
                        sheet_name=sheet.sheet_name,
                        method="table",
                        text=sheet.text_representation,
                        ocr_confidence=None,
                    )
                )
        else:
            raise ValueError(f"Unsupported file_type: {doc.file_type}")

        db.flush()
        # Update PostgreSQL tsvector if running on PostgreSQL
        if db.bind and db.bind.dialect.name == "postgresql":
            db.execute(
                sql_text(
                    "UPDATE document_pages SET tsv = to_tsvector('english', coalesce(text, '')) "
                    "WHERE document_id = :doc_id"
                ),
                {"doc_id": str(document_id)},
            )

        _log_event(
            db,
            document_id,
            "extract_text",
            "ok",
            {"pages": doc.page_count},
            duration_ms=int((time.monotonic() - step_t0) * 1000),
        )
        db.commit()
    except (PDFProcessingError, OCRProcessingError, SpreadsheetError, ValueError) as exc:
        doc.status = "failed"
        doc.error_message = str(exc)
        _log_event(db, document_id, "extract_text", "failed", {"error": str(exc)})
        db.commit()
        return doc

    # Check exact file hash duplicate against other documents
    dup_hash_count = db.scalar(
        select(func.count())
        .select_from(Document)
        .where(Document.file_hash == doc.file_hash, Document.id != doc.id)
    )
    existing_exact_hash = bool(dup_hash_count and dup_hash_count > 0)

    # Fetch existing invoices for duplicate detection
    other_invoices = db.execute(
        select(Invoice.invoice_number, Invoice.supplier_name).where(Invoice.document_id != doc.id)
    ).all()
    existing_inv_dicts = [
        {"invoice_number": row.invoice_number, "supplier_name": row.supplier_name}
        for row in other_invoices
    ]

    _update_redis_progress(settings.redis_url, document_id, "extract_fields", 50, doc.page_count or 0, doc.page_count)
    _log_event(db, document_id, "extract", "started")
    db.commit()

    any_needs_review = False
    extract_t0 = time.monotonic()

    if doc.file_type in ("pdf", "image"):
        groups = split_pages_into_invoices(extracted_pages)
        for idx, grp in enumerate(groups, start=1):
            _update_redis_progress(
                settings.redis_url,
                document_id,
                "extract_fields",
                50 + int(25 * idx / max(len(groups), 1)),
                grp.page_end,
                doc.page_count,
            )
            extracted = extract_invoice_fields(
                grp.text,
                api_key=settings.gemini_api_key,
                model=settings.gemini_model,
                llm_enabled=settings.llm_enabled,
                max_retries=settings.llm_max_retries,
                llm_callable=llm_callable,
            )
            needs_review = _persist_invoice_and_validate(
                db=db,
                document_id=document_id,
                page_start=grp.page_start,
                page_end=grp.page_end,
                extracted=extracted,
                ocr_confidence=grp.avg_ocr_confidence,
                existing_exact_hash=existing_exact_hash,
                existing_inv_dicts=existing_inv_dicts,
            )
            any_needs_review = any_needs_review or needs_review
    else:
        for sheet_idx, sheet in enumerate(parsed_sheets, start=1):
            inv_dicts = rows_to_invoice_dicts(sheet.rows)
            for inv_data in inv_dicts:
                inv_data["field_confidence"] = {
                    k: 0.95 for k in ("invoice_number", "invoice_date", "supplier_name", "total") if inv_data.get(k) is not None
                }
                needs_review = _persist_invoice_and_validate(
                    db=db,
                    document_id=document_id,
                    page_start=sheet_idx,
                    page_end=sheet_idx,
                    extracted=inv_data,
                    ocr_confidence=None,
                    existing_exact_hash=existing_exact_hash,
                    existing_inv_dicts=existing_inv_dicts,
                )
                any_needs_review = any_needs_review or needs_review

    _log_event(
        db,
        document_id,
        "extract",
        "ok",
        duration_ms=int((time.monotonic() - extract_t0) * 1000),
    )

    # Chunk & embed for semantic/hybrid search
    _update_redis_progress(settings.redis_url, document_id, "embed", 85, doc.page_count or 0, doc.page_count)
    embed_t0 = time.monotonic()
    _log_event(db, document_id, "embed", "started")
    pages_rows = db.scalars(select(DocumentPage).where(DocumentPage.document_id == document_id)).all()
    for p in pages_rows:
        if not p.text:
            continue
        for c in chunk_text(p.text):
            vec = embed_text(
                c,
                api_key=settings.gemini_api_key,
                model=settings.gemini_embedding_model,
                llm_enabled=settings.llm_enabled,
            )
            db.add(
                Chunk(
                    document_id=document_id,
                    page_number=p.page_number,
                    content=c,
                    embedding=vec,
                )
            )
    _log_event(
        db,
        document_id,
        "embed",
        "ok",
        duration_ms=int((time.monotonic() - embed_t0) * 1000),
    )

    doc.status = "needs_review" if any_needs_review else "completed"
    doc.completed_at = datetime.now(timezone.utc)
    doc.processing_ms = int((time.monotonic() - t0) * 1000)
    _update_redis_progress(settings.redis_url, document_id, "done", 100, doc.page_count or 0, doc.page_count)
    db.commit()
    return doc


def _persist_invoice_and_validate(
    db: Session,
    document_id: uuid.UUID,
    page_start: int,
    page_end: int,
    extracted: dict[str, Any],
    ocr_confidence: float | None,
    existing_exact_hash: bool,
    existing_inv_dicts: list[dict[str, Any]],
) -> bool:
    parsed_date: date | None = None
    raw_date = extracted.get("invoice_date")
    if raw_date:
        try:
            parsed_date = date.fromisoformat(str(raw_date).strip()[:10])
        except ValueError:
            parsed_date = None

    inv = Invoice(
        document_id=document_id,
        page_start=page_start,
        page_end=page_end,
        invoice_number=extracted.get("invoice_number"),
        invoice_date=parsed_date,
        supplier_name=extracted.get("supplier_name"),
        customer_name=extracted.get("customer_name"),
        subtotal=to_decimal(extracted.get("subtotal")),
        tax=to_decimal(extracted.get("tax")),
        total=to_decimal(extracted.get("total")),
        currency=extracted.get("currency"),
        field_confidence=extracted.get("field_confidence"),
        raw_llm_output=extracted,
        review_status="auto",
    )
    db.add(inv)
    db.flush()

    line_items_in = extracted.get("line_items") or []
    for idx, item in enumerate(line_items_in, start=1):
        db.add(
            LineItem(
                invoice_id=inv.id,
                line_no=idx,
                description=item.get("description"),
                quantity=to_decimal(item.get("quantity")),
                unit_price=to_decimal(item.get("unit_price")),
                line_total=to_decimal(item.get("line_total")),
            )
        )

    issues, needs_review = validate_invoice(
        invoice_data=extracted,
        line_items=line_items_in,
        ocr_confidence=ocr_confidence,
        existing_exact_hash_match=existing_exact_hash,
        existing_invoices=existing_inv_dicts,
    )
    inv.review_status = "needs_review" if needs_review else "auto"
    for issue in issues:
        db.add(
            ValidationError(
                invoice_id=inv.id,
                rule_code=issue.rule_code,
                severity=issue.severity,
                field=issue.field,
                message=issue.message,
                resolved=False,
            )
        )
    db.flush()
    return needs_review
