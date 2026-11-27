import { useState } from "react";
import { AlertTriangle, FileText, Loader2, Search as SearchIcon } from "lucide-react";
import { useSearch } from "../../hooks/useSearch";
import { ChunkDetailModal } from "./ChunkDetailModal";
import type { SearchResult } from "../../lib/types";

function ScoreBar({ score }: { score: number }) {
  const pct = Math.max(0, Math.min(100, Math.round(score * 100)));
  return (
    <div className="flex items-center gap-1.5">
      <div className="h-1 w-12 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
        <div className="h-full bg-blue-500" style={{ width: `${pct}%` }} />
      </div>
      <span className="text-[10px] text-slate-400">{pct}%</span>
    </div>
  );
}

export function SearchPanel() {
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<SearchResult | null>(null);
  const { results, isSearching, error, hasSearched } = useSearch(query);

  return (
    <div>
      <div className="relative">
        <SearchIcon
          size={16}
          className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-400"
        />
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search across processed documents by meaning…"
          className="w-full rounded-lg border border-slate-200 bg-white py-2 pl-9 pr-3 text-sm text-slate-800 outline-none focus:border-blue-400 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
        />
      </div>

      {isSearching && (
        <div className="mt-3 flex items-center gap-2 text-sm text-slate-400">
          <Loader2 size={14} className="animate-spin" /> Searching…
        </div>
      )}

      {error && (
        <div className="mt-3 flex items-start gap-2 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950/30 dark:text-red-400">
          <AlertTriangle size={16} className="mt-0.5 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {!isSearching && hasSearched && !error && results.length === 0 && (
        <p className="mt-3 text-sm text-slate-400">
          No matching chunks found. Only documents that have finished processing
          (reached "Chunked") are searchable.
        </p>
      )}

      {results.length > 0 && (
        <div className="mt-3 space-y-2">
          {results.map((r) => (
            <button
              key={r.chunk_id}
              type="button"
              onClick={() => setSelected(r)}
              className="w-full rounded-lg border border-slate-100 px-3 py-2.5 text-left transition-colors hover:border-blue-300 hover:bg-blue-50/50 dark:border-slate-800 dark:hover:border-blue-700 dark:hover:bg-blue-950/20"
            >
              <div className="mb-1 flex items-center justify-between gap-2">
                <div className="flex min-w-0 items-center gap-1.5 text-xs font-medium text-slate-600 dark:text-slate-300">
                  <FileText size={12} className="shrink-0 text-slate-400" />
                  <span className="truncate">{r.filename ?? r.document_id}</span>
                  {r.chunk_index !== null && (
                    <span className="shrink-0 text-slate-400">· chunk {r.chunk_index}</span>
                  )}
                </div>
                <ScoreBar score={r.score} />
              </div>
              <p className="line-clamp-3 text-xs text-slate-500 dark:text-slate-400">{r.text}</p>
            </button>
          ))}
        </div>
      )}

      {selected && (
        <ChunkDetailModal result={selected} onClose={() => setSelected(null)} />
      )}
    </div>
  );
}