"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { api } from "@/lib/api";

const STATUS_COLORS: Record<string, string> = {
  completed: "bg-emerald-100 text-emerald-800",
  needs_review: "bg-amber-100 text-amber-800",
  failed: "bg-rose-100 text-rose-800",
  processing: "bg-sky-100 text-sky-800",
  queued: "bg-slate-100 text-slate-700",
};

export default function DashboardPage() {
  const qc = useQueryClient();
  const [statusFilter, setStatusFilter] = useState("");
  const [typeFilter, setTypeFilter] = useState("");
  const [supplierFilter, setSupplierFilter] = useState("");
  const [page, setPage] = useState(1);

  const metricsQuery = useQuery({
    queryKey: ["metrics"],
    queryFn: api.getMetrics,
    refetchInterval: 4000,
  });

  const docsQuery = useQuery({
    queryKey: ["documents", statusFilter, typeFilter, supplierFilter, page],
    queryFn: () => {
      const params: Record<string, string> = { page: String(page), page_size: "20" };
      if (statusFilter) params.status = statusFilter;
      if (typeFilter) params.file_type = typeFilter;
      if (supplierFilter) params.supplier = supplierFilter;
      return api.listDocuments(params);
    },
    refetchInterval: (query) => {
      const hasActive = query.state.data?.items.some(
        (d) => d.status === "queued" || d.status === "processing"
      );
      return hasActive ? 2000 : 10000;
    },
  });

  const reprocessMut = useMutation({
    mutationFn: (id: string) => api.reprocessDocument(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["documents"] });
      qc.invalidateQueries({ queryKey: ["metrics"] });
    },
  });

  const metrics = metricsQuery.data;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Documents Dashboard</h1>
          <p className="text-sm text-slate-500">
            Monitor ingestion, extraction, validation, and review status.
          </p>
        </div>
        <Link
          href="/upload"
          className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800"
        >
          Upload Documents
        </Link>
      </div>

      {metrics && (
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="text-xs font-medium uppercase text-slate-500">Total Documents</div>
            <div className="mt-1 text-2xl font-bold">{metrics.total_documents}</div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="text-xs font-medium uppercase text-slate-500">Completed</div>
            <div className="mt-1 text-2xl font-bold text-emerald-700">
              {metrics.completed_documents}
            </div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="text-xs font-medium uppercase text-slate-500">Needs Review</div>
            <div className="mt-1 text-2xl font-bold text-amber-700">
              {metrics.needs_review_documents}
            </div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="text-xs font-medium uppercase text-slate-500">Failed</div>
            <div className="mt-1 text-2xl font-bold text-rose-700">{metrics.failed_documents}</div>
          </div>
        </div>
      )}

      <div className="flex flex-wrap gap-3 rounded-xl border border-slate-200 bg-white p-4">
        <select
          value={statusFilter}
          onChange={(e) => {
            setStatusFilter(e.target.value);
            setPage(1);
          }}
          className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
        >
          <option value="">All Statuses</option>
          <option value="queued">Queued</option>
          <option value="processing">Processing</option>
          <option value="completed">Completed</option>
          <option value="needs_review">Needs Review</option>
          <option value="failed">Failed</option>
        </select>

        <select
          value={typeFilter}
          onChange={(e) => {
            setTypeFilter(e.target.value);
            setPage(1);
          }}
          className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
        >
          <option value="">All Types</option>
          <option value="pdf">PDF</option>
          <option value="image">Image</option>
          <option value="xlsx">XLSX</option>
          <option value="xls">XLS</option>
          <option value="csv">CSV</option>
        </select>

        <input
          type="text"
          placeholder="Filter by supplier..."
          value={supplierFilter}
          onChange={(e) => {
            setSupplierFilter(e.target.value);
            setPage(1);
          }}
          className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
        />
      </div>

      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50 text-left text-xs font-semibold uppercase text-slate-500">
            <tr>
              <th className="px-4 py-3">File</th>
              <th className="px-4 py-3">Type</th>
              <th className="px-4 py-3">Supplier</th>
              <th className="px-4 py-3">Invoice #</th>
              <th className="px-4 py-3">Total</th>
              <th className="px-4 py-3">Status</th>
              <th className="px-4 py-3 text-right">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {docsQuery.isLoading && (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-slate-500">
                  Loading documents...
                </td>
              </tr>
            )}
            {docsQuery.data?.items.length === 0 && (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-slate-500">
                  No documents found. Upload files to get started.
                </td>
              </tr>
            )}
            {docsQuery.data?.items.map((doc) => (
              <tr key={doc.id} className="hover:bg-slate-50">
                <td className="px-4 py-3 font-medium text-slate-900">
                  <Link href={`/documents/${doc.id}`} className="hover:underline">
                    {doc.original_filename}
                  </Link>
                  {doc.error_message && (
                    <div className="text-xs text-rose-600">{doc.error_message}</div>
                  )}
                </td>
                <td className="px-4 py-3 uppercase text-slate-600">{doc.file_type}</td>
                <td className="px-4 py-3 text-slate-700">{doc.supplier_name || "—"}</td>
                <td className="px-4 py-3 text-slate-700">{doc.invoice_number || "—"}</td>
                <td className="px-4 py-3 text-slate-700">
                  {doc.total ? `${doc.currency || ""} ${doc.total}` : "—"}
                </td>
                <td className="px-4 py-3">
                  <span
                    className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-medium ${
                      STATUS_COLORS[doc.status] || "bg-slate-100 text-slate-800"
                    }`}
                  >
                    {doc.status}
                  </span>
                </td>
                <td className="px-4 py-3 text-right space-x-2">
                  <Link
                    href={`/documents/${doc.id}`}
                    className="text-xs font-medium text-slate-700 hover:text-slate-900"
                  >
                    View
                  </Link>
                  {(doc.status === "failed" || doc.status === "completed" || doc.status === "needs_review") && (
                    <button
                      onClick={() => reprocessMut.mutate(doc.id)}
                      className="text-xs font-medium text-sky-700 hover:text-sky-900"
                    >
                      Reprocess
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {docsQuery.data && docsQuery.data.total > 20 && (
        <div className="flex items-center justify-between text-sm text-slate-600">
          <span>
            Page {docsQuery.data.page} of {Math.ceil(docsQuery.data.total / 20)}
          </span>
          <div className="space-x-2">
            <button
              disabled={page <= 1}
              onClick={() => setPage((p) => p - 1)}
              className="rounded border px-3 py-1 disabled:opacity-50"
            >
              Prev
            </button>
            <button
              disabled={page * 20 >= docsQuery.data.total}
              onClick={() => setPage((p) => p + 1)}
              className="rounded border px-3 py-1 disabled:opacity-50"
            >
              Next
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
