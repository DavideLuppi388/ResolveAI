"use client";

import type { DocumentItem, DocumentStatus } from "@/lib/types";

import { dangerButton, secondaryButton } from "./ui";

const BADGE: Record<DocumentStatus, string> = {
  pending: "bg-slate-100 text-slate-700",
  processing: "bg-amber-100 text-amber-800",
  ready: "bg-green-100 text-green-800",
  failed: "bg-red-100 text-red-800",
};

export default function DocumentTable({
  documents,
  busyId,
  onReindex,
  onDelete,
}: {
  documents: DocumentItem[];
  busyId: string | null;
  onReindex: (doc: DocumentItem) => void;
  onDelete: (doc: DocumentItem) => void;
}) {
  if (documents.length === 0) {
    return <p className="py-6 text-center text-sm text-slate-500">No documents yet. Upload the first one above.</p>;
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
          <tr>
            <th className="py-2 pr-4 font-medium">Name</th>
            <th className="py-2 pr-4 font-medium">Type</th>
            <th className="py-2 pr-4 font-medium">Status</th>
            <th className="py-2 pr-4 font-medium">Chunks</th>
            <th className="py-2 pr-4 font-medium">Updated</th>
            <th className="py-2 text-right font-medium">Actions</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {documents.map((doc) => {
            const busy = busyId === doc.id || doc.status === "processing" || doc.status === "pending";
            return (
              <tr key={doc.id} className="align-top">
                <td className="py-3 pr-4">
                  <p className="font-medium">{doc.name}</p>
                  <p className="text-xs text-slate-500">{doc.original_filename}</p>
                  {/* "ready" con un errore = l'ultimo aggiornamento e' fallito, vale la versione precedente */}
                  {doc.error && (doc.status === "failed" || doc.status === "ready") && (
                    <p
                      className={`mt-1 max-w-sm break-words text-xs ${
                        doc.status === "failed" ? "text-red-700" : "text-amber-700"
                      }`}
                    >
                      {doc.error}
                    </p>
                  )}
                </td>
                <td className="py-3 pr-4">{doc.source_type === "faq" ? "FAQ" : doc.doc_type}</td>
                <td className="py-3 pr-4">
                  <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${BADGE[doc.status]}`}>
                    {doc.status}
                  </span>
                </td>
                <td className="py-3 pr-4">{doc.status === "ready" ? doc.chunk_count : "-"}</td>
                <td className="py-3 pr-4 text-xs text-slate-500">{new Date(doc.updated_at).toLocaleString()}</td>
                <td className="py-3 text-right">
                  <div className="flex justify-end gap-2">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => onReindex(doc)}
                      className={secondaryButton}
                      title="Index the stored file again"
                    >
                      Reindex
                    </button>
                    <button
                      type="button"
                      disabled={busyId === doc.id}
                      onClick={() => onDelete(doc)}
                      className={dangerButton}
                    >
                      Delete
                    </button>
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
