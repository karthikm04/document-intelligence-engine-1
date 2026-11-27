"""
API Gateway
-----------
Entry point for the document pipeline. Accepts uploads, writes a row to
Postgres, and publishes a "document.uploaded" event to Kafka for the
classifier service to pick up. Also exposes real document listing and
status (backed by Postgres, written to by workflow-engine).
"""
import json
import os
import threading
import uuid
from datetime import datetime, timezone

import logging
import urllib.request
import psycopg2
import psycopg2.extras
from fastapi import BackgroundTasks, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("api-gateway")
app = FastAPI(title="Doc Pipeline API Gateway", version="0.3.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

KAFKA_BROKER = os.getenv("KAFKA_BROKER", "kafka:9092")
UPLOAD_TOPIC = "document.uploaded"

PG_HOST = os.getenv("POSTGRES_HOST", "postgres")
PG_PORT = os.getenv("POSTGRES_PORT", "5432")
PG_DB = os.getenv("POSTGRES_DB", "docpipeline")
PG_USER = os.getenv("POSTGRES_USER", "docpipeline")
PG_PASSWORD = os.getenv("POSTGRES_PASSWORD", "docpipeline")

QDRANT_HOST = os.getenv("QDRANT_HOST", "qdrant")
QDRANT_PORT = int(os.getenv("QDRANT_PORT", "6333"))
QDRANT_COLLECTION = os.getenv("QDRANT_COLLECTION", "document_chunks")
EXPORT_SERVICE_URL = os.getenv("EXPORT_SERVICE_URL", "http://export-service:8001")
EMBEDDING_MODEL_NAME = os.getenv("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")

_producer = None
_embedding_model = None
_qdrant_client = None


def get_producer():
    """Lazily create the Kafka producer so the app can start even if
    Kafka isn't reachable yet at import time."""
    global _producer
    if _producer is None:
        from kafka import KafkaProducer

        _producer = KafkaProducer(
            bootstrap_servers=KAFKA_BROKER,
            value_serializer=lambda v: json.dumps(v).encode("utf-8"),
        )
    return _producer


def get_embedding_model():
    """Lazily loads the SAME embedding model embedding-service uses,
    so a search query lands in the same vector space as the stored
    chunks. Loaded on first search request, not at startup, so the
    gateway boots instantly."""
    global _embedding_model
    if _embedding_model is None:
        from sentence_transformers import SentenceTransformer

        _embedding_model = SentenceTransformer(EMBEDDING_MODEL_NAME)
    return _embedding_model


def get_qdrant_client():
    global _qdrant_client
    if _qdrant_client is None:
        from qdrant_client import QdrantClient

        _qdrant_client = QdrantClient(host=QDRANT_HOST, port=QDRANT_PORT)
    return _qdrant_client

def _prewarm_export_analysis(document_id: str):
    """Fires a request to export-service's /analyze endpoint right
    after upload, so the OCR/table/diagram analysis pass runs in the
    background while the document is still going through the Kafka
    pipeline -- instead of only starting the moment someone clicks
    DOCX/PPTX. export-service caches this analysis in memory, so by
    the time a download is actually requested, it's often already
    warm and the download returns almost immediately instead of
    paying the full OCR cost on click.

    Best-effort only: uses stdlib urllib (no new dependency, avoids
    repeating the earlier torch/CUDA build pain) and a generous
    timeout, since a slow/failed pre-warm should never block or break
    the upload response the user is actually waiting on."""
    url = f"{EXPORT_SERVICE_URL}/analyze/{document_id}"
    try:
        req = urllib.request.Request(url, method="GET")
        urllib.request.urlopen(req, timeout=600)
        log.info("Pre-warmed export analysis for %s", document_id)
    except Exception as exc:  # noqa: BLE001
        log.warning("Export pre-warm failed for %s (non-fatal): %s", document_id, exc)



def get_connection():
    return psycopg2.connect(
        host=PG_HOST, port=PG_PORT, dbname=PG_DB, user=PG_USER, password=PG_PASSWORD
    )


class DocumentResponse(BaseModel):
    id: str
    filename: str
    status: str


class SearchResult(BaseModel):
    chunk_id: str
    document_id: str
    filename: str | None = None
    doc_class: str | None = None
    chunk_index: int | None = None
    text: str
    score: float


def _preload_embedding_model():
    """Loads the embedding model in a background thread at startup so
    the FIRST search doesn't pay the model-load cost (and so a model
    download/load failure shows up in `docker compose logs api-gateway`
    right away instead of surfacing on someone's first search).
    Non-fatal: search still lazy-loads it if this didn't finish."""
    try:
        get_embedding_model()
        log.info("Embedding model preloaded")
    except Exception as exc:  # noqa: BLE001
        log.warning("Embedding model preload failed (search will retry lazily): %s", exc)


@app.on_event("startup")
def on_startup():
    threading.Thread(target=_preload_embedding_model, daemon=True).start()


@app.get("/health")
def health():
    return {"status": "ok", "service": "api-gateway"}


@app.post("/documents", response_model=DocumentResponse)
async def upload_document(background_tasks: BackgroundTasks, file: UploadFile = File(...)):
    if not file.filename:
        raise HTTPException(status_code=400, detail="filename is required")

    doc_id = str(uuid.uuid4())
    contents = await file.read()

    os.makedirs("/data/uploads", exist_ok=True)
    with open(f"/data/uploads/{doc_id}", "wb") as f:
        f.write(contents)

    try:
        conn = get_connection()
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO documents (id, filename, content_type, status)
                VALUES (%s, %s, %s, 'uploaded')
                """,
                (doc_id, file.filename, file.content_type),
            )
        conn.commit()
        conn.close()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"database unavailable: {exc}") from exc

    event = {
        "document_id": doc_id,
        "filename": file.filename,
        "content_type": file.content_type,
        "uploaded_at": datetime.now(timezone.utc).isoformat(),
    }

    try:
        producer = get_producer()
        producer.send(UPLOAD_TOPIC, event)
        producer.flush()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"kafka unavailable: {exc}") from exc

    # Kick off export-service analysis in the background now, rather
    # than waiting for someone to click DOCX/PPTX later -- see
    # _prewarm_export_analysis for why. Runs after the response is
    # sent, so it adds zero latency to the upload itself.
    background_tasks.add_task(_prewarm_export_analysis, doc_id)

    return DocumentResponse(id=doc_id, filename=file.filename, status="uploaded")

@app.get("/documents")
def list_documents():
    conn = get_connection()
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            """
            SELECT id, filename, content_type, status, doc_class, created_at, updated_at
            FROM documents
            ORDER BY created_at DESC
            LIMIT 100
            """
        )
        rows = cur.fetchall()
    conn.close()
    return [dict(row) for row in rows]


@app.get("/documents/{document_id}")
def get_document(document_id: str):
    conn = get_connection()
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            """
            SELECT id, filename, content_type, status, doc_class, created_at, updated_at
            FROM documents WHERE id = %s
            """,
            (document_id,),
        )
        doc = cur.fetchone()

        if doc is None:
            conn.close()
            raise HTTPException(status_code=404, detail="document not found")

        cur.execute(
            """
            SELECT stage, status, detail, created_at
            FROM workflow_events
            WHERE document_id = %s
            ORDER BY created_at ASC
            """,
            (document_id,),
        )
        events = cur.fetchall()
    conn.close()

    result = dict(doc)
    result["events"] = [dict(e) for e in events]
    return result


@app.get("/search", response_model=list[SearchResult])
def search_chunks(
    q: str = Query(..., min_length=1, description="Search text"),
    limit: int = Query(10, ge=1, le=50),
):
    """Embeds the query with the same model embedding-service used on
    the chunks, then asks Qdrant for the closest matches by meaning
    (cosine similarity) — not a keyword/text search."""
    # Every failure path below raises HTTPException on purpose. An
    # UNHANDLED exception becomes a bare 500 that skips CORS
    # middleware, so the browser can't read it and the frontend only
    # ever sees a generic "could not reach the API Gateway" -- hiding
    # the real cause. HTTPException keeps the CORS headers, so the real
    # message ("qdrant unavailable", "embedding model unavailable", ...)
    # actually reaches the search box.
    try:
        model = get_embedding_model()
        query_vector = model.encode(q).tolist()
    except Exception as exc:  # noqa: BLE001
        log.exception("Embedding model failed during search")
        raise HTTPException(status_code=503, detail=f"embedding model unavailable: {exc}") from exc

    client = get_qdrant_client()
    try:
        hits = client.search(
            collection_name=QDRANT_COLLECTION,
            query_vector=query_vector,
            limit=limit,
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"qdrant unavailable: {exc}") from exc

    # Look up filenames for the matched documents in one query rather
    # than one round-trip per hit.
    #
    # FIX: documents.id is a uuid column in Postgres, but Qdrant's
    # payload hands these back as plain strings -- psycopg2 sends a
    # Python list of str as a text[] array, and Postgres refuses to
    # compare uuid = text without an explicit cast (rightly so, since
    # it won't silently guess). "%s::uuid[]" casts the incoming array
    # to uuid[] so the comparison is uuid = uuid. Also drop any None
    # (a hit whose payload is missing document_id) before it reaches
    # the query -- a NULL in the cast array is harmless, but there's
    # no reason to send it.
    doc_ids = list({hit.payload.get("document_id") for hit in hits if hit.payload} - {None})
    filenames: dict[str, str] = {}
    if doc_ids:
        try:
            conn = get_connection()
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, filename FROM documents WHERE id = ANY(%s::uuid[])",
                    (doc_ids,),
                )
                filenames = {str(row[0]): row[1] for row in cur.fetchall()}
            conn.close()
        except Exception as exc:  # noqa: BLE001
            # Filenames are a nicety -- the chunk text/score are still
            # valid without them, so log it and return results anyway
            # rather than failing the whole search.
            log.warning("Filename lookup failed during search (returning results without names): %s", exc)

    results = []
    for hit in hits:
        payload = hit.payload or {}
        doc_id = payload.get("document_id")
        results.append(
            SearchResult(
                chunk_id=str(hit.id),
                document_id=doc_id or "",  # SearchResult requires a str; a payload missing it must not 500 the whole search
                filename=filenames.get(doc_id),
                doc_class=payload.get("doc_class"),
                chunk_index=payload.get("chunk_index"),
                text=payload.get("text", ""),
                score=hit.score,
            )
        )
    return results