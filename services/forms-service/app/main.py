"""Forms Service - commercial invoices / customs forms. Independent of label-service: own table, own volume.
  POST /forms            upload PDF/PNG/JPG -> extracted record      GET /forms, /forms/{id}, /forms/{id}/file|json|xlsx
  PUT  /forms/{id}       save a human correction (re-checked)        DELETE /forms/{id}
  GET/PUT /config/fields read / add wording synonyms (no code edit)  GET /training/export  original-vs-corrected pairs
  GET  /forms/{id}/docx           editable Word copy (real tables)      GET  /forms/{id}/replica.docx   exact-look Word copy      GET /forms/{id}/layout.json   full page layout
  GET  /forms/{id}/json?view=data|full                            GET  /                 web UI"""
import os, io, json, uuid, time, logging
import psycopg2, psycopg2.extras
from fastapi import FastAPI, File, HTTPException, UploadFile, Body
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, PlainTextResponse
from . import analyse as A, checks, engine

log = logging.getLogger("forms-service"); logging.basicConfig(level=logging.INFO)
app = FastAPI(title="Forms Service", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
PG = dict(host=os.getenv("POSTGRES_HOST", "postgres"), port=os.getenv("POSTGRES_PORT", "5432"), dbname=os.getenv("POSTGRES_DB", "docpipeline"),
          user=os.getenv("POSTGRES_USER", "docpipeline"), password=os.getenv("POSTGRES_PASSWORD", "docpipeline"))
DIR = os.getenv("FORMS_UPLOAD_DIR", "/data/forms"); MAX = int(os.getenv("FORMS_MAX_BYTES", str(20*1024*1024)))
OK_EXT = {".pdf", ".png", ".jpg", ".jpeg"}
conn = lambda: psycopg2.connect(**PG)

@app.on_event("startup")
def init():
    os.makedirs(DIR, exist_ok=True)
    for _ in range(30):
        try:
            c = conn()
            with c.cursor() as cur:
                cur.execute("""CREATE TABLE IF NOT EXISTS forms (id UUID PRIMARY KEY, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                  file_id TEXT, filename TEXT, doc_type TEXT, status TEXT, confidence REAL, waybill TEXT, invoice_no TEXT,
                  data TEXT, corrected TEXT, corrected_at TIMESTAMPTZ)""")
                cur.execute("CREATE INDEX IF NOT EXISTS forms_waybill_idx ON forms (waybill)")
            c.commit(); c.close(); return
        except Exception as e: log.warning("postgres not ready: %s", e); time.sleep(2)

def label_lookup(norm_tracking):
    """Read-only look into label-service's table. Returns None if the table or label is not there."""
    try:
        return q("SELECT tracking_number, weight, recipient_name FROM labels WHERE regexp_replace(upper(tracking_number), '[^A-Z0-9]', '', 'g') = %s ORDER BY created_at DESC LIMIT 1",
                 (norm_tracking,), one=True)
    except Exception: return None

def row_out(r, full=True):
    d = json.loads(r["corrected"] or r["data"])
    out = {"id": str(r["id"]), "created_at": r["created_at"].isoformat(), "filename": r["filename"], "doc_type": r["doc_type"],
           "status": r["status"], "confidence": r["confidence"], "waybill": r["waybill"], "invoice_no": r["invoice_no"],
           "corrected": bool(r["corrected"])}
    if full: out["data"] = d; out["original"] = json.loads(r["data"]) if r["corrected"] else None
    else: out["items"] = len(d.get("items", []))
    return out

def q(sql, args=(), one=False, commit=False):
    c = conn()
    try:
        with c.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(sql, args); res = (cur.fetchone() if one else cur.fetchall()) if cur.description else None
        if commit: c.commit()
        return res
    finally: c.close()

@app.get("/health")
def health(): return {"status": "ok", "service": "forms-service"}

@app.post("/forms")
async def upload(file: UploadFile = File(...)):
    ext = os.path.splitext((file.filename or "").lower())[1]
    if ext not in OK_EXT: raise HTTPException(415, "Use PDF, PNG or JPG.")
    data = await file.read()
    if not data: raise HTTPException(400, "empty file")
    if len(data) > MAX: raise HTTPException(413, "file too large")
    fid = str(uuid.uuid4()); path = os.path.join(DIR, fid + ext); open(path, "wb").write(data)
    try: d = A.analyse(path, label_lookup)
    except Exception as e:
        os.remove(path); log.exception("analyse failed"); raise HTTPException(422, f"could not read this file: {e}")
    rid = str(uuid.uuid4())
    r = q("INSERT INTO forms (id,file_id,filename,doc_type,status,confidence,waybill,invoice_no,data) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
          (rid, fid + ext, file.filename, d["doc_type"], d["status"], d["confidence"], d["header"].get("waybill"), d["header"].get("invoice_no"),
           json.dumps(d, ensure_ascii=False)), one=True, commit=True)
    return row_out(r)

@app.get("/forms")
def list_forms(limit: int = 100):
    return [row_out(r, False) for r in q("SELECT * FROM forms ORDER BY created_at DESC LIMIT %s", (limit,))]

def get_row(i):
    r = q("SELECT * FROM forms WHERE id=%s", (i,), one=True)
    if not r: raise HTTPException(404, "not found")
    return r

@app.get("/forms/{i}")
def one(i: str): return row_out(get_row(i))

@app.put("/forms/{i}")
def correct(i: str, body: dict = Body(...)):
    r = get_row(i); orig = json.loads(r["data"])
    new = {**orig, **{k: body[k] for k in ("header", "totals", "parties", "items") if k in body}}
    for n, it in enumerate(new["items"], 1):
        it["line"] = n
        for k in ("qty", "weight", "unit_value", "total", "packages"):
            if k in it and it[k] not in (None, ""): it[k] = engine.tofloat(it[k])
    checks.run_checks(new, label_lookup)
    new["status"] = "corrected" if new["status"] == "ok" else "corrected-with-warnings"
    r = q("UPDATE forms SET corrected=%s, status=%s, confidence=%s, waybill=%s, invoice_no=%s, corrected_at=now() WHERE id=%s RETURNING *",
          (json.dumps(new, ensure_ascii=False), new["status"], new["confidence"], new["header"].get("waybill"), new["header"].get("invoice_no"), i), one=True, commit=True)
    return row_out(r)

@app.delete("/forms/{i}")
def delete(i: str):
    r = get_row(i)
    for pth in (os.path.join(DIR, r["file_id"]), os.path.join(DIR, "replicas", f"{i}.docx"), os.path.join(DIR, "editable", f"{i}.docx")):
        try: os.remove(pth)
        except OSError: pass
    q("DELETE FROM forms WHERE id=%s", (i,), commit=True); return {"deleted": i}

@app.get("/forms/{i}/file")
def file(i: str): return FileResponse(os.path.join(DIR, get_row(i)["file_id"]))

def _base(r): return os.path.splitext(r["filename"] or r["id"])[0]
def _src(r): return os.path.join(DIR, r["file_id"])

@app.get("/forms/{i}/json")
def as_json(i: str, download: bool = False, view: str = "data"):
    """view=data (default): the extracted fields, items, totals and checks.  view=full: that plus the full page layout."""
    r = get_row(i); data = row_out(r)["data"]
    if view == "full":
        from .layout_json import pdf_to_layout
        try: payload = {"schema": "form-replica/1.0", "extracted": data, "layout": pdf_to_layout(_src(r))}
        except Exception as e: raise HTTPException(422, f"could not read the layout: {e}")
    elif view == "data": payload = data
    else: raise HTTPException(400, "view must be data or full")
    h = {"Content-Disposition": f'attachment; filename="{_base(r)}.{view}.json"'} if download else {}
    return Response(json.dumps(payload, indent=1, ensure_ascii=False), media_type="application/json", headers=h)

@app.get("/forms/{i}/layout.json")
def layout_json(i: str, download: bool = True, include_graphics: bool = True):
    """Everything on every page with exact positions: text (font, size, bold, colour), label/value pairs, tables and form grids, lines, images."""
    from .layout_json import pdf_to_layout
    r = get_row(i)
    try: j = pdf_to_layout(_src(r), include_graphics=include_graphics); j["source_file"] = r["filename"]
    except Exception as e: raise HTTPException(422, f"could not read the layout: {e}")
    h = {"Content-Disposition": f'attachment; filename="{_base(r)}.layout.json"'} if download else {}
    return Response(json.dumps(j, indent=1, ensure_ascii=False), media_type="application/json", headers=h)

@app.get("/forms/{i}/docx")
def editable_docx(i: str):
    """Editable Word copy: normal paragraphs and real bordered tables (opens the same in Word / LibreOffice / Google Docs).
    Built from the extracted data (including any human correction) plus long printed text the reader did not map."""
    from .docx_editable import build_docx_editable
    from . import geom
    r = get_row(i); src = _src(r); d = row_out(r)["data"]
    out_dir = os.path.join(DIR, "editable"); os.makedirs(out_dir, exist_ok=True); out = os.path.join(out_dir, f"{i}.docx")
    try:
        pages = geom.read_pages(src)
        seen, uniq = set(), []
        for p in pages:                                   # forms often print the same page 2-3 times: use each once
            sg = geom.signature(p)
            if sg not in seen: seen.add(sg); uniq.append(p)
        w, h = (uniq[0]["w"], uniq[0]["h"]) if uniq else (612, 792)
        build_docx_editable(d, out, w, h, uniq, r["filename"])
    except Exception as e: log.exception("editable docx failed"); raise HTTPException(422, f"could not build the Word file: {e}")
    return FileResponse(out, filename=f"{_base(r)}-editable.docx",
                        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")

@app.get("/forms/{i}/replica.docx")
def replica_docx(i: str):
    """The form rebuilt as a Word document with the same page size, boxes, columns and fonts; all text stays editable."""
    from .docx_layout import build_docx_layout
    r = get_row(i); src = _src(r)
    if not src.lower().endswith(".pdf"): raise HTTPException(415, "The layout replica needs a PDF (a photo has no text layer to place).")
    out_dir = os.path.join(DIR, "replicas"); os.makedirs(out_dir, exist_ok=True); out = os.path.join(out_dir, f"{i}.docx")
    if not os.path.exists(out):
        try: build_docx_layout(src, out)
        except Exception as e: log.exception("replica failed"); raise HTTPException(422, f"could not build the replica: {e}")
    return FileResponse(out, filename=f"{_base(r)}-replica.docx",
                        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")

@app.get("/forms/{i}/xlsx")
def as_xlsx(i: str):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    d = row_out(get_row(i))["data"]; wb = Workbook(); ws = wb.active; ws.title = "Summary"
    def put(label, val): ws.append([label, val if not isinstance(val, (list, dict)) else json.dumps(val, ensure_ascii=False)])
    for k, v in d["header"].items(): put(k, v)
    ws.append([])
    for k, v in d["totals"].items(): put("total: " + k, v)
    for role, p in d["parties"].items():
        ws.append([]); ws.append([role.upper()])
        for k, v in p.items():
            if k != "lines": put(k, v if k != "address" else ", ".join(v))
    for c in ws["A"]: c.font = Font(bold=True)
    it = wb.create_sheet("Items"); cols = ["line", "packages", "qty", "unit", "weight", "description", "hs", "origin", "unit_value", "total"]
    it.append(cols)
    for r in d["items"]: it.append([r.get(c) for c in cols])
    for c in it[1]: c.font = Font(bold=True)
    ck = wb.create_sheet("Checks"); ck.append(["check", "result", "detail"])
    for c in d["checks"]: ck.append([c["name"], {True: "pass", False: "FAIL", None: "n/a"}[c["ok"]], c["detail"]])
    buf = io.BytesIO(); wb.save(buf)
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="form-{i[:8]}.xlsx"'})

@app.get("/config/fields")
def get_fields(): return engine.load_fields()

@app.put("/config/fields")
def add_synonyms(body: dict = Body(...)):
    """{ "header": {"invoice_no": ["inv\\.? number"]}, "sections": {"consignee": ["ship-to party"]} } - merged, takes effect immediately."""
    for g, d in body.items():
        if g not in ("header", "totals", "sections", "party_keys", "columns") or not isinstance(d, dict): raise HTTPException(400, f"bad group {g}")
    import re
    for g, d in body.items():
        for k, ps in d.items():
            for p in ps:
                try: re.compile(p)
                except re.error as e: raise HTTPException(400, f"not a valid pattern {p!r}: {e}")
    cur = json.load(open(engine.OVERRIDE)) if os.path.exists(engine.OVERRIDE) else {}
    for g, d in body.items():
        for k, ps in d.items(): cur.setdefault(g, {}).setdefault(k, []); cur[g][k] = list(dict.fromkeys(cur[g][k] + ps))
    os.makedirs(os.path.dirname(engine.OVERRIDE), exist_ok=True); json.dump(cur, open(engine.OVERRIDE, "w"), indent=1)
    A.reader(reload=True); return {"saved": cur}

@app.get("/training/export")
def export():
    rows = q("SELECT filename, data, corrected FROM forms WHERE corrected IS NOT NULL")
    return PlainTextResponse("\n".join(json.dumps({"file": r["filename"], "extracted": json.loads(r["data"]),
                             "corrected": json.loads(r["corrected"])}, ensure_ascii=False) for r in rows), media_type="application/x-ndjson")

@app.get("/")
def ui(): return FileResponse(os.path.join(os.path.dirname(__file__), "static", "index.html"))
