import { useEffect } from "react";
import { X, FileText, ArrowDownToLine } from "lucide-react";
import type { SearchResult } from "../../lib/types";

interface ChunkDetailModalProps {
  result: SearchResult;
  onClose: () => void;
}

/** Briefly rings the matching document row so the user can spot it
 * after the scroll, then removes the ring so it doesn't linger. */
function highlightDocumentRow(documentId: string) {
  const el = document.getElementById(`doc-row-${documentId}`);
  if (!el) return;
  el.scrollIntoView({ behavior: "smooth", block: "center" });
  el.classList.add("ring-2", "ring-blue-400", "ring-offset-2", "rounded-lg");
  window.setTimeout(() => {
    el.classList.remove("ring-2", "ring-blue-400", "ring-offset-2", "rounded-lg");
  }, 1800);
}

export function ChunkDetailModal({ result, onClose }: ChunkDetailModalProps) {
  // Close on Escape so it behaves like other modals.
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 px-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-lg rounded-xl bg-white p-5 shadow-xl dark:bg-slate-900"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-3 flex items-start justify-between gap-3">
          <div className="flex min-w-0 items-center gap-2">
            <FileText size={16} className="shrink-0 text-slate-400" />
            <div className="min-w-0">
              <p className="truncate text-sm font-medium text-slate-800 dark:text-slate-100">
                {result.filename ?? result.document_id}
              </p>
              <p className="text-xs text-slate-400">
                {result.chunk_index !== null ? `Chunk ${result.chunk_index}` : "Chunk"}
                {result.doc_class ? ` · ${result.doc_class}` : ""}
                {` · ${Math.round(result.score * 100)}% match`}
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="shrink-0 rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600 dark:hover:bg-slate-800"
            aria-label="Close"
          >
            <X size={16} />
          </button>
        </div>

        <p className="max-h-64 overflow-y-auto whitespace-pre-wrap text-sm text-slate-700 dark:text-slate-300">
          {result.text}
        </p>

        <div className="mt-4 flex justify-end">
          <button
            onClick={() => {
              onClose();
              // Let the modal unmount first so the scroll target is
              // definitely visible in the layout before scrolling.
              window.setTimeout(() => highlightDocumentRow(result.document_id), 50);
            }}
            className="flex items-center gap-1.5 rounded-md bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-700"
          >
            <ArrowDownToLine size={12} /> View in document list
          </button>
        </div>
      </div>
    </div>
  );
}