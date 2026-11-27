import { useCallback, useEffect, useRef, useState } from "react";
import { getHiddenDocumentIds, listDocuments } from "../lib/api";
import { ApiError, type DocumentSummary } from "../lib/types";
import { POLLING_INTERVAL_MS } from "../lib/config";

interface UseDocumentsResult {
  documents: DocumentSummary[];
  isLoading: boolean;
  error: string | null;
  refresh: () => void;
}

/** Lists documents and refreshes on an interval so status changes
 * (uploaded -> classified -> extracted -> chunked) show up without a
 * manual reload. Polling is a deliberate simplification for now —
 * the backend doesn't expose a push/websocket channel. */
export function useDocuments(): UseDocumentsResult {
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const intervalRef = useRef<number | null>(null);

  const fetchDocuments = useCallback(async () => {
    try {
      const result = await listDocuments();
      const hidden = new Set(getHiddenDocumentIds());
      setDocuments(result.filter((d) => !hidden.has(d.id)));
      setError(null);
    } catch (err) {
      const message = err instanceof ApiError ? err.message : "Failed to load documents.";
      setError(message);
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchDocuments();
    intervalRef.current = window.setInterval(fetchDocuments, POLLING_INTERVAL_MS);
    return () => {
      if (intervalRef.current !== null) window.clearInterval(intervalRef.current);
    };
  }, [fetchDocuments]);

  return { documents, isLoading, error, refresh: fetchDocuments };
}
