from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field


class UploadFileResult(BaseModel):
    document_id: UUID
    filename: str
    file_type: str
    status: str
    job_id: str | None = None


class UploadResponse(BaseModel):
    batch_id: UUID
    documents: list[UploadFileResult]


class DocumentSummary(BaseModel):
    id: UUID
    batch_id: UUID | None = None
    original_filename: str
    file_type: str
    file_hash: str
    size_bytes: int | None = None
    page_count: int | None = None
    status: str
    error_message: str | None = None
    uploaded_at: datetime
    completed_at: datetime | None = None
    processing_ms: int | None = None
    needs_review: bool = False
    supplier_name: str | None = None
    invoice_number: str | None = None
    total: Decimal | None = None
    currency: str | None = None


class DocumentListResponse(BaseModel):
    items: list[DocumentSummary]
    total: int
    page: int
    page_size: int


class DocumentStatusResponse(BaseModel):
    document_id: UUID
    status: str
    step: str
    percent: int
    pages_done: int
    page_count: int | None = None
    error_message: str | None = None


class LineItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    line_no: int
    description: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    line_total: Decimal | None = None
    tax_rate: Decimal | None = None


class ValidationErrorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    rule_code: str
    severity: str
    field: str | None = None
    message: str
    resolved: bool


class CorrectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    field: str
    old_value: str | None = None
    new_value: str | None = None
    corrected_by: str | None = None
    corrected_at: datetime


class InvoiceOut(BaseModel):
    id: UUID
    document_id: UUID
    page_start: int | None = None
    page_end: int | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    supplier_name: str | None = None
    customer_name: str | None = None
    subtotal: Decimal | None = None
    tax: Decimal | None = None
    total: Decimal | None = None
    currency: str | None = None
    field_confidence: dict[str, Any] | None = None
    raw_llm_output: dict[str, Any] | None = None
    review_status: str
    line_items: list[LineItemOut] = Field(default_factory=list)
    validation_errors: list[ValidationErrorOut] = Field(default_factory=list)
    corrections: list[CorrectionOut] = Field(default_factory=list)


class DocumentResultResponse(BaseModel):
    document: DocumentSummary
    invoices: list[InvoiceOut]


class DocumentPageTextOut(BaseModel):
    page_number: int
    sheet_name: str | None = None
    method: str
    text: str | None = None
    ocr_confidence: float | None = None


class DocumentTextResponse(BaseModel):
    document_id: UUID
    pages: list[DocumentPageTextOut]


class LineItemUpdateIn(BaseModel):
    description: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    line_total: Decimal | None = None
    tax_rate: Decimal | None = None


class InvoicePatchIn(BaseModel):
    invoice_number: str | None = None
    invoice_date: date | None = None
    supplier_name: str | None = None
    customer_name: str | None = None
    subtotal: Decimal | None = None
    tax: Decimal | None = None
    total: Decimal | None = None
    currency: str | None = None
    line_items: list[LineItemUpdateIn] | None = None


class SearchHit(BaseModel):
    document_id: UUID
    filename: str
    page_number: int | None = None
    snippet: str
    score: float
    supplier_name: str | None = None
    invoice_number: str | None = None
    total: Decimal | None = None
    currency: str | None = None


class SearchResponse(BaseModel):
    query: str | None = None
    mode: str
    hits: list[SearchHit]


class CrossCheckRunIn(BaseModel):
    mode: str = "pdf_excel"  # pdf_excel | pdf_pdf


class CrossCheckOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    type: str
    left_invoice_id: UUID
    right_ref: dict[str, Any] | None = None
    result: str
    details: dict[str, Any] | None = None
    created_at: datetime


class MetricsResponse(BaseModel):
    total_documents: int
    completed_documents: int
    needs_review_documents: int
    failed_documents: int
    queued_or_processing: int
    success_rate: float
    avg_processing_ms: float | None = None
    total_invoices: int
