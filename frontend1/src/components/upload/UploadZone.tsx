import { useCallback, useRef, useState } from "react";
import { UploadCloud, AlertCircle, Loader2 } from "lucide-react";
import { useUpload } from "../../hooks/useUpload";
import type { UploadResponse } from "../../lib/types";
import { SUPPORTED_FILE_TYPES } from "../../lib/config";

interface UploadZoneProps {
  onUploaded: (doc: UploadResponse) => void;
}

export function UploadZone({ onUploaded }: UploadZoneProps) {
  const { upload, isUploading, error, clearError } = useUpload(onUploaded);
  const [isDragOver, setIsDragOver] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const handleFile = useCallback(
    (file: File | undefined) => {
      if (!file) return;
      upload(file);
    },
    [upload]
  );

  return (
    <div>
      <div
        onClick={() => inputRef.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          setIsDragOver(true);
        }}
        onDragLeave={() => setIsDragOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setIsDragOver(false);
          handleFile(e.dataTransfer.files[0]);
        }}
        className={`flex cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed px-6 py-12 text-center transition-colors ${
          isDragOver
            ? "border-blue-400 bg-blue-50 dark:bg-blue-950/20"
            : "border-slate-300 bg-slate-50/60 hover:border-blue-400 hover:bg-blue-50/40 dark:border-slate-700 dark:bg-transparent dark:hover:border-blue-600"
        }`}
      >
        <input
          ref={inputRef}
          type="file"
          accept={SUPPORTED_FILE_TYPES.join(",")}
          className="hidden"
          onChange={(e) => handleFile(e.target.files?.[0])}
        />
        {isUploading ? (
          <>
            <Loader2 size={28} className="animate-spin text-blue-500" />
            <p className="text-sm text-slate-500">Uploading…</p>
          </>
        ) : (
          <>
            <UploadCloud size={28} className="text-slate-400" />
            <p className="text-sm font-medium text-slate-700 dark:text-slate-200">
              Click to choose a PDF, or drag and drop it here
            </p>
            <p className="text-xs text-slate-400">PDF only — that's what the pipeline processes today</p>
          </>
        )}
      </div>

      {error && (
        <div className="mt-3 flex items-start gap-2 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950/30 dark:text-red-400">
          <AlertCircle size={16} className="mt-0.5 shrink-0" />
          <div className="flex-1">{error}</div>
          <button onClick={clearError} className="text-red-400 hover:text-red-600">
            ×
          </button>
        </div>
      )}
    </div>
  );
}
