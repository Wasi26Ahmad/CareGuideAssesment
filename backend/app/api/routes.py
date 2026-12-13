from datetime import date
from decimal import Decimal
import logging
from pathlib import Path
from typing import Any
import uuid

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse
from sqlalchemy import asc, desc, func, or_, select, text as sql_text
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings, get_settings
from app.core.security import check_rate_limit, require_auth, sha256_bytes
from app.db.models import (
    Chunk,
    Correction,
    CrossCheck,
    Document,
    DocumentPage,
    Invoice,
    LineItem,
    ValidationError,
)
from app.db.session import get_db
from app.pipeline.crosscheck import run_cross_checks
from app.pipeline.detect import UnsupportedFileError, detect_file_type
from app.pipeline.embedder import cosine_similarity, embed_text
from app.pipeline.processor import get_redis_progress
from app.pipeline.spreadsheet import parse_spreadsheet, rows_to_invoice_dicts
from app.pipeline.validator import validate_invoice
from app.schemas.api import (
    CrossCheckOut,
    CrossCheckRunIn,
    DocumentListResponse,
    DocumentPageTextOut,
    DocumentResultResponse,
    DocumentStatusResponse,
    DocumentSummary,
    DocumentTextResponse,
    InvoiceOut,
    InvoicePatchIn,
    MetricsResponse,
    SearchHit,
    SearchResponse,
    UploadFileResult,
    UploadResponse,
)
from app.workers.tasks import process_document_task

logger = logging.getLogger(__name__)
router = APIRouter()


def _enqueue_document(document_id: uuid.UUID) -> str | None:
    try:
        async_res = process_document_task.delay(str(document_id))
        return str(async_res.id)
    except Exception as exc:
        logger.warning("Celery enqueue failed (broker offline?): %s", exc)
        return None


def _doc_to_summary(doc: Document, invoices: list[Invoice]) -> DocumentSummary:
    first_inv = invoices[0] if invoices else None
    needs_review = doc.status == "needs_review" or any(
        inv.review_status == "needs_review" for inv in invoices
    )
    return DocumentSummary(
        id=doc.id,
        batch_id=doc.batch_id,
        original_filename=doc.original_filename,
        file_type=doc.file_type,
        file_hash=doc.file_hash,
        size_bytes=doc.size_bytes,
        page_count=doc.page_count,
        status=doc.status,
        error_message=doc.error_message,
        uploaded_at=doc.uploaded_at,
        completed_at=doc.completed_at,
        processing_ms=doc.processing_ms,
        needs_review=needs_review,
        supplier_name=first_inv.supplier_name if first_inv else None,
        invoice_number=first_inv.invoice_number if first_inv else None,
        total=first_inv.total if first_inv else None,
        currency=first_inv.currency if first_inv else None,
    )


@router.get("/health", tags=["system"])
def health_check(db: Session = Depends(get_db)) -> dict[str, str]:
    db.execute(select(1))
    return {"status": "ok"}


@router.post(
    "/documents/upload",
    response_model=UploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["documents"],
)
async def upload_documents(
    files: list[UploadFile] = File(...),
    _user: str = Depends(require_auth),
    _rl: None = Depends(check_rate_limit("upload", 60)),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> UploadResponse:
    if not files:
        raise HTTPException(status_code=400, detail="No files provided")

    storage_root = Path(settings.storage_dir)
    storage_root.mkdir(parents=True, exist_ok=True)
    batch_id = uuid.uuid4()
    results: list[UploadFileResult] = []

    for f in files:
        raw_bytes = await f.read()
        safe_name = Path(f.filename or "upload.bin").name
        try:
            file_type = detect_file_type(
                raw_bytes, filename=safe_name, max_size_mb=settings.max_upload_size_mb
            )
        except UnsupportedFileError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"{safe_name}: {exc}",
            ) from exc

        doc_id = uuid.uuid4()
        dest_path = storage_root / f"{doc_id}.{file_type}"
        dest_path.write_bytes(raw_bytes)

        doc = Document(
            id=doc_id,
            batch_id=batch_id,
            original_filename=safe_name,
            file_type=file_type,
            file_hash=sha256_bytes(raw_bytes),
            storage_path=str(dest_path),
            size_bytes=len(raw_bytes),
            status="queued",
        )
        db.add(doc)
        db.commit()

        job_id = _enqueue_document(doc_id)
        results.append(
            UploadFileResult(
                document_id=doc_id,
                filename=safe_name,
                file_type=file_type,
                status=doc.status,
                job_id=job_id,
            )
        )

    return UploadResponse(batch_id=batch_id, documents=results)


@router.get("/documents", response_model=DocumentListResponse, tags=["documents"])
def list_documents(
    status_filter: str | None = Query(None, alias="status"),
    file_type: str | None = None,
    supplier: str | None = None,
    needs_review: bool | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    sort_by: str = "uploaded_at",
    sort_dir: str = "desc",
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _user: str = Depends(require_auth),
    db: Session = Depends(get_db),
) -> DocumentListResponse:
    stmt = select(Document).options(selectinload(Document.invoices))
    if status_filter:
        stmt = stmt.where(Document.status == status_filter)
    if file_type:
        stmt = stmt.where(Document.file_type == file_type)
    if needs_review is True:
        stmt = stmt.where(
            or_(
                Document.status == "needs_review",
                Document.invoices.any(Invoice.review_status == "needs_review"),
            )
        )
    if supplier:
        stmt = stmt.where(Document.invoices.any(Invoice.supplier_name.ilike(f"%{supplier}%")))
    if date_from:
        stmt = stmt.where(Document.invoices.any(Invoice.invoice_date >= date_from))
    if date_to:
        stmt = stmt.where(Document.invoices.any(Invoice.invoice_date <= date_to))

    sort_col = getattr(Document, sort_by, Document.uploaded_at)
    stmt = stmt.order_by(asc(sort_col) if sort_dir.lower() == "asc" else desc(sort_col))

    docs = db.scalars(stmt).unique().all()
    total = len(docs)
    start = (page - 1) * page_size
    sliced = docs[start : start + page_size]

    return DocumentListResponse(
        items=[_doc_to_summary(d, d.invoices) for d in sliced],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/documents/{document_id}", response_model=DocumentSummary, tags=["documents"])
def get_document(
    document_id: uuid.UUID,
    _user: str = Depends(require_auth),
    db: Session = Depends(get_db),
) -> DocumentSummary:
    doc = db.scalar(
        select(Document)
        .options(selectinload(Document.invoices))
        .where(Document.id == document_id)
    )
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    return _doc_to_summary(doc, doc.invoices)


@router.get("/documents/{document_id}/status", response_model=DocumentStatusResponse, tags=["documents"])
def get_document_status(
    document_id: uuid.UUID,
    _user: str = Depends(require_auth),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> DocumentStatusResponse:
    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    progress = get_redis_progress(settings.redis_url, document_id)
    if progress and doc.status == "processing":
        return DocumentStatusResponse(
            document_id=doc.id,
            status=doc.status,
            step=progress.get("step", "processing"),
            percent=int(progress.get("percent", 20)),
            pages_done=int(progress.get("pages_done", 0)),
            page_count=progress.get("page_count") or doc.page_count,
            error_message=doc.error_message,
        )

    percent = 100 if doc.status in ("completed", "needs_review", "failed") else 0
    return DocumentStatusResponse(
        document_id=doc.id,
        status=doc.status,
        step=doc.status,
        percent=percent,
        pages_done=doc.page_count or 0 if percent == 100 else 0,
        page_count=doc.page_count,
        error_message=doc.error_message,
    )


@router.get("/documents/{document_id}/result", response_model=DocumentResultResponse, tags=["documents"])
def get_document_result(
    document_id: uuid.UUID,
    _user: str = Depends(require_auth),
    db: Session = Depends(get_db),
) -> DocumentResultResponse:
    doc = db.scalar(
        select(Document)
        .options(
            selectinload(Document.invoices).selectinload(Invoice.line_items),
            selectinload(Document.invoices).selectinload(Invoice.validation_errors),
            selectinload(Document.invoices).selectinload(Invoice.corrections),
        )
        .where(Document.id == document_id)
    )
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    invoices_out = [
        InvoiceOut(
            id=inv.id,
            document_id=inv.document_id,
            page_start=inv.page_start,
            page_end=inv.page_end,
            invoice_number=inv.invoice_number,
            invoice_date=inv.invoice_date,
            supplier_name=inv.supplier_name,
            customer_name=inv.customer_name,
            subtotal=inv.subtotal,
            tax=inv.tax,
            total=inv.total,
            currency=inv.currency,
            field_confidence=inv.field_confidence,
            raw_llm_output=inv.raw_llm_output,
            review_status=inv.review_status,
            line_items=sorted(inv.line_items, key=lambda x: x.line_no),
            validation_errors=inv.validation_errors,
            corrections=sorted(inv.corrections, key=lambda x: x.corrected_at, reverse=True),
        )
        for inv in doc.invoices
    ]
    return DocumentResultResponse(
        document=_doc_to_summary(doc, doc.invoices),
        invoices=invoices_out,
    )


@router.get("/documents/{document_id}/text", response_model=DocumentTextResponse, tags=["documents"])
def get_document_text(
    document_id: uuid.UUID,
    _user: str = Depends(require_auth),
    db: Session = Depends(get_db),
) -> DocumentTextResponse:
    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    pages = db.scalars(
        select(DocumentPage)
        .where(DocumentPage.document_id == document_id)
        .order_by(DocumentPage.page_number)
    ).all()
    return DocumentTextResponse(
        document_id=document_id,
        pages=[
            DocumentPageTextOut(
                page_number=p.page_number,
                sheet_name=p.sheet_name,
                method=p.method,
                text=p.text,
                ocr_confidence=p.ocr_confidence,
            )
            for p in pages
        ],
    )


@router.get("/documents/{document_id}/file", tags=["documents"])
def download_document_file(
    document_id: uuid.UUID,
    _user: str = Depends(require_auth),
    db: Session = Depends(get_db),
):
    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    path = Path(doc.storage_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Stored file missing")
    return FileResponse(path=str(path), filename=doc.original_filename)


@router.patch("/invoices/{invoice_id}", response_model=InvoiceOut, tags=["invoices"])
def patch_invoice(
    invoice_id: uuid.UUID,
    payload: InvoicePatchIn,
    user: str = Depends(require_auth),
    db: Session = Depends(get_db),
) -> InvoiceOut:
    inv = db.scalar(
        select(Invoice)
        .options(
            selectinload(Invoice.line_items),
            selectinload(Invoice.validation_errors),
            selectinload(Invoice.corrections),
        )
        .where(Invoice.id == invoice_id)
    )
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")

    updates = payload.model_dump(exclude_unset=True, exclude={"line_items"})
    for field_name, new_val in updates.items():
        old_val = getattr(inv, field_name)
        if old_val != new_val:
            db.add(
                Correction(
                    invoice_id=inv.id,
                    field=field_name,
                    old_value=None if old_val is None else str(old_val),
                    new_value=None if new_val is None else str(new_val),
                    corrected_by=user,
                )
            )
            setattr(inv, field_name, new_val)

    if payload.line_items is not None:
        for existing in list(inv.line_items):
            db.delete(existing)
        db.flush()
        for idx, item in enumerate(payload.line_items, start=1):
            db.add(
                LineItem(
                    invoice_id=inv.id,
                    line_no=idx,
                    description=item.description,
                    quantity=item.quantity,
                    unit_price=item.unit_price,
                    line_total=item.line_total,
                    tax_rate=item.tax_rate,
                )
            )
        db.flush()

    # Re-run validation
    for err in list(inv.validation_errors):
        db.delete(err)
    db.flush()

    db.refresh(inv)
    inv_dict = {
        "invoice_number": inv.invoice_number,
        "invoice_date": inv.invoice_date,
        "supplier_name": inv.supplier_name,
        "customer_name": inv.customer_name,
        "subtotal": inv.subtotal,
        "tax": inv.tax,
        "total": inv.total,
        "currency": inv.currency,
        "field_confidence": inv.field_confidence or {},
    }
    line_dicts = [
        {
            "description": li.description,
            "quantity": li.quantity,
            "unit_price": li.unit_price,
            "line_total": li.line_total,
        }
        for li in inv.line_items
    ]
    issues, needs_review = validate_invoice(inv_dict, line_items=line_dicts)
    inv.review_status = "needs_review" if needs_review else "corrected"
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

    doc = db.get(Document, inv.document_id)
    if doc:
        doc.status = "needs_review" if needs_review else "completed"

    db.commit()
    db.refresh(inv)
    return InvoiceOut(
        id=inv.id,
        document_id=inv.document_id,
        page_start=inv.page_start,
        page_end=inv.page_end,
        invoice_number=inv.invoice_number,
        invoice_date=inv.invoice_date,
        supplier_name=inv.supplier_name,
        customer_name=inv.customer_name,
        subtotal=inv.subtotal,
        tax=inv.tax,
        total=inv.total,
        currency=inv.currency,
        field_confidence=inv.field_confidence,
        raw_llm_output=inv.raw_llm_output,
        review_status=inv.review_status,
        line_items=sorted(inv.line_items, key=lambda x: x.line_no),
        validation_errors=inv.validation_errors,
        corrections=sorted(inv.corrections, key=lambda x: x.corrected_at, reverse=True),
    )


@router.post("/invoices/{invoice_id}/approve", response_model=InvoiceOut, tags=["invoices"])
def approve_invoice(
    invoice_id: uuid.UUID,
    _user: str = Depends(require_auth),
    db: Session = Depends(get_db),
) -> InvoiceOut:
    inv = db.scalar(
        select(Invoice)
        .options(
            selectinload(Invoice.line_items),
            selectinload(Invoice.validation_errors),
            selectinload(Invoice.corrections),
        )
        .where(Invoice.id == invoice_id)
    )
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")

    inv.review_status = "approved"
    for err in inv.validation_errors:
        err.resolved = True
    doc = db.get(Document, inv.document_id)
    if doc and doc.status == "needs_review":
        doc.status = "completed"
    db.commit()
    db.refresh(inv)
    return InvoiceOut(
        id=inv.id,
        document_id=inv.document_id,
        page_start=inv.page_start,
        page_end=inv.page_end,
        invoice_number=inv.invoice_number,
        invoice_date=inv.invoice_date,
        supplier_name=inv.supplier_name,
        customer_name=inv.customer_name,
        subtotal=inv.subtotal,
        tax=inv.tax,
        total=inv.total,
        currency=inv.currency,
        field_confidence=inv.field_confidence,
        raw_llm_output=inv.raw_llm_output,
        review_status=inv.review_status,
        line_items=sorted(inv.line_items, key=lambda x: x.line_no),
        validation_errors=inv.validation_errors,
        corrections=sorted(inv.corrections, key=lambda x: x.corrected_at, reverse=True),
    )


@router.post("/documents/{document_id}/reprocess", status_code=status.HTTP_202_ACCEPTED, tags=["documents"])
def reprocess_document(
    document_id: uuid.UUID,
    _user: str = Depends(require_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    doc.status = "queued"
    doc.error_message = None
    db.commit()
    job_id = _enqueue_document(doc.id)
    return {"document_id": str(doc.id), "status": doc.status, "job_id": job_id}


@router.post("/batches/{batch_id}/reprocess-failed", status_code=status.HTTP_202_ACCEPTED, tags=["documents"])
def reprocess_failed_batch(
    batch_id: uuid.UUID,
    _user: str = Depends(require_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    failed_docs = db.scalars(
        select(Document).where(Document.batch_id == batch_id, Document.status == "failed")
    ).all()
    requeued = []
    for doc in failed_docs:
        doc.status = "queued"
        doc.error_message = None
        db.commit()
        _enqueue_document(doc.id)
        requeued.append(str(doc.id))
    return {"batch_id": str(batch_id), "requeued_count": len(requeued), "document_ids": requeued}


@router.get("/search", response_model=SearchResponse, tags=["search"])
def search_documents(
    q: str | None = None,
    mode: str = Query("hybrid", pattern="^(keyword|semantic|hybrid)$"),
    supplier: str | None = None,
    currency: str | None = None,
    status_filter: str | None = Query(None, alias="status"),
    limit: int = Query(20, ge=1, le=100),
    _user: str = Depends(require_auth),
    _rl: None = Depends(check_rate_limit("search", 120)),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> SearchResponse:
    keyword_ranks: dict[tuple[uuid.UUID, int], tuple[int, str]] = {}
    semantic_ranks: dict[tuple[uuid.UUID, int], tuple[int, str]] = {}

    # Keyword search
    if mode in ("keyword", "hybrid") and q:
        if db.bind and db.bind.dialect.name == "postgresql":
            rows = db.execute(
                sql_text(
                    "SELECT document_id, page_number, text, "
                    "ts_rank(tsv, plainto_tsquery('english', :q)) AS rank "
                    "FROM document_pages "
                    "WHERE tsv @@ plainto_tsquery('english', :q) "
                    "ORDER BY rank DESC LIMIT :lim"
                ),
                {"q": q, "lim": limit * 2},
            ).all()
            for rank_idx, row in enumerate(rows, start=1):
                keyword_ranks[(row.document_id, row.page_number)] = (
                    rank_idx,
                    (row.text or "")[:300],
                )
        else:
            pages = db.scalars(
                select(DocumentPage).where(DocumentPage.text.ilike(f"%{q}%")).limit(limit * 2)
            ).all()
            for rank_idx, p in enumerate(pages, start=1):
                keyword_ranks[(p.document_id, p.page_number)] = (
                    rank_idx,
                    (p.text or "")[:300],
                )

    # Semantic search
    if mode in ("semantic", "hybrid") and q:
        q_vec = embed_text(
            q,
            api_key=settings.gemini_api_key,
            model=settings.gemini_embedding_model,
            llm_enabled=settings.llm_enabled,
        )
        chunks = db.scalars(select(Chunk)).all()
        scored: list[tuple[float, Chunk]] = []
        for c in chunks:
            if c.embedding:
                sim = cosine_similarity(q_vec, list(c.embedding))
                scored.append((sim, c))
        scored.sort(key=lambda x: x[0], reverse=True)
        for rank_idx, (_, c) in enumerate(scored[: limit * 2], start=1):
            key = (c.document_id, c.page_number or 1)
            if key not in semantic_ranks:
                semantic_ranks[key] = (rank_idx, c.content[:300])

    # Reciprocal Rank Fusion (RRF)
    combined_scores: dict[tuple[uuid.UUID, int], float] = {}
    snippets: dict[tuple[uuid.UUID, int], str] = {}
    k_rrf = 60.0

    for key, (r, snip) in keyword_ranks.items():
        combined_scores[key] = combined_scores.get(key, 0.0) + 1.0 / (k_rrf + r)
        snippets[key] = snip
    for key, (r, snip) in semantic_ranks.items():
        combined_scores[key] = combined_scores.get(key, 0.0) + 1.0 / (k_rrf + r)
        snippets.setdefault(key, snip)

    # Filter-only search when q is empty
    if not q:
        docs = db.scalars(select(Document).options(selectinload(Document.invoices))).all()
        hits: list[SearchHit] = []
        for d in docs:
            if status_filter and d.status != status_filter:
                continue
            inv = d.invoices[0] if d.invoices else None
            if supplier and (not inv or not inv.supplier_name or supplier.lower() not in inv.supplier_name.lower()):
                continue
            if currency and (not inv or inv.currency != currency):
                continue
            hits.append(
                SearchHit(
                    document_id=d.id,
                    filename=d.original_filename,
                    page_number=1,
                    snippet=f"Invoice {inv.invoice_number if inv else 'N/A'} - {inv.supplier_name if inv else ''}",
                    score=1.0,
                    supplier_name=inv.supplier_name if inv else None,
                    invoice_number=inv.invoice_number if inv else None,
                    total=inv.total if inv else None,
                    currency=inv.currency if inv else None,
                )
            )
        return SearchResponse(query=q, mode=mode, hits=hits[:limit])

    sorted_keys = sorted(combined_scores.items(), key=lambda x: x[1], reverse=True)
    hits = []
    for (doc_id, page_no), score in sorted_keys:
        doc = db.scalar(
            select(Document).options(selectinload(Document.invoices)).where(Document.id == doc_id)
        )
        if not doc:
            continue
        if status_filter and doc.status != status_filter:
            continue
        inv = doc.invoices[0] if doc.invoices else None
        if supplier and (not inv or not inv.supplier_name or supplier.lower() not in inv.supplier_name.lower()):
            continue
        if currency and (not inv or inv.currency != currency):
            continue
        hits.append(
            SearchHit(
                document_id=doc.id,
                filename=doc.original_filename,
                page_number=page_no,
                snippet=snippets[(doc_id, page_no)],
                score=round(score, 5),
                supplier_name=inv.supplier_name if inv else None,
                invoice_number=inv.invoice_number if inv else None,
                total=inv.total if inv else None,
                currency=inv.currency if inv else None,
            )
        )
        if len(hits) >= limit:
            break

    return SearchResponse(query=q, mode=mode, hits=hits)


@router.post("/cross-checks/run", response_model=list[CrossCheckOut], tags=["cross-checks"])
def trigger_cross_checks(
    body: CrossCheckRunIn,
    _user: str = Depends(require_auth),
    db: Session = Depends(get_db),
) -> list[CrossCheckOut]:
    docs = db.scalars(select(Document).options(selectinload(Document.invoices))).all()
    pdf_invoices: list[dict[str, Any]] = []
    spreadsheet_rows: list[dict[str, Any]] = []

    for d in docs:
        if d.file_type in ("pdf", "image"):
            for inv in d.invoices:
                pdf_invoices.append(
                    {
                        "id": inv.id,
                        "document_id": d.id,
                        "invoice_number": inv.invoice_number,
                        "invoice_date": inv.invoice_date.isoformat() if inv.invoice_date else None,
                        "supplier_name": inv.supplier_name,
                        "subtotal": inv.subtotal,
                        "tax": inv.tax,
                        "total": inv.total,
                    }
                )
        elif d.file_type in ("xlsx", "xls", "csv"):
            try:
                sheets = parse_spreadsheet(Path(d.storage_path).read_bytes(), d.file_type)
                for s in sheets:
                    spreadsheet_rows.extend(rows_to_invoice_dicts(s.rows))
            except Exception:
                pass

    results = run_cross_checks(pdf_invoices, spreadsheet_rows, mode=body.mode)
    saved: list[CrossCheck] = []
    for r in results:
        cc = CrossCheck(
            type=r["type"],
            left_invoice_id=r["left_invoice_id"],
            right_ref=r["right_ref"],
            result=r["result"],
            details=r["details"],
        )
        db.add(cc)
        saved.append(cc)
    db.commit()
    for cc in saved:
        db.refresh(cc)
    return saved


@router.get("/cross-checks", response_model=list[CrossCheckOut], tags=["cross-checks"])
def list_cross_checks(
    _user: str = Depends(require_auth),
    db: Session = Depends(get_db),
) -> list[CrossCheckOut]:
    return db.scalars(select(CrossCheck).order_by(desc(CrossCheck.created_at)).limit(200)).all()


@router.get("/metrics", response_model=MetricsResponse, tags=["system"])
def get_metrics(
    _user: str = Depends(require_auth),
    db: Session = Depends(get_db),
) -> MetricsResponse:
    total_docs = db.scalar(select(func.count()).select_from(Document)) or 0
    completed = db.scalar(select(func.count()).select_from(Document).where(Document.status == "completed")) or 0
    needs_review = db.scalar(select(func.count()).select_from(Document).where(Document.status == "needs_review")) or 0
    failed = db.scalar(select(func.count()).select_from(Document).where(Document.status == "failed")) or 0
    queued_proc = (
        db.scalar(
            select(func.count()).select_from(Document).where(Document.status.in_(["queued", "processing"]))
        )
        or 0
    )
    avg_ms = db.scalar(select(func.avg(Document.processing_ms)).where(Document.processing_ms.is_not(None)))
    total_invoices = db.scalar(select(func.count()).select_from(Invoice)) or 0

    finished = completed + needs_review + failed
    success_rate = round((completed + needs_review) / finished, 4) if finished > 0 else 1.0
    return MetricsResponse(
        total_documents=total_docs,
        completed_documents=completed,
        needs_review_documents=needs_review,
        failed_documents=failed,
        queued_or_processing=queued_proc,
        success_rate=success_rate,
        avg_processing_ms=round(float(avg_ms), 2) if avg_ms is not None else None,
        total_invoices=total_invoices,
    )
