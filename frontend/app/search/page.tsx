"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { api } from "@/lib/api";

export default function SearchPage() {
  const [q, setQ] = useState("");
  const [submittedQ, setSubmittedQ] = useState("");
  const [mode, setMode] = useState<"hybrid" | "keyword" | "semantic">("hybrid");
  const [supplier, setSupplier] = useState("");

  const searchQuery = useQuery({
    queryKey: ["search", submittedQ, mode, supplier],
    queryFn: () => {
      const params: Record<string, string> = { mode };
      if (submittedQ) params.q = submittedQ;
      if (supplier) params.supplier = supplier;
      return api.search(params);
    },
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Search Documents</h1>
        <p className="text-sm text-slate-500">
          Keyword (PostgreSQL full-text), Semantic (pgvector), or Hybrid (Reciprocal Rank Fusion).
        </p>
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          setSubmittedQ(q);
        }}
        className="flex flex-wrap gap-3 rounded-xl border border-slate-200 bg-white p-4"
      >
        <input
          type="text"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search invoices, line items, suppliers, or concepts..."
          className="flex-1 min-w-[220px] rounded-lg border border-slate-300 px-3 py-2 text-sm"
        />
        <select
          value={mode}
          onChange={(e) => setMode(e.target.value as "hybrid" | "keyword" | "semantic")}
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
        >
          <option value="hybrid">Hybrid</option>
          <option value="keyword">Keyword</option>
          <option value="semantic">Semantic</option>
        </select>
        <input
          type="text"
          value={supplier}
          onChange={(e) => setSupplier(e.target.value)}
          placeholder="Supplier filter..."
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
        />
        <button
          type="submit"
          className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800"
        >
          Search
        </button>
      </form>

      <div className="space-y-3">
        {searchQuery.data?.hits.map((hit, idx) => (
          <div
            key={`${hit.document_id}-${hit.page_number}-${idx}`}
            className="rounded-xl border border-slate-200 bg-white p-4 space-y-1.5"
          >
            <div className="flex items-center justify-between">
              <Link
                href={`/documents/${hit.document_id}`}
                className="font-semibold text-slate-900 hover:underline"
              >
                {hit.filename} {hit.page_number ? `(Page ${hit.page_number})` : ""}
              </Link>
              <span className="text-xs text-slate-400">Score: {hit.score}</span>
            </div>
            <div className="text-xs text-slate-500">
              {hit.supplier_name || "Unknown Supplier"} · Invoice #{hit.invoice_number || "—"} ·{" "}
              {hit.total ? `${hit.currency || ""} ${hit.total}` : "—"}
            </div>
            <p className="text-sm text-slate-700">{hit.snippet}</p>
          </div>
        ))}
        {searchQuery.data?.hits.length === 0 && (
          <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
            No matching documents found.
          </div>
        )}
      </div>
    </div>
  );
}
