"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/lib/api";

const RESULT_BADGES: Record<string, string> = {
  match: "bg-emerald-100 text-emerald-800",
  mismatch: "bg-rose-100 text-rose-800",
  not_found: "bg-amber-100 text-amber-800",
};

export default function CrossCheckPage() {
  const qc = useQueryClient();
  const [mode, setMode] = useState<"pdf_excel" | "pdf_pdf">("pdf_excel");

  const listQuery = useQuery({
    queryKey: ["cross-checks"],
    queryFn: api.listCrossChecks,
  });

  const runMut = useMutation({
    mutationFn: () => api.runCrossChecks(mode),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["cross-checks"] });
    },
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Cross-Verification</h1>
          <p className="text-sm text-slate-500">
            Compare extracted PDF/image invoices against spreadsheets or other PDFs.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <select
            value={mode}
            onChange={(e) => setMode(e.target.value as "pdf_excel" | "pdf_pdf")}
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
          >
            <option value="pdf_excel">PDF vs Excel/CSV</option>
            <option value="pdf_pdf">PDF vs PDF</option>
          </select>
          <button
            onClick={() => runMut.mutate()}
            disabled={runMut.isPending}
            className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
          >
            {runMut.isPending ? "Running..." : "Run Cross-Check"}
          </button>
        </div>
      </div>

      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50 text-left text-xs font-semibold uppercase text-slate-500">
            <tr>
              <th className="px-4 py-3">Mode</th>
              <th className="px-4 py-3">Left Invoice ID</th>
              <th className="px-4 py-3">Result</th>
              <th className="px-4 py-3">Details</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {listQuery.data?.length === 0 && (
              <tr>
                <td colSpan={4} className="px-4 py-8 text-center text-slate-500">
                  No cross-checks run yet. Click &ldquo;Run Cross-Check&rdquo; above.
                </td>
              </tr>
            )}
            {listQuery.data?.map((cc) => (
              <tr key={cc.id}>
                <td className="px-4 py-3 font-mono text-xs">{cc.type}</td>
                <td className="px-4 py-3 font-mono text-xs">{cc.left_invoice_id}</td>
                <td className="px-4 py-3">
                  <span
                    className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-medium ${
                      RESULT_BADGES[cc.result] || "bg-slate-100 text-slate-800"
                    }`}
                  >
                    {cc.result}
                  </span>
                </td>
                <td className="px-4 py-3 text-xs text-slate-600">
                  <pre className="whitespace-pre-wrap font-mono">
                    {JSON.stringify(cc.details, null, 2)}
                  </pre>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
