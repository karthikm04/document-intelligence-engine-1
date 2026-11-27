// All backend URLs and tunables come from env vars — never hardcoded
// in components. Configure these in .env (see .env.example).

export const API_GATEWAY_URL: string =
  import.meta.env.VITE_API_URL ?? "http://localhost:8000";

export const EXPORT_SERVICE_URL: string =
  import.meta.env.VITE_EXPORT_URL ?? "http://localhost:8001";

// label-service is a standalone service (own port, own table), reached
// directly like export-service -- not proxied through the gateway.
export const LABEL_SERVICE_URL: string =
  import.meta.env.VITE_LABEL_URL ?? "http://localhost:8002";

// forms-service is its own service (own port, own table). It handles commercial
// invoices / customs forms and is reached directly, like label-service.
export const FORMS_SERVICE_URL: string =
  import.meta.env.VITE_FORMS_URL ?? "http://localhost:8003";

export const POLLING_INTERVAL_MS: number = Number(
  import.meta.env.VITE_POLLING_INTERVAL ?? 2500
);

export const MAX_UPLOAD_SIZE_BYTES: number = Number(
  import.meta.env.VITE_MAX_UPLOAD_SIZE ?? 50 * 1024 * 1024 // 50MB default
);

// Only PDF is actually processed by the backend today (docling-service's
// pipeline is PDF-specific, and export-service's PyMuPDF pass assumes a
// PDF). Listed here as a single source of truth rather than scattered
// checks in components.
export const SUPPORTED_FILE_TYPES: string[] = ["application/pdf"];
