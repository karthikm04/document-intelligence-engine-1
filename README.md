# Document Pipeline (Docling-based)

A microservice document ingestion pipeline: upload → classify → extract
(Docling) → chunk → embed → search. Designed to run locally with
Docker Compose within a ~15GB RAM budget.

## Architecture

| Service | RAM | Role |
|---|---|---|
| API Gateway (FastAPI) | 200MB | Accepts uploads, publishes `document.uploaded` |
| Classifier | 100MB | Tags each doc with a coarse class |
| **Docling Service** | 5GB | Extraction — replaces Tika + pdfplumber + Tesseract OCR in one pass |
| Chunk Service | 200MB | Splits extracted text into overlapping chunks |
| Embedding Service | 1GB | Embeds chunks and upserts them into Qdrant |
| Workflow Engine | 100MB | Tracks per-document pipeline status in Postgres |
| Export Service | 300MB | Turns processed docs into downloadable .docx / .pptx (and serves the original PDF) |
| Label Service (port 8002) | 2GB cap | Standalone: extracts tracking #, carrier, weight, sender/recipient etc. from shipping-label PDFs/images (barcode + OCR); independent of the pipeline above |
| Kafka (+ZooKeeper) | 1GB | Event bus between services |
| PostgreSQL | 200MB | Document + workflow state |
| Qdrant | 500MB | Vector store for chunk embeddings |
| Redis | 100MB | Reserved for caching / rate limiting |
| **Total** | **~8.5GB** | |

Event flow:

```
api-gateway --document.uploaded--> classifier
classifier  --document.classified--> docling-service
docling-service --document.extracted--> chunk-service
chunk-service --chunk.created--> embedding-service
                              \--> qdrant (vectors)
workflow-engine listens to every topic above and writes status to postgres
```

## Prerequisites

- Docker Desktop (with Compose v2) — this is the easiest path, since
  every service (including Docling) already runs inside Linux
  containers with build tooling pre-installed. **You do not need to
  install the Microsoft C++ Build Tools if you run via Docker.**
- If instead you want to run `docling-service` **outside** Docker
  directly on Windows, you'll hit a C++ compiler error from one of
  Docling's dependencies. Fix:
  1. Go to `visualstudio.microsoft.com/visual-cpp-build-tools/`
  2. Download **Build Tools for Visual Studio 2022**
  3. During install, check **"Desktop development with C++"**
  4. Install (~2GB download, 10–15 min)
- VS Code with the Docker + Python extensions (see
  `.vscode/extensions.json` — VS Code will prompt you to install these).

## Running it

```bash
cp .env.example .env
docker compose up --build
```

This builds and starts all 10 services. First boot will take a while:
Kafka needs to elect itself, and `docling-service` /
`embedding-service` download model weights on first run.

Or in VS Code: **Terminal → Run Task → "docker-compose: up"**
(defined in `.vscode/tasks.json`).

Once it's up:

- API Gateway: http://localhost:8000/health
- Qdrant dashboard: http://localhost:6333/dashboard
- Postgres: `localhost:5432` (user/pass `docpipeline` / `docpipeline`)

Upload a document:

```bash
curl -F "file=@/path/to/some.pdf" http://localhost:8000/documents
```

Watch it move through the pipeline:

```bash
docker compose logs -f classifier docling-service chunk-service embedding-service workflow-engine
```

## Exporting a processed document to Word / PowerPoint

Once a document has fully gone through `docling-service` (check its logs
for `Extracted N chars / N pages for <id>`), you can pull down an
editable Word doc or a visually-faithful PowerPoint of it — no
re-extraction needed, both are built from the same Docling run:

```bash
# Structured, editable Word doc (headings, tables, lists — not pixel-exact)
curl -o output.docx http://localhost:8001/export/<document_id>/docx

# One slide per page, each a full-page image (visually exact, not editable text)
curl -o output.pptx http://localhost:8001/export/<document_id>/pptx
```

There's no single format that's both pixel-perfect *and* editable from
a PDF — `.docx` preserves structure/content, `.pptx` preserves visual
layout. Pick whichever matches what you need.

## Project layout

```
.
├── docker-compose.yml
├── .env.example
├── infra/
│   └── postgres/init.sql        # documents / chunks / workflow_events tables
└── services/
    ├── api-gateway/              # FastAPI upload endpoint
    ├── classifier/                # Kafka consumer → producer
    ├── docling-service/           # Docling extraction (the 5GB service)
    ├── chunk-service/             # text chunking
    ├── embedding-service/         # sentence-transformers + Qdrant upsert
    ├── workflow-engine/           # writes pipeline state to Postgres
    └── export-service/            # builds .docx / .pptx from processed docs
```

Each service folder is self-contained: `Dockerfile`, `requirements.txt`,
and an `app/main.py` entrypoint. They're intentionally stub-simple
(heuristic classifier, fixed-size chunking, MiniLM embeddings) so you
can run the whole thing end-to-end immediately and then swap in real
logic piece by piece.

## Frontend

A real React + TypeScript + Vite + Tailwind frontend lives in
`frontend/` — upload, real pipeline status tracking, and docx/pptx
downloads, all wired to actual backend endpoints (no mock data). It's
not containerized; run it separately:

```bash
cd frontend
npm install
cp .env.example .env
npm run dev
```

Opens on http://localhost:5173, talking to the API Gateway (8000) and
Export Service (8001). See `frontend/README.md` for what's covered
and what's intentionally not built yet (document viewer, search UI,
IR view — those need backend endpoints that don't exist yet).

## Next steps / TODOs left in the code

- `api-gateway`: `GET /documents/{id}` currently returns a stub —
  wire it up to query `documents` / `workflow_events` in Postgres.
- `classifier`: swap the filename heuristic for a real model.
- `docling-service`: tune Docling's `DocumentConverter` options
  (e.g. OCR engine, table mode) for your document types. It's
  currently pinned to **RapidOCR** (ONNXRuntime backend, no
  PaddlePaddle required) instead of the heavier EasyOCR — this keeps
  the service inside its 5GB RAM budget. If you need PaddlePaddle's
  OCR models specifically, RapidOCR also supports a Paddle inference
  backend, but the default ONNXRuntime backend is sufficient for most
  local setups.
- Add an `/search` endpoint (in `api-gateway` or a new service) that
  embeds a query and searches Qdrant.
