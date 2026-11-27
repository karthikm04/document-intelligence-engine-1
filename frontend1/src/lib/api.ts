import { API_GATEWAY_URL, EXPORT_SERVICE_URL, LABEL_SERVICE_URL } from "./config";
import { ApiError } from "./types";
import type {
  DocumentDetail,
  DocumentSummary,
  Label,
  LabelDetail,
  SearchResult,
  UploadResponse,
} from "./types";

async function handleResponse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = `Request failed with status ${res.status}`;
    try {
      const body = await res.json();
      if (body?.detail) detail = body.detail;
    } catch {
      // response wasn't JSON — keep the generic message
    }
    throw new ApiError(detail, res.status);
  }
  return res.json() as Promise<T>;
}

/** Uploads a file to the API Gateway, which registers it in Postgres
 * and publishes it to Kafka for the processing pipeline to pick up. */
export async function uploadDocument(file: File): Promise<UploadResponse> {
  const formData = new FormData();
  formData.append("file", file);

  let res: Response;
  try {
    res = await fetch(`${API_GATEWAY_URL}/documents`, {
      method: "POST",
      body: formData,
    });
  } catch (err) {
    throw new ApiError(
      `Could not reach the API Gateway at ${API_GATEWAY_URL}. Is docker compose running?`
    );
  }

  return handleResponse<UploadResponse>(res);
}

/** Lists documents, most recently uploaded first. */
export async function listDocuments(): Promise<DocumentSummary[]> {
  let res: Response;
  try {
    res = await fetch(`${API_GATEWAY_URL}/documents`);
  } catch (err) {
    throw new ApiError(
      `Could not reach the API Gateway at ${API_GATEWAY_URL}. Is docker compose running?`
    );
  }
  return handleResponse<DocumentSummary[]>(res);
}

/** Fetches one document's current status plus its full pipeline
 * event history (written by workflow-engine as Kafka events land). */
export async function getDocument(id: string): Promise<DocumentDetail> {
  let res: Response;
  try {
    res = await fetch(`${API_GATEWAY_URL}/documents/${id}`);
  } catch (err) {
    throw new ApiError(
      `Could not reach the API Gateway at ${API_GATEWAY_URL}. Is docker compose running?`
    );
  }
  return handleResponse<DocumentDetail>(res);
}

/** Builds a direct download URL for the export-service. Not a fetch —
 * these are used as plain <a href> links so the browser handles the
 * file download itself. */
export function getExportUrl(
  documentId: string,
  format: "docx" | "pptx" | "pdf"
): string {
  return `${EXPORT_SERVICE_URL}/export/${documentId}/${format}`;
}

/** Semantic search over processed document chunks. Embeds `query`
 * with the same model used to embed the chunks, then asks Qdrant
 * (via the API Gateway) for the closest matches by meaning. */
export async function searchChunks(query: string): Promise<SearchResult[]> {
  let res: Response;
  try {
    res = await fetch(`${API_GATEWAY_URL}/search?q=${encodeURIComponent(query)}`);
  } catch (err) {
    // A browser reports BOTH "gateway is down" and "gateway crashed
    // mid-request" as the same generic network failure, so say both.
    throw new ApiError(
      `No response from the API Gateway at ${API_GATEWAY_URL}. Either docker compose isn't running, ` +
        `or the gateway errored while searching — run "docker compose logs api-gateway --tail 50" to see which.`
    );
  }
  return handleResponse<SearchResult[]>(res);
}

// ---------------------------------------------------------------
// Shipping labels (label-service, port 8002)
// ---------------------------------------------------------------

function labelServiceUnreachable(): ApiError {
  return new ApiError(
    `Could not reach the label service at ${LABEL_SERVICE_URL}. Is the label-service container running?`
  );
}

/** Uploads one or more label files (PDF/PNG/JPG). The service takes one
 * file per request, so they are sent one after another; each file can
 * produce several label records (one per distinct tracking number). */
export async function uploadLabels(files: File[]): Promise<Label[]> {
  const created: Label[] = [];
  for (const file of files) {
    const formData = new FormData();
    formData.append("file", file);

    let res: Response;
    try {
      res = await fetch(`${LABEL_SERVICE_URL}/labels`, { method: "POST", body: formData });
    } catch {
      throw labelServiceUnreachable();
    }
    try {
      created.push(...(await handleResponse<Label[]>(res)));
    } catch (err) {
      if (err instanceof ApiError) {
        throw new ApiError(`${file.name}: ${err.message}`, err.status);
      }
      throw err;
    }
  }
  return created;
}

/** Lists stored labels, newest first, optionally filtered by `q`
 * (matches tracking #, carrier, sender, recipient, filename). */
export async function listLabels(q?: string): Promise<Label[]> {
  const url = new URL(`${LABEL_SERVICE_URL}/labels`);
  if (q) url.searchParams.set("q", q);

  let res: Response;
  try {
    res = await fetch(url.toString());
  } catch {
    throw labelServiceUnreachable();
  }
  return handleResponse<Label[]>(res);
}

/** Direct link to the original uploaded label file. */
export function getLabelFileUrl(labelId: string): string {
  return `${LABEL_SERVICE_URL}/labels/${labelId}/file`;
}

/** Fetches one label with its full open-schema record (`details`). */
export async function getLabel(labelId: string): Promise<LabelDetail> {
  let res: Response;
  try {
    res = await fetch(`${LABEL_SERVICE_URL}/labels/${labelId}`);
  } catch {
    throw labelServiceUnreachable();
  }
  return handleResponse<LabelDetail>(res);
}

/** Deletes a label record (and its stored file once no other record uses it). */
export async function deleteLabel(labelId: string): Promise<void> {
  let res: Response;
  try {
    res = await fetch(`${LABEL_SERVICE_URL}/labels/${labelId}`, { method: "DELETE" });
  } catch {
    throw labelServiceUnreachable();
  }
  await handleResponse<unknown>(res);
}

// ---------------------------------------------------------------
// Delete a pipeline document
// ---------------------------------------------------------------
const HIDDEN_KEY = "docpipeline.hiddenDocuments";

/** Ids the user removed from the list in this browser. */
export function getHiddenDocumentIds(): string[] {
  try {
    return JSON.parse(localStorage.getItem(HIDDEN_KEY) ?? "[]") as string[];
  } catch {
    return [];
  }
}

function hideDocumentLocally(id: string) {
  try {
    localStorage.setItem(HIDDEN_KEY, JSON.stringify([...new Set([...getHiddenDocumentIds(), id])]));
  } catch {
    /* storage unavailable -- nothing to do */
  }
}

/** Removes a document from the list. Asks the API Gateway to delete it
 * (DELETE /documents/{id}). The gateway does not expose that endpoint
 * yet, so if it answers 404/405 the document is removed from this
 * browser's list instead (the stored data on the server is untouched). */
export async function deleteDocument(id: string): Promise<void> {
  let res: Response;
  try {
    res = await fetch(`${API_GATEWAY_URL}/documents/${id}`, { method: "DELETE" });
  } catch {
    throw new ApiError(`Could not reach the API Gateway at ${API_GATEWAY_URL}.`);
  }
  if (res.ok || res.status === 404 || res.status === 405) {
    if (!res.ok) hideDocumentLocally(id);
    return;
  }
  await handleResponse<unknown>(res);
}
