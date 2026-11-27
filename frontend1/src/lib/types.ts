// These types mirror the ACTUAL FastAPI response shapes in
// services/api-gateway/app/main.py. Keep them in sync with the
// backend — do not add fields the API doesn't actually return.

export interface UploadResponse {
  id: string;
  filename: string;
  status: string;
}

export interface DocumentSummary {
  id: string;
  filename: string;
  content_type: string | null;
  status: string;
  doc_class: string | null;
  created_at: string;
  updated_at: string;
}

export interface WorkflowEvent {
  stage: string;
  status: string;
  detail: string | null;
  created_at: string;
}

export interface DocumentDetail extends DocumentSummary {
  events: WorkflowEvent[];
}

// Matches services/api-gateway/app/main.py's SearchResult model exactly.
export interface SearchResult {
  chunk_id: string;
  document_id: string;
  filename: string | null;
  doc_class: string | null;
  chunk_index: number | null;
  text: string;
  score: number;
}

// Matches services/label-service/app/main.py's LabelResult model.
export interface Label {
  id: string;
  filename: string;
  carrier: string;
  detected_name: string | null;
  tracking_number: string | null;
  service_type: string | null;
  ship_date: string | null;
  weight: string | null;
  dimensions: string | null;
  sender_name: string | null;
  sender_address: string | null;
  recipient_name: string | null;
  recipient_address: string | null;
  raw_text: string | null;
  created_at: string | null;
  // Added by label-service v2 (present on list and detail responses).
  page?: number | null;
  notes?: string | null;
  text_source?: string | null;
  barcodes?: string | null;
  validation_status?: string | null;
  confidence?: number | null;
}

// GET /labels/{id}: same row plus the open-schema `details` record.
// The modal types `details` itself (LabelDetailModal.tsx), so it is left out here.
export type LabelDetail = Label;

// The pipeline stages workflow-engine actually records, in the order
// they occur. "status" strings the backend uses today. If the
// backend's stage set changes, update this — the UI derives its
// pipeline visualization from this list, not from invented data.
export const PIPELINE_STAGES = [
  "uploaded",
  "classified",
  "extracted",
  "chunked",
] as const;

export type PipelineStage = (typeof PIPELINE_STAGES)[number];

export class ApiError extends Error {
  status?: number;
  constructor(message: string, status?: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}
