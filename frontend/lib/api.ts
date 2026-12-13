const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api/v1";
const API_KEY = process.env.NEXT_PUBLIC_API_KEY || "dev-api-key-change-me";

export interface DocumentSummary {
  id: string;
  batch_id: string | null;
  original_filename: string;
  file_type: string;
  file_hash: string;
  size_bytes: number | null;
  page_count: number | null;
  status: string;
  error_message: string | null;
  uploaded_at: string;
  completed_at: string | null;
  processing_ms: number | null;
  needs_review: boolean;
  supplier_name: string | null;
  invoice_number: string | null;
  total: string | null;
  currency: string | null;
}

export interface LineItem {
  id: string;
  line_no: number;
  description: string | null;
  quantity: string | null;
  unit_price: string | null;
  line_total: string | null;
}

export interface ValidationError {
  id: string;
  rule_code: string;
  severity: "error" | "warning";
  field: string | null;
  message: string;
  resolved: boolean;
}

export interface Correction {
  id: string;
  field: string;
  old_value: string | null;
  new_value: string | null;
  corrected_by: string | null;
  corrected_at: string;
}

export interface Invoice {
  id: string;
  document_id: string;
  page_start: number | null;
  page_end: number | null;
  invoice_number: string | null;
  invoice_date: string | null;
  supplier_name: string | null;
  customer_name: string | null;
  subtotal: string | null;
  tax: string | null;
  total: string | null;
  currency: string | null;
  field_confidence: Record<string, number> | null;
  raw_llm_output: Record<string, unknown> | null;
  review_status: string;
  line_items: LineItem[];
  validation_errors: ValidationError[];
  corrections: Correction[];
}

export interface DocumentResult {
  document: DocumentSummary;
  invoices: Invoice[];
}

export interface SearchHit {
  document_id: string;
  filename: string;
  page_number: number | null;
  snippet: string;
  score: number;
  supplier_name: string | null;
  invoice_number: string | null;
  total: string | null;
  currency: string | null;
}

export interface CrossCheckItem {
  id: string;
  type: string;
  left_invoice_id: string;
  right_ref: Record<string, unknown> | null;
  result: string;
  details: Record<string, unknown> | null;
  created_at: string;
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  headers.set("X-API-Key", API_KEY);
  const res = await fetch(`${API_URL}${path}`, { ...init, headers });
  if (!res.ok) {
    const msg = await res.text();
    throw new Error(msg || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export function getDocumentFileUrl(documentId: string): string {
  return `${API_URL}/documents/${documentId}/file`;
}

export const api = {
  listDocuments: (params: Record<string, string>) => {
    const qs = new URLSearchParams(params).toString();
    return apiFetch<{ items: DocumentSummary[]; total: number; page: number; page_size: number }>(
      `/documents${qs ? `?${qs}` : ""}`
    );
  },
  getDocumentResult: (id: string) => apiFetch<DocumentResult>(`/documents/${id}/result`),
  getDocumentText: (id: string) =>
    apiFetch<{ document_id: string; pages: { page_number: number; method: string; text: string | null; ocr_confidence: number | null }[] }>(
      `/documents/${id}/text`
    ),
  getDocumentStatus: (id: string) =>
    apiFetch<{ document_id: string; status: string; step: string; percent: number; pages_done: number; page_count: number | null }>(
      `/documents/${id}/status`
    ),
  uploadFiles: (files: File[]) => {
    const form = new FormData();
    files.forEach((f) => form.append("files", f));
    return apiFetch<{ batch_id: string; documents: { document_id: string; filename: string; file_type: string; status: string }[] }>(
      "/documents/upload",
      { method: "POST", body: form }
    );
  },
  reprocessDocument: (id: string) =>
    apiFetch<{ document_id: string; status: string }>(`/documents/${id}/reprocess`, { method: "POST" }),
  patchInvoice: (id: string, body: Record<string, unknown>) =>
    apiFetch<Invoice>(`/invoices/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  approveInvoice: (id: string) =>
    apiFetch<Invoice>(`/invoices/${id}/approve`, { method: "POST" }),
  search: (params: Record<string, string>) => {
    const qs = new URLSearchParams(params).toString();
    return apiFetch<{ query: string | null; mode: string; hits: SearchHit[] }>(`/search?${qs}`);
  },
  runCrossChecks: (mode: string) =>
    apiFetch<CrossCheckItem[]>("/cross-checks/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode }),
    }),
  listCrossChecks: () => apiFetch<CrossCheckItem[]>("/cross-checks"),
  getMetrics: () =>
    apiFetch<{
      total_documents: number;
      completed_documents: number;
      needs_review_documents: number;
      failed_documents: number;
      queued_or_processing: number;
      success_rate: number;
      avg_processing_ms: number | null;
      total_invoices: number;
    }>("/metrics"),
};
