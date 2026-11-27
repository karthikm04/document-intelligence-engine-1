import { useState } from "react";
import { FileText, Download, Presentation, FileDown, Trash2, Loader2 } from "lucide-react";
import type { DocumentSummary } from "../../lib/types";
import { deleteDocument, getExportUrl } from "../../lib/api";
import { PipelineStatus } from "./PipelineStatus";

interface DocumentRowProps {
  doc: DocumentSummary;
  onDeleted: () => void;
}

function formatDate(iso: string): string {
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

export function DocumentRow({ doc, onDeleted }: DocumentRowProps) {
  const [deleting, setDeleting] = useState(false);

  const handleDelete = async () => {
    if (!window.confirm(`Delete "${doc.filename}"? This removes it from your list.`)) return;
    setDeleting(true);
    try {
      await deleteDocument(doc.id);
      onDeleted();
    } catch (err) {
      window.alert(err instanceof Error ? err.message : "Delete failed.");
      setDeleting(false);
    }
  };

  return (
    <div
      id={`doc-row-${doc.id}`}
      className="flex items-center justify-between gap-4 border-b border-slate-100 bg-white px-4 py-3.5 transition-colors last:border-0 hover:bg-slate-50 dark:border-slate-800 dark:bg-transparent dark:hover:bg-slate-900"
    >
      <div className="flex min-w-0 items-center gap-3">
        <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-blue-50 dark:bg-blue-950/40">
          <FileText size={16} className="text-blue-600 dark:text-blue-300" />
        </div>
        <div className="min-w-0">
          <p className="truncate text-sm font-medium text-slate-800 dark:text-slate-100">
            {doc.filename}
          </p>
          <p className="text-xs text-slate-400">
            {formatDate(doc.created_at)}
            {doc.doc_class ? ` · ${doc.doc_class}` : ""}
          </p>
        </div>
      </div>

      <div className="hidden shrink-0 md:block">
        <PipelineStatus status={doc.status} />
      </div>

      <div className="flex shrink-0 items-center gap-1.5">
        <a
          href={getExportUrl(doc.id, "docx")}
          target="_blank"
          rel="noreferrer"
          className="flex items-center gap-1 rounded-md border border-slate-200 px-2 py-1 text-xs font-medium text-slate-600 transition-colors hover:border-blue-300 hover:text-blue-600 dark:border-slate-700 dark:text-slate-300"
        >
          <Download size={12} /> DOCX
        </a>

        <a
          href={getExportUrl(doc.id, "pdf")}
          target="_blank"
          rel="noreferrer"
          title="Original PDF (view/download — PDFs aren't click-to-edit; use DOCX/PPTX to edit)"
          className="flex items-center gap-1 rounded-md border border-slate-200 px-2 py-1 text-xs font-medium text-slate-600 transition-colors hover:border-blue-300 hover:text-blue-600 dark:border-slate-700 dark:text-slate-300"
        >
          <FileDown size={12} /> PDF
        </a>

        <a
          href={getExportUrl(doc.id, "pptx")}
          target="_blank"
          rel="noreferrer"
          className="flex items-center gap-1 rounded-md border border-slate-200 px-2 py-1 text-xs font-medium text-slate-600 transition-colors hover:border-blue-300 hover:text-blue-600 dark:border-slate-700 dark:text-slate-300"
        >
          <Presentation size={12} /> PPTX
        </a>

        <button
          type="button"
          onClick={handleDelete}
          disabled={deleting}
          title="Delete document"
          aria-label={`Delete ${doc.filename}`}
          className="flex items-center gap-1 rounded-md border border-red-200 px-2 py-1 text-xs font-medium text-red-600 transition-colors hover:bg-red-50 disabled:opacity-50 dark:border-red-900/60 dark:text-red-400 dark:hover:bg-red-950/30"
        >
          {deleting ? <Loader2 size={12} className="animate-spin" /> : <Trash2 size={12} />} Delete
        </button>
      </div>
    </div>
  );
}