"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { api } from "@/lib/api";

export default function ReviewQueuePage() {
  const { data, isLoading } = useQuery({
    queryKey: ["review-queue"],
    queryFn: () => api.listDocuments({ needs_review: "true", page_size: "50" }),
    refetchInterval: 5000,
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Manual Review Queue</h1>
        <p className="text-sm text-slate-500">
          Documents flagged with validation errors, duplicates, or low OCR/extraction confidence.
        </p>
      </div>

      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50 text-left text-xs font-semibold uppercase text-slate-500">
            <tr>
              <th className="px-4 py-3">Document</th>
              <th className="px-4 py-3">Supplier</th>
              <th className="px-4 py-3">Invoice #</th>
              <th className="px-4 py-3">Total</th>
              <th className="px-4 py-3 text-right">Action</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {isLoading && (
              <tr>
                <td colSpan={5} className="px-4 py-8 text-center text-slate-500">
                  Loading review queue...
                </td>
              </tr>
            )}
            {data?.items.length === 0 && (
              <tr>
                <td colSpan={5} className="px-4 py-8 text-center text-slate-500">
                  No documents currently need review.
                </td>
              </tr>
            )}
            {data?.items.map((doc) => (
              <tr key={doc.id} className="hover:bg-slate-50">
                <td className="px-4 py-3 font-medium text-slate-900">{doc.original_filename}</td>
                <td className="px-4 py-3 text-slate-700">{doc.supplier_name || "—"}</td>
                <td className="px-4 py-3 text-slate-700">{doc.invoice_number || "—"}</td>
                <td className="px-4 py-3 text-slate-700">
                  {doc.total ? `${doc.currency || ""} ${doc.total}` : "—"}
                </td>
                <td className="px-4 py-3 text-right">
                  <Link
                    href={`/documents/${doc.id}`}
                    className="rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-700"
                  >
                    Review & Correct
                  </Link>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
