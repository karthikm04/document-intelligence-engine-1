"""
Label Service
-------------
Independent of the document pipeline: its own Postgres table and its
own upload volume. Upload a shipping label (PDF / PNG / JPG); one label
record is created per page, with tracking number, carrier, service,
ship date, weight, dimensions and sender / recipient extracted.

  POST   /labels            upload -> list of extracted labels
  GET    /labels?q=         list / search
  GET    /labels/{id}       one label (includes full OCR text)
  GET    /labels/{id}/file  the original uploaded file
  GET    /labels/{id}/json  one label as clean, readable JSON (?download=1, ?include_text=1)
  GET    /export/labels.json  every label as clean JSON (?download=1, ?include_text=1)
  DELETE /labels/{id}
  GET    /health
"""
import logging
import os
import re
import time
import uuid
from datetime import datetime, timezone

import psycopg2
import psycopg2.extras
from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.requests import Request

import json

from .extract import extract_fields
from .pipeline import process_file
from .understand import build_details, merge_details

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("label-service")

app = FastAPI(title="Label Service", version="0.3.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

PG = dict(
    host=os.getenv("POSTGRES_HOST", "postgres"),
    port=os.getenv("POSTGRES_PORT", "5432"),
    dbname=os.getenv("POSTGRES_DB", "docpipeline"),
    user=os.getenv("POSTGRES_USER", "docpipeline"),
    password=os.getenv("POSTGRES_PASSWORD", "docpipeline"),
)
UPLOAD_DIR = os.getenv("LABEL_UPLOAD_DIR", "/data/labels")
MAX_BYTES = int(os.getenv("LABEL_MAX_BYTES", str(20 * 1024 * 1024)))
ALLOWED_EXT = {".pdf", ".png", ".jpg", ".jpeg"}

COLUMNS = [
    ("file_id", "TEXT"), ("filename", "TEXT"), ("content_type", "TEXT"), ("page", "INT DEFAULT 1"),
    ("carrier", "TEXT"), ("detected_name", "TEXT"), ("service_type", "TEXT"), ("tracking_number", "TEXT"),
    ("ship_date", "TEXT"), ("weight", "TEXT"), ("dimensions", "TEXT"),
    ("sender_name", "TEXT"), ("sender_address", "TEXT"), ("recipient_name", "TEXT"), ("recipient_address", "TEXT"),
    ("barcodes", "TEXT"), ("text_source", "TEXT"), ("notes", "TEXT"), ("raw_text", "TEXT"),
    # open-schema layer (added in v0.2): the full record as JSON, plus two summary columns for list views
    ("details", "TEXT"), ("validation_status", "TEXT"), ("confidence", "REAL"),
]
PUBLIC_COLS = "id, " + ", ".join(c for c, _ in COLUMNS if c not in ("raw_text", "file_id", "details")) + ", created_at"


PAGE_MARK = "\n\n=== page {n} ===\n\n"


def _addr_text(p: dict) -> str | None:
    """One-line address from the structured party (for the simple list/summary columns)."""
    city_line = " ".join(x for x in [p.get("city") and f"{p['city']},", p.get("state"), p.get("postal_code")] if x)
    parts = [p.get("company") if p.get("name") else None, p.get("address"), city_line.rstrip(","), p.get("country")]
    return ", ".join(x for x in parts if x) or None


def _weight_text(w) -> str | None:
    if not w:
        return None
    if w.get("value") is not None:
        return f"{w['value']:g} {w.get('unit') or ''}".strip() + ("" if w.get("unit") else " (unit not printed)")
    return w.get("raw")


def analyse_page(pg: dict, filename: str | None = None) -> dict:
    """One page -> {'flat': simple columns, 'details': open-schema record}."""
    flat = extract_fields(pg["text"], pg["barcodes"])
    info = pg.get("barcode_info") or [{"value": b, "format": None} for b in pg["barcodes"]]
    details = build_details(pg["text"], info, pg.get("raw_lines"), flat, filename)
    return {"flat": flat, "details": details, "page": pg["page"], "text": pg["text"],
            "barcodes": pg["barcodes"], "text_source": pg["text_source"]}


def flat_from_details(flat: dict, d: dict) -> dict:
    """Simple summary columns derived from the record, so the list view
    and search use the improved parse (the old flat guess is the fallback)."""
    out = dict(flat)
    sh = d.get("shipment", {})
    out["tracking_number"] = sh.get("tracking_number") or flat.get("tracking_number")
    cname = d["carrier"]["name"]
    out["carrier"] = cname if cname and cname != "Unknown" else (flat.get("carrier") or "Unknown")
    out["detected_name"] = out["carrier"]
    out["service_type"] = sh.get("service") or flat.get("service_type")
    out["ship_date"] = sh.get("ship_date") or sh.get("created_date") or flat.get("ship_date")
    pk = d.get("package", {})
    out["weight"] = _weight_text(pk.get("actual_weight") or pk.get("weight")) or flat.get("weight")
    dm = pk.get("dimensions")
    if dm and dm.get("length") is not None:
        out["dimensions"] = f"{dm['length']:g} x {dm['width']:g} x {dm['height']:g}" + (f" {dm['unit']}" if dm.get("unit") else "")
    else:
        out["dimensions"] = flat.get("dimensions")
    for role in ("sender", "recipient"):
        p = d.get(role, {})
        if p:
            out[f"{role}_name"] = p.get("name") or p.get("company") or p.get("department") or flat.get(f"{role}_name")
            out[f"{role}_address"] = _addr_text(p) or flat.get(f"{role}_address")
    return out


def group_pages(results: list[dict]) -> list[list[dict]]:
    """Pages of one file that carry the SAME tracking number belong to one
    shipment (e.g. a FedEx label followed by customs-invoice copies) and
    are merged. Different tracking numbers stay separate labels."""
    groups: dict[str, list[dict]] = {}
    last = None
    for r in results:
        key = r["details"].get("_chosen_tracking")
        if not key:
            # No tracking number on this page: a continuation / declaration page of the
            # shipment before it (e.g. CP72 pages 2-4), so attach it instead of creating a bogus label.
            key = last or f"page-{r['page']}"
        last = key
        groups.setdefault(key, []).append(r)
    return list(groups.values())


def build_row(group: list[dict]) -> dict:
    primary = group[0]
    details = primary["details"]
    for extra in group[1:]:
        merge_details(details, extra["details"], extra["page"])
    details.pop("_chosen_tracking", None)
    flat = flat_from_details(primary["flat"], details)
    text = "".join((PAGE_MARK.format(n=r["page"]) if len(group) > 1 else "") + r["text"] for r in group)
    codes: list[str] = []
    for r in group:
        codes += [c for c in r["barcodes"] if c not in codes]
    return {
        **flat,
        "page": primary["page"],
        "raw_text": text.lstrip(),
        "barcodes": ", ".join(codes) or None,
        "text_source": primary["text_source"],
        "details": json.dumps(details, ensure_ascii=False),
        "validation_status": details["validation"]["status"],
        "confidence": details["validation"]["confidence"],
    }


def conn():
    return psycopg2.connect(**PG)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.exception("Unhandled error on %s", request.url.path)
    return JSONResponse(status_code=500, content={"detail": f"{type(exc).__name__}: {exc}"},
                        headers={"Access-Control-Allow-Origin": "*"})


@app.on_event("startup")
def init_db():
    """Creates the table and adds any missing columns, so no manual
    migration is ever needed. Retries because Postgres may still be
    starting when this container comes up."""
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    for attempt in range(30):
        try:
            c = conn()
            with c.cursor() as cur:
                cur.execute("CREATE TABLE IF NOT EXISTS labels (id UUID PRIMARY KEY, created_at TIMESTAMPTZ NOT NULL DEFAULT now())")
                for name, typ in COLUMNS:
                    cur.execute(f"ALTER TABLE labels ADD COLUMN IF NOT EXISTS {name} {typ}")
                cur.execute("CREATE INDEX IF NOT EXISTS labels_tracking_idx ON labels (tracking_number)")
            c.commit()
            c.close()
            log.info("labels table ready")
            return
        except Exception as exc:  # noqa: BLE001
            log.warning("Postgres not ready (attempt %d): %s", attempt + 1, exc)
            time.sleep(2)
    log.error("Could not initialise the labels table; requests will fail until Postgres is reachable")


@app.get("/health")
def health():
    return {"status": "ok", "service": "label-service"}


def _file_path(file_id: str) -> str:
    return os.path.join(UPLOAD_DIR, file_id)


@app.post("/labels")
async def upload_label(file: UploadFile = File(...)):
    if not file.filename:
        raise HTTPException(400, "filename is required")
    ext = os.path.splitext(file.filename.lower())[1]
    if ext not in ALLOWED_EXT:
        raise HTTPException(415, f"unsupported file type '{ext}'. Use PDF, PNG or JPG.")
    data = await file.read()
    if not data:
        raise HTTPException(400, "empty file")
    if len(data) > MAX_BYTES:
        raise HTTPException(413, f"file too large (limit {MAX_BYTES // (1024 * 1024)} MB)")

    file_id = str(uuid.uuid4())
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    path = _file_path(file_id)
    with open(path, "wb") as f:
        f.write(data)

    try:
        pages = process_file(path, file.content_type, file.filename)
    except Exception as exc:  # noqa: BLE001
        os.remove(path)
        log.exception("Processing failed")
        raise HTTPException(422, f"could not read this file: {exc}") from exc
    if not pages:
        os.remove(path)
        raise HTTPException(422, "no pages found in file")

    results = [analyse_page(pg, file.filename) for pg in pages]
    created = []
    c = conn()
    try:
        with c.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            for group in group_pages(results):
                row = {"id": str(uuid.uuid4()), "file_id": file_id, "filename": file.filename,
                       "content_type": file.content_type, **build_row(group)}
                cols = [k for k in row if k in {n for n, _ in COLUMNS} | {"id"}]
                cur.execute(
                    f"INSERT INTO labels ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) "
                    f"RETURNING {PUBLIC_COLS}",
                    [row[k] for k in cols],
                )
                created.append(dict(cur.fetchone()))
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()
    return created


@app.get("/labels")
def list_labels(q: str | None = Query(None), limit: int = Query(100, ge=1, le=500)):
    sql = f"SELECT {PUBLIC_COLS} FROM labels"
    params: list = []
    if q and q.strip():
        like = f"%{q.strip()}%"
        fields = ["tracking_number", "carrier", "detected_name", "service_type", "sender_name", "sender_address",
                  "recipient_name", "recipient_address", "filename", "raw_text", "barcodes"]
        sql += " WHERE " + " OR ".join(f"{f} ILIKE %s" for f in fields)
        params = [like] * len(fields)
    sql += " ORDER BY created_at DESC LIMIT %s"
    params.append(limit)
    c = conn()
    try:
        with c.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(sql, params)
            return [dict(r) for r in cur.fetchall()]
    finally:
        c.close()


def _get_row(label_id: str) -> dict:
    try:
        uuid.UUID(label_id)
    except ValueError:
        raise HTTPException(404, "label not found")
    c = conn()
    try:
        with c.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("SELECT * FROM labels WHERE id = %s", (label_id,))
            row = cur.fetchone()
    finally:
        c.close()
    if not row:
        raise HTTPException(404, "label not found")
    return dict(row)


@app.get("/labels/{label_id}")
def get_label(label_id: str):
    row = _get_row(label_id)
    row.pop("file_id", None)
    if row.get("details"):
        try:
            row["details"] = json.loads(row["details"])
        except ValueError:
            row["details"] = None
    return row


@app.post("/labels/reextract")
def reextract_all():
    """Re-runs extraction on labels already stored, from their saved
    text and barcode values. Use after upgrading the extractor: old
    labels get the new record without being re-uploaded. (Barcode format
    names and per-line OCR confidence were not saved for old labels, so
    those parts stay blank until a re-upload.)"""
    c = conn()
    updated = 0
    try:
        with c.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("SELECT id, raw_text, barcodes, filename, text_source FROM labels")
            rows = cur.fetchall()
            for r in rows:
                codes = [b.strip() for b in (r["barcodes"] or "").split(",") if b.strip()]
                chunks = re.split(r"\n*=== page (\d+) ===\n*", r["raw_text"] or "")
                if len(chunks) > 1:  # merged multi-page record: chunks = ['', '1', text1, '2', text2 ...]
                    pgs = [{"page": int(chunks[i]), "text": chunks[i + 1], "barcodes": codes if i == 1 else [],
                            "text_source": r["text_source"] or "pdf-text"} for i in range(1, len(chunks) - 1, 2)]
                else:
                    pgs = [{"page": 1, "text": r["raw_text"] or "", "barcodes": codes,
                            "text_source": r["text_source"] or "pdf-text"}]
                out = build_row(group_pages([analyse_page(pg, r["filename"]) for pg in pgs])[0])
                cols = [k for k in ("carrier", "detected_name", "service_type", "tracking_number", "ship_date",
                                    "weight", "dimensions", "sender_name", "sender_address", "recipient_name",
                                    "recipient_address", "notes", "details", "validation_status", "confidence")
                        if k in out]
                cur.execute(f"UPDATE labels SET {', '.join(f'{k} = %s' for k in cols)} WHERE id = %s",
                            [out[k] for k in cols] + [r["id"]])
                updated += 1
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()
    return {"re_extracted": updated}


# ---------------------------------------------------------------------------
# Clean JSON export
# The stored record is an internal, open-ended structure (it keeps every
# OCR line, empty groups, internal keys). These helpers turn it into one
# tidy, stable document: only what was found, grouped and named clearly.
# ---------------------------------------------------------------------------
EXPORT_VERSION = "1.0"
_EMPTY = (None, "", [], {})


def _prune(v):
    """Recursively drops empty values (None, '', [], {}) so the JSON only shows what was found."""
    if isinstance(v, dict):
        out = {k: _prune(x) for k, x in v.items()}
        return {k: x for k, x in out.items() if x not in _EMPTY}
    if isinstance(v, list):
        out = [_prune(x) for x in v]
        return [x for x in out if x not in _EMPTY]
    return v


def _clean_party(p: dict | None) -> dict:
    p = dict(p or {})
    if not p:
        return {}
    full = _addr_text(p)
    if p.get("address_line_1"):
        p.pop("address", None)  # same text as address_line_1; avoid showing it twice
    p.pop("raw", None)
    if full:
        p["full_address"] = full
    # name/company first, then address pieces, then anything else the extractor found
    order = ["name", "company", "department", "address_line_1", "address_line_2", "address",
             "city", "state", "postal_code", "country", "full_address", "phone", "email"]
    first = {k: p[k] for k in order if k in p}
    return {**first, **{k: v for k, v in p.items() if k not in first}}


def _clean_measure(m):
    """{'value': 5.0, 'unit': 'LB', 'raw': '5 LBS'} -> {'value': 5.0, 'unit': 'LB'} (the raw OCR text is dropped)."""
    if isinstance(m, dict):
        return {k: v for k, v in m.items() if k != "raw"}
    return m


def clean_label(row: dict, include_text: bool = False) -> dict:
    """One stored label row -> readable, stable JSON document."""
    d = row.get("details")
    if isinstance(d, str):
        try:
            d = json.loads(d)
        except ValueError:
            d = None
    d = d or {}

    # ---- shipment: the headline tracking number first, helper facts next
    ship = dict(d.get("shipment") or {})
    tracking = ship.pop("tracking_number", None) or row.get("tracking_number")
    others = [t for t in (ship.pop("tracking_numbers", None) or []) if t != tracking]
    check_ok = ship.pop("tracking_checksum_valid", None)
    found_via = ship.pop("tracking_sources", None)
    service = ship.pop("service", None) or row.get("service_type")
    ship_date = ship.pop("ship_date", None) or row.get("ship_date")
    shipment = {
        "tracking_number": tracking,
        "tracking_check_digit_valid": check_ok,
        "tracking_found_via": found_via,
        "other_tracking_numbers": others,
        "service": service,
        "ship_date": ship_date,
        **ship,
    }

    # ---- package
    pk = dict(d.get("package") or {})
    package = {k: (_clean_measure(v) if isinstance(v, dict) else v) for k, v in pk.items()}
    if not package:
        package = {"weight": row.get("weight"), "dimensions": row.get("dimensions")}

    # ---- references as {"REF 1": "value"}; repeated names get a number
    refs: dict = {}
    for r in d.get("references") or []:
        key = r.get("label") or "REF"
        if key in refs:
            n = 2
            while f"{key} ({n})" in refs:
                n += 1
            key = f"{key} ({n})"
        refs[key] = r.get("value")

    # ---- barcodes: what was scanned and what it is
    barcodes = [
        {"value": b.get("value"), "format": b.get("format"), "type": b.get("kind"), "note": b.get("note")}
        for b in (d.get("barcodes") or [])
    ]

    # ---- quality block (the self-check shown in the app)
    v = d.get("validation") or {}
    conf = v.get("confidence", row.get("confidence"))
    ocr = v.get("ocr_confidence")
    quality = {
        "status": v.get("status") or row.get("validation_status"),
        "confidence": round(conf, 2) if isinstance(conf, (int, float)) else None,
        "ocr_confidence": round(ocr, 2) if isinstance(ocr, (int, float)) else None,
        "conflicts": v.get("conflicts"),
        "warnings": v.get("warnings"),
    }

    carrier = d.get("carrier") or {}
    cname = carrier.get("name") or row.get("carrier")
    cconf = carrier.get("confidence")
    created = row.get("created_at")

    doc = {
        "export_version": EXPORT_VERSION,
        "label_id": str(row.get("id")),
        "source": {
            "filename": row.get("filename"),
            "file_type": row.get("content_type"),
            "pages": d.get("pages") or ([row["page"]] if row.get("page") else None),
            "text_read_by": row.get("text_source"),
            "uploaded_at": created.isoformat(timespec="seconds") if hasattr(created, "isoformat") else created,
        },
        "carrier": {
            "name": cname,
            "confidence": round(cconf, 2) if isinstance(cconf, (int, float)) else None,
            "detected_from": carrier.get("detected_from"),
        },
        "shipment": shipment,
        "sender": _clean_party(d.get("sender")),
        "recipient": _clean_party(d.get("recipient")),
        "package": package,
        "references": refs,
        "customs": d.get("customs"),
        "routing": d.get("routing"),
        "barcodes": barcodes,
        "other_fields": [  # label: value pairs found on the label that have no standard slot
            {"label": u.get("label"), "value": u.get("value")} for u in (d.get("unknown_fields") or [])
        ],
        "other_text": [o.get("text") for o in (d.get("other_lines") or [])],
        "quality": quality,
    }
    if include_text:
        doc["raw_text"] = row.get("raw_text")
    return _prune(doc)


def _pretty(payload: dict, filename: str, download: bool) -> Response:
    """Indented, UTF-8 JSON that reads well in a browser tab; ?download=1 saves it as a file."""
    body = json.dumps(payload, indent=2, ensure_ascii=False, default=str)
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'} if download else {}
    return Response(body, media_type="application/json; charset=utf-8", headers=headers)


def _safe_name(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", s).strip("_") or "label"


@app.get("/labels/{label_id}/json")
def get_label_json(label_id: str, download: bool = Query(False), include_text: bool = Query(False)):
    row = _get_row(label_id)
    name = _safe_name(row.get("tracking_number") or row.get("filename") or label_id)
    return _pretty(clean_label(row, include_text), f"label-{name}.json", download)


@app.get("/labels/{label_id}/docx")
def get_label_docx(label_id: str):
    """Editable Word copy of the extracted label (real tables, built generically from the same JSON the app shows)."""
    from .docx_label import build_label_docx
    row = _get_row(label_id); doc = clean_label(row, include_text=False)
    out_dir = os.path.join(os.getenv("LABEL_UPLOAD_DIR", "/tmp"), "label_docx"); os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, f"{label_id}.docx")
    try: build_label_docx(doc, out)
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"could not build the Word file: {e}")
    base = os.path.splitext(row.get("filename") or label_id)[0]
    return FileResponse(out, filename=f"{_safe_name(base)}-editable.docx",
                        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")


@app.get("/export/labels.json")
def export_labels_json(download: bool = Query(False), include_text: bool = Query(False),
                       limit: int = Query(1000, ge=1, le=5000)):
    c = conn()
    try:
        with c.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("SELECT * FROM labels ORDER BY created_at DESC LIMIT %s", (limit,))
            rows = [dict(r) for r in cur.fetchall()]
    finally:
        c.close()
    payload = {
        "export_version": EXPORT_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "count": len(rows),
        "labels": [clean_label(r, include_text) for r in rows],
    }
    return _pretty(payload, "labels.json", download)


@app.get("/labels/{label_id}/file")
def get_label_file(label_id: str):
    row = _get_row(label_id)
    path = _file_path(row["file_id"])
    if not os.path.exists(path):
        raise HTTPException(404, "original file is no longer on disk")
    return FileResponse(path, media_type=row.get("content_type") or "application/octet-stream",
                        filename=row.get("filename"), content_disposition_type="inline")


@app.delete("/labels/{label_id}")
def delete_label(label_id: str):
    row = _get_row(label_id)
    c = conn()
    try:
        with c.cursor() as cur:
            cur.execute("DELETE FROM labels WHERE id = %s", (label_id,))
            cur.execute("SELECT count(*) FROM labels WHERE file_id = %s", (row["file_id"],))
            remaining = cur.fetchone()[0]
        c.commit()
    finally:
        c.close()
    if remaining == 0:
        try:
            os.remove(_file_path(row["file_id"]))
        except OSError:
            pass
    return {"deleted": label_id}
