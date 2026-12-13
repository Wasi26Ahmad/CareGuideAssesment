"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { api, getDocumentFileUrl, Invoice } from "@/lib/api";

export default function DocumentDetailPage() {
  const params = useParams<{ id: string }>();
  const docId = params.id;
  const qc = useQueryClient();

  const resultQuery = useQuery({
    queryKey: ["doc-result", docId],
    queryFn: () => api.getDocumentResult(docId),
  });

  const textQuery = useQuery({
    queryKey: ["doc-text", docId],
    queryFn: () => api.getDocumentText(docId),
  });

  const doc = resultQuery.data?.document;
  const invoices = resultQuery.data?.invoices || [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">
            {doc?.original_filename || "Document Detail"}
          </h1>
          {doc && (
            <p className="text-sm text-slate-500">
              Type: {doc.file_type.toUpperCase()} · Status: {doc.status} · Pages:{" "}
              {doc.page_count ?? "—"}
            </p>
          )}
        </div>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {/* Left pane: Original preview + Extracted Text */}
        <div className="space-y-4">
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <h2 className="mb-3 text-sm font-semibold text-slate-800">Original Document</h2>
            {doc?.file_type === "pdf" && (
              <iframe
                src={getDocumentFileUrl(docId)}
                className="h-[460px] w-full rounded border border-slate-200"
                title="PDF Preview"
              />
            )}
            {doc?.file_type === "image" && (
              <img
                src={getDocumentFileUrl(docId)}
                alt={doc.original_filename}
                className="max-h-[460px] w-full rounded border border-slate-200 object-contain"
              />
            )}
            {doc && doc.file_type !== "pdf" && doc.file_type !== "image" && (
              <p className="text-sm text-slate-500">
                Spreadsheet preview shown in extracted text below.
              </p>
            )}
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <h2 className="mb-2 text-sm font-semibold text-slate-800">Extracted Text</h2>
            <div className="max-h-80 space-y-3 overflow-y-auto text-xs">
              {textQuery.data?.pages.map((p) => (
                <div key={p.page_number} className="rounded border border-slate-100 bg-slate-50 p-3">
                  <div className="mb-1 font-semibold text-slate-600">
                    Page {p.page_number} ({p.method}
                    {p.ocr_confidence != null ? ` · conf ${(p.ocr_confidence * 100).toFixed(0)}%` : ""}
                    )
                  </div>
                  <pre className="whitespace-pre-wrap font-mono text-slate-700">{p.text}</pre>
                </div>
              ))}
            </div>
          </div>
        </div>

        {/* Right pane: Invoices, Validation Errors, Inline Edit */}
        <div className="space-y-6">
          {invoices.length === 0 && !resultQuery.isLoading && (
            <div className="rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-500">
              No extracted invoices for this document yet.
            </div>
          )}
          {invoices.map((inv) => (
            <InvoiceEditorCard
              key={inv.id}
              invoice={inv}
              onUpdated={() => {
                qc.invalidateQueries({ queryKey: ["doc-result", docId] });
                qc.invalidateQueries({ queryKey: ["documents"] });
              }}
            />
          ))}
        </div>
      </div>
    </div>
  );
}

function InvoiceEditorCard({
  invoice,
  onUpdated,
}: {
  invoice: Invoice;
  onUpdated: () => void;
}) {
  const [form, setForm] = useState({
    invoice_number: invoice.invoice_number || "",
    invoice_date: invoice.invoice_date || "",
    supplier_name: invoice.supplier_name || "",
    customer_name: invoice.customer_name || "",
    subtotal: invoice.subtotal || "",
    tax: invoice.tax || "",
    total: invoice.total || "",
    currency: invoice.currency || "",
  });

  useEffect(() => {
    setForm({
      invoice_number: invoice.invoice_number || "",
      invoice_date: invoice.invoice_date || "",
      supplier_name: invoice.supplier_name || "",
      customer_name: invoice.customer_name || "",
      subtotal: invoice.subtotal || "",
      tax: invoice.tax || "",
      total: invoice.total || "",
      currency: invoice.currency || "",
    });
  }, [invoice]);

  const saveMut = useMutation({
    mutationFn: () =>
      api.patchInvoice(invoice.id, {
        invoice_number: form.invoice_number || null,
        invoice_date: form.invoice_date || null,
        supplier_name: form.supplier_name || null,
        customer_name: form.customer_name || null,
        subtotal: form.subtotal ? Number(form.subtotal) : null,
        tax: form.tax ? Number(form.tax) : null,
        total: form.total ? Number(form.total) : null,
        currency: form.currency || null,
      }),
    onSuccess: onUpdated,
  });

  const approveMut = useMutation({
    mutationFn: () => api.approveInvoice(invoice.id),
    onSuccess: onUpdated,
  });

  const evidence = (invoice.raw_llm_output?.evidence as Record<string, string> | undefined) || {};

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-5 space-y-5">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-base font-semibold text-slate-900">
            Invoice {invoice.invoice_number || "(Unnumbered)"}
          </h3>
          <span className="text-xs text-slate-500">
            Pages {invoice.page_start}–{invoice.page_end} · Review Status:{" "}
            <strong>{invoice.review_status}</strong>
          </span>
        </div>
        <button
          onClick={() => approveMut.mutate()}
          disabled={approveMut.isPending}
          className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-700"
        >
          Approve
        </button>
      </div>

      {invoice.validation_errors.length > 0 && (
        <div className="space-y-2">
          <h4 className="text-xs font-semibold uppercase text-slate-500">Validation Issues</h4>
          {invoice.validation_errors.map((err) => (
            <div
              key={err.id}
              className={`rounded-lg border px-3 py-2 text-xs ${
                err.severity === "error"
                  ? "border-rose-200 bg-rose-50 text-rose-800"
                  : "border-amber-200 bg-amber-50 text-amber-800"
              }`}
            >
              <span className="font-semibold">{err.rule_code}</span>: {err.message}
            </div>
          ))}
        </div>
      )}

      <div className="grid grid-cols-2 gap-3 text-sm">
        {(
          [
            ["invoice_number", "Invoice Number"],
            ["invoice_date", "Invoice Date (YYYY-MM-DD)"],
            ["supplier_name", "Supplier Name"],
            ["customer_name", "Customer Name"],
            ["subtotal", "Subtotal"],
            ["tax", "Tax"],
            ["total", "Total"],
            ["currency", "Currency"],
          ] as const
        ).map(([key, label]) => (
          <div key={key}>
            <label className="block text-xs font-medium text-slate-600">{label}</label>
            <input
              type="text"
              value={form[key]}
              onChange={(e) => setForm((f) => ({ ...f, [key]: e.target.value }))}
              className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-sm"
            />
            {evidence[key] && (
              <div className="mt-0.5 truncate text-[11px] text-slate-400" title={evidence[key]}>
                Evidence: &ldquo;{evidence[key]}&rdquo;
              </div>
            )}
          </div>
        ))}
      </div>

      <div className="flex justify-end">
        <button
          onClick={() => saveMut.mutate()}
          disabled={saveMut.isPending}
          className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800"
        >
          {saveMut.isPending ? "Saving..." : "Save & Revalidate"}
        </button>
      </div>

      {invoice.line_items.length > 0 && (
        <div>
          <h4 className="mb-2 text-xs font-semibold uppercase text-slate-500">Line Items</h4>
          <table className="min-w-full divide-y divide-slate-200 text-xs">
            <thead className="bg-slate-50 text-left text-slate-500">
              <tr>
                <th className="px-2 py-1.5">#</th>
                <th className="px-2 py-1.5">Description</th>
                <th className="px-2 py-1.5">Qty</th>
                <th className="px-2 py-1.5">Unit Price</th>
                <th className="px-2 py-1.5">Total</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {invoice.line_items.map((li) => (
                <tr key={li.id}>
                  <td className="px-2 py-1.5">{li.line_no}</td>
                  <td className="px-2 py-1.5">{li.description || "—"}</td>
                  <td className="px-2 py-1.5">{li.quantity || "—"}</td>
                  <td className="px-2 py-1.5">{li.unit_price || "—"}</td>
                  <td className="px-2 py-1.5">{li.line_total || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {invoice.corrections.length > 0 && (
        <div>
          <h4 className="mb-2 text-xs font-semibold uppercase text-slate-500">
            Correction History
          </h4>
          <ul className="space-y-1 text-xs text-slate-600">
            {invoice.corrections.map((c) => (
              <li key={c.id}>
                <span className="font-medium">{c.field}</span>: {c.old_value ?? "null"} →{" "}
                {c.new_value ?? "null"}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
