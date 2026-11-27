import { useCallback, useEffect, useRef, useState } from "react";
import { searchChunks } from "../lib/api";
import { ApiError, type SearchResult } from "../lib/types";

interface UseSearchResult {
  results: SearchResult[];
  isSearching: boolean;
  error: string | null;
  hasSearched: boolean;
}

const DEBOUNCE_MS = 400;

/** Debounced semantic search — waits for the user to pause typing
 * before hitting the backend, rather than firing a request per
 * keystroke. */
export function useSearch(query: string): UseSearchResult {
  const [results, setResults] = useState<SearchResult[]>([]);
  const [isSearching, setIsSearching] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [hasSearched, setHasSearched] = useState(false);
  const debounceRef = useRef<number | null>(null);

  const runSearch = useCallback(async (q: string) => {
    setIsSearching(true);
    setError(null);
    try {
      const result = await searchChunks(q);
      setResults(result);
      setHasSearched(true);
    } catch (err) {
      const message = err instanceof ApiError ? err.message : "Search failed unexpectedly.";
      setError(message);
    } finally {
      setIsSearching(false);
    }
  }, []);

  useEffect(() => {
    if (debounceRef.current !== null) window.clearTimeout(debounceRef.current);

    const trimmed = query.trim();
    if (!trimmed) {
      setResults([]);
      setHasSearched(false);
      setError(null);
      return;
    }

    debounceRef.current = window.setTimeout(() => runSearch(trimmed), DEBOUNCE_MS);
    return () => {
      if (debounceRef.current !== null) window.clearTimeout(debounceRef.current);
    };
  }, [query, runSearch]);

  return { results, isSearching, error, hasSearched };
}
