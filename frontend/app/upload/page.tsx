"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { api } from "@/lib/api";

const ALLOWED_EXTS = [".pdf", ".jpg", ".jpeg", ".png", ".tiff", ".tif", ".xlsx", ".xls", ".csv"];

export default function UploadPage() {
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [batchResult, setBatchResult] = useState<{
    batch_id: string;
    documents: { document_id: string; filename: string; file_type: string; status: string }[];
  } | null>(null);

  const handleFiles = (files: FileList | null) => {
    if (!files) return;
    setErrorMsg(null);
    const valid: File[] = [];
    for (const f of Array.from(files)) {
      const lower = f.name.toLowerCase();
      if (!ALLOWED_EXTS.some((ext) => lower.endsWith(ext))) {
        setErrorMsg(`Unsupported file extension: ${f.name}`);
        continue;
      }
      if (f.size > 50 * 1024 * 1024) {
        setErrorMsg(`File too large (> 50 MB): ${f.name}`);
        continue;
      }
      valid.push(f);
    }
    setSelectedFiles((prev) => [...prev, ...valid]);
  };

  const uploadMut = useMutation({
    mutationFn: (files: File[]) => api.uploadFiles(files),
    onSuccess: (data) => {
      setBatchResult(data);
      setSelectedFiles([]);
    },
    onError: (err: Error) => {
      setErrorMsg(err.message);
    },
  });

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Upload Documents</h1>
        <p className="text-sm text-slate-500">
          Supported formats: PDF, JPG, PNG, TIFF, XLSX, XLS, CSV (max 50 MB each).
        </p>
      </div>

      <label
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          handleFiles(e.dataTransfer.files);
        }}
        className="flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed border-slate-300 bg-white p-12 text-center transition hover:border-slate-400"
      >
        <p className="text-sm font-medium text-slate-700">
          Drag and drop files here, or click to browse
        </p>
        <p className="mt-1 text-xs text-slate-400">Multi-file batch upload supported</p>
        <input
          type="file"
          multiple
          className="hidden"
          onChange={(e) => handleFiles(e.target.files)}
        />
      </label>

      {errorMsg && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
          {errorMsg}
        </div>
      )}

      {selectedFiles.length > 0 && (
        <div className="rounded-xl border border-slate-200 bg-white p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-800">
              Selected ({selectedFiles.length})
            </h2>
            <button
              onClick={() => uploadMut.mutate(selectedFiles)}
              disabled={uploadMut.isPending}
              className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
            >
              {uploadMut.isPending ? "Uploading..." : "Start Processing"}
            </button>
          </div>
          <ul className="divide-y divide-slate-100 text-sm">
            {selectedFiles.map((f, idx) => (
              <li key={idx} className="flex items-center justify-between py-2">
                <span>{f.name}</span>
                <span className="text-xs text-slate-400">
                  {(f.size / 1024).toFixed(1)} KB
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {batchResult && (
        <div className="rounded-xl border border-slate-200 bg-white p-4 space-y-3">
          <div className="text-sm font-semibold text-slate-900">
            Batch Queued: <span className="font-mono text-xs">{batchResult.batch_id}</span>
          </div>
          <div className="space-y-2">
            {batchResult.documents.map((d) => (
              <UploadProgressRow key={d.document_id} doc={d} />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function UploadProgressRow({
  doc,
}: {
  doc: { document_id: string; filename: string; file_type: string; status: string };
}) {
  const statusQuery = useQuery({
    queryKey: ["doc-status", doc.document_id],
    queryFn: () => api.getDocumentStatus(doc.document_id),
    refetchInterval: (q) => {
      const st = q.state.data?.status;
      return st === "completed" || st === "needs_review" || st === "failed" ? false : 2000;
    },
  });

  const st = statusQuery.data;
  const pct = st?.percent ?? 0;

  return (
    <div className="rounded-lg border border-slate-100 p-3 text-sm">
      <div className="flex items-center justify-between">
        <Link href={`/documents/${doc.document_id}`} className="font-medium hover:underline">
          {doc.filename}
        </Link>
        <span className="text-xs font-medium uppercase text-slate-600">
          {st?.status || doc.status} ({pct}%)
        </span>
      </div>
      <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-slate-100">
        <div
          className="h-full bg-slate-900 transition-all"
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}
