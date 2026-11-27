import { FileText, Download, Presentation, FileDown } from "lucide-react";
import type { DocumentSummary } from "../../lib/types";
import { getExportUrl } from "../../lib/api";
import { PipelineStatus } from "./PipelineStatus";

interface DocumentRowProps {
  doc: DocumentSummary;
}

function formatDate(iso: string): string {
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

export function DocumentRow({ doc }: DocumentRowProps) {
  return (
    <div
      id={`doc-row-${doc.id}`}
      className="flex items-center justify-between gap-4 border-b border-slate-100 px-4 py-3 transition-shadow last:border-0 dark:border-slate-800"
    >
      <div className="flex min-w-0 items-center gap-3">
        <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-slate-100 dark:bg-slate-800">
          <FileText size={16} className="text-slate-500" />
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
      </div>
    </div>
  );
}