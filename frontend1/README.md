# Document Pipeline — Frontend

A real React + TypeScript + Vite + Tailwind frontend for the document
pipeline backend. Every screen here is wired to an actual API endpoint
— nothing is mocked or faked.

## What this covers (Phase 1)

- **Upload** — drag-and-drop or click-to-browse, PDF only (matching
  what the backend actually processes), with real validation
  (file type, size) and real error states.
- **Document list** — polls `GET /documents` every few seconds and
  shows each document's real status.
- **Pipeline status** — a visual `uploaded → classified → extracted →
  chunked` tracker, driven directly by the `status` field
  `workflow-engine` writes to Postgres. If a stage hasn't happened
  yet, it's shown as pending — never guessed or animated to look
  further along than it is.
- **Downloads** — direct links to `export-service`'s `/export/{id}/docx`
  and `/export/{id}/pptx`, which work immediately after upload (that
  service re-reads the original PDF itself, independent of the Kafka
  pipeline).

## What's deliberately NOT here yet

The original spec asked for a lot more — a page-by-page document
viewer, extracted images/tables browser, a "Universal Document IR"
structure view, semantic search with result navigation, a reports
page, and XLSX/HTML/TXT export. None of that is built because **the
backend doesn't have those endpoints yet** (no `/documents/{id}/text`,
`/images`, `/report`, `/documents/search`, no IR endpoint, no
XLSX/HTML/TXT export). Building UI for those now would mean faking
data, which defeats the point. Add the backend endpoints first, then
this frontend can grow into them.

ESLint also isn't configured — this Vite version didn't scaffold one,
and adding a full flat-config setup was out of scope for this pass.
`tsc --noEmit` and `npm run build` both pass clean, which is what's
verified here.

## Running it

```bash
npm install
cp .env.example .env   # adjust URLs if your backend isn't on localhost
npm run dev
```

Opens on http://localhost:5173. Requires the backend
(`docker compose up` in the project root) to be running — this talks
to `http://localhost:8000` (API Gateway) and `http://localhost:8001`
(Export Service) by default.

## Config

All backend URLs and tunables are environment variables (see
`.env.example`) — never hardcoded in components:

- `VITE_API_URL` — API Gateway base URL
- `VITE_EXPORT_URL` — Export Service base URL
- `VITE_POLLING_INTERVAL` — ms between document-list refreshes
- `VITE_MAX_UPLOAD_SIZE` — max upload size in bytes

## Structure

```
src/
├── components/
│   ├── layout/       # Header
│   ├── upload/        # UploadZone
│   └── documents/      # DocumentList, DocumentRow, PipelineStatus
├── hooks/
│   ├── useUpload.ts
│   └── useDocuments.ts
├── lib/
│   ├── api.ts          # ALL backend calls go through here
│   ├── config.ts        # env-driven config, nothing hardcoded
│   └── types.ts          # types matching real API responses
├── App.tsx
└── main.tsx
```
