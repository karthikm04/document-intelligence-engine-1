import { useCallback, useState } from "react";
import { uploadDocument } from "../lib/api";
import { ApiError, type UploadResponse } from "../lib/types";
import { MAX_UPLOAD_SIZE_BYTES, SUPPORTED_FILE_TYPES } from "../lib/config";

interface UseUploadResult {
  upload: (file: File) => Promise<UploadResponse | null>;
  isUploading: boolean;
  error: string | null;
  clearError: () => void;
}

export function useUpload(onSuccess?: (doc: UploadResponse) => void): UseUploadResult {
  const [isUploading, setIsUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const upload = useCallback(
    async (file: File): Promise<UploadResponse | null> => {
      setError(null);

      if (!SUPPORTED_FILE_TYPES.includes(file.type)) {
        setError(
          `Unsupported file type "${file.type || "unknown"}". Only PDF is currently processed by the backend.`
        );
        return null;
      }

      if (file.size > MAX_UPLOAD_SIZE_BYTES) {
        const maxMb = (MAX_UPLOAD_SIZE_BYTES / (1024 * 1024)).toFixed(0);
        setError(`File is too large. Maximum size is ${maxMb}MB.`);
        return null;
      }

      setIsUploading(true);
      try {
        const result = await uploadDocument(file);
        onSuccess?.(result);
        return result;
      } catch (err) {
        const message = err instanceof ApiError ? err.message : "Upload failed unexpectedly.";
        setError(message);
        return null;
      } finally {
        setIsUploading(false);
      }
    },
    [onSuccess]
  );

  return { upload, isUploading, error, clearError: () => setError(null) };
}
