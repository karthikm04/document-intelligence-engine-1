import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Loader2,
  Package,
  Search as SearchIcon,
  Trash2,
  UploadCloud,
} from "lucide-react";
import type { Label } from "../../lib/types";
import { deleteLabel, listLabels, uploadLabels } from "../../lib/api";
import { LabelDetailModal } from "./LabelDetailModal";

const CARRIER_BADGE_CLASSES: Record<string, string> = {
  USPS: "bg-blue-50 text-blue-700 dark:bg-blue-950/40 dark:text-blue-300",
  FedEx: "bg-purple-50 text-purple-700 dark:bg-purple-950/40 dark:text-purple-300",
  UPS: "bg-amber-50 text-amber-700 dark:bg-amber-950/40 dark:text-amber-300",
  DHL: "bg-yellow-50 text-yellow-700 dark:bg-yellow-950/40 dark:text-yellow-300",
  Unknown: "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300",
};

function CarrierBadge({ label }: { label: Label }) {
  const text =
    label.carrier === "Unknown" && label.detected_name
      ? label.detected_name
      : label.carrier;
  // "DHL eCommerce" etc. should still get the DHL colour.
  const key = Object.keys(CARRIER_BADGE_CLASSES).find((k) =>
    (label.carrier ?? "").toLowerCase().startsWith(k.toLowerCase())
  );
  const classes = CARRIER_BADGE_CLASSES[key ?? "Unknown"];
  return (
    <span className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${classes}`}>
      {text}
    </span>
  );
}

export function LabelsPanel() {
  const [labels, setLabels] = useState<Label[]>([]);
  const [query, setQuery] = useState("");
  const [isLoading, setIsLoading] = useState(true);
  const [isUploading, setIsUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<Label | null>(null);
  const [isDragOver, setIsDragOver] = useState(false);

  const refresh = useCallback(async (q?: string) => {
    setIsLoading(true);
    setError(null);
    try {
      const results = await listLabels(q || undefined);
      setLabels(results);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load labels");
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    const handle = window.setTimeout(() => refresh(query), 300);
    return () => window.clearTimeout(handle);
  }, [query, refresh]);

  const handleFiles = useCallback(
    async (fileList: FileList | null) => {
      if (!fileList || fileList.length === 0) return;
      setIsUploading(true);
      setError(null);
      try {
        await uploadLabels(Array.from(fileList));
        await refresh(query);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Upload failed");
      } finally {
        setIsUploading(false);
      }
    },
    [query, refresh]
  );

  const removeLabel = async (label: Label) => {
    if (!window.confirm(`Delete "${label.filename}"?`)) return;
    try {
      await deleteLabel(label.id);
      await refresh(query);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Delete failed");
    }
  };

  return (
    <div>
      <label
        onDragOver={(e) => {
          e.preventDefault();
          setIsDragOver(true);
        }}
        onDragLeave={() => setIsDragOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setIsDragOver(false);
          handleFiles(e.dataTransfer.files);
        }}
        className={`flex cursor-pointer flex-col items-center justify-center gap-1.5 rounded-lg border-2 border-dashed px-4 py-6 text-center transition-colors ${
          isDragOver
            ? "border-blue-400 bg-blue-50/50 dark:bg-blue-950/20"
            : "border-slate-200 hover:border-blue-300 dark:border-slate-700"
        }`}
      >
        <input
          type="file"
          multiple
          accept=".pdf,.png,.jpg,.jpeg"
          className="hidden"
          onChange={(e) => handleFiles(e.target.files)}
        />
        {isUploading ? (
          <Loader2 size={20} className="animate-spin text-blue-500" />
        ) : (
          <UploadCloud size={20} className="text-slate-400" />
        )}
        <p className="text-sm text-slate-500 dark:text-slate-400">
          {isUploading
            ? "Uploading & extracting…"
            : "Drop shipping labels here, or click to browse"}
        </p>
        <p className="text-xs text-slate-400">PDF, PNG, or JPG — any carrier</p>
      </label>

      <div className="relative mt-4">
        <SearchIcon
          size={16}
          className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-400"
        />
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search by tracking #, carrier, sender, recipient…"
          className="w-full rounded-lg border border-slate-200 bg-white py-2 pl-9 pr-3 text-sm text-slate-800 outline-none focus:border-blue-400 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
        />
      </div>

      {error && (
        <div className="mt-3 flex items-start gap-2 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950/30 dark:text-red-400">
          <AlertTriangle size={16} className="mt-0.5 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {isLoading && !isUploading && (
        <div className="mt-3 flex items-center gap-2 text-sm text-slate-400">
          <Loader2 size={14} className="animate-spin" /> Loading…
        </div>
      )}

      {!isLoading && labels.length === 0 && !error && (
        <p className="mt-3 text-sm text-slate-400">
          No labels yet — upload one above to get started.
        </p>
      )}

      {labels.length > 0 && (
        <div className="mt-3 space-y-2">
          {labels.map((label) => (
            <div
              key={label.id}
              className="flex items-stretch gap-2 rounded-lg border border-slate-200 bg-white transition-colors hover:border-blue-300 hover:bg-blue-50/40 dark:border-slate-800 dark:bg-transparent dark:hover:border-blue-700 dark:hover:bg-blue-950/20"
            >
              <button
                type="button"
                onClick={() => setSelected(label)}
                className="min-w-0 flex-1 px-3 py-2.5 text-left"
              >
                <div className="mb-1 flex items-center justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-1.5 text-xs font-medium text-slate-600 dark:text-slate-300">
                    <Package size={12} className="shrink-0 text-slate-400" />
                    <span className="truncate">{label.filename}</span>
                  </div>
                  <CarrierBadge label={label} />
                </div>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  {label.tracking_number ? `#${label.tracking_number}` : "No tracking number found"}
                  {label.recipient_name ? ` · to ${label.recipient_name}` : ""}
                </p>
              </button>
              <button
                type="button"
                onClick={() => removeLabel(label)}
                title="Delete label"
                aria-label={`Delete ${label.filename}`}
                className="m-2 flex shrink-0 items-center gap-1 self-center rounded-md border border-red-200 px-2 py-1 text-xs font-medium text-red-600 hover:bg-red-50 dark:border-red-900/60 dark:text-red-400 dark:hover:bg-red-950/30"
              >
                <Trash2 size={12} /> Delete
              </button>
            </div>
          ))}
        </div>
      )}

      {selected && (
        <LabelDetailModal
          label={selected}
          onClose={() => setSelected(null)}
          onDeleted={() => refresh(query)}
        />
      )}
    </div>
  );
}
