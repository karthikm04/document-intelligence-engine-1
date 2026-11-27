import { AlertTriangle, FileQuestion, Loader2 } from "lucide-react";
import type { DocumentSummary } from "../../lib/types";
import { DocumentRow } from "./DocumentRow";

interface DocumentListProps {
  documents: DocumentSummary[];
  isLoading: boolean;
  error: string | null;
  onChanged: () => void;
}

export function DocumentList({ documents, isLoading, error, onChanged }: DocumentListProps) {
  if (error) {
    return (
      <div className="flex flex-col items-center gap-2 rounded-xl border border-red-100 bg-red-50 py-10 text-center dark:border-red-900/40 dark:bg-red-950/20">
        <AlertTriangle size={22} className="text-red-400" />
        <p className="text-sm font-medium text-red-600 dark:text-red-400">Couldn't load documents</p>
        <p className="max-w-sm text-xs text-red-400">{error}</p>
      </div>
    );
  }

  if (isLoading && documents.length === 0) {
    return (
      <div className="flex flex-col items-center gap-2 rounded-xl border border-slate-100 py-10 dark:border-slate-800">
        <Loader2 size={22} className="animate-spin text-slate-400" />
        <p className="text-sm text-slate-400">Loading documents…</p>
      </div>
    );
  }

  if (documents.length === 0) {
    return (
      <div className="flex flex-col items-center gap-2 rounded-xl border border-slate-100 py-10 text-center dark:border-slate-800">
        <FileQuestion size={22} className="text-slate-300" />
        <p className="text-sm text-slate-400">No documents yet — upload a PDF to get started.</p>
      </div>
    );
  }

  return (
    <div className="overflow-hidden rounded-xl border border-slate-200 dark:border-slate-800">
      {documents.map((doc) => (
        <DocumentRow key={doc.id} doc={doc} onDeleted={onChanged} />
      ))}
    </div>
  );
}
