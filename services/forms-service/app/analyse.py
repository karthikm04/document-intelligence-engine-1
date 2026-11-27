import re, os
from . import geom, engine, checks

_reader = None
def reader(reload=False):
    global _reader
    if _reader is None or reload: _reader = engine.Reader(engine.load_fields())
    return _reader

def analyse(path, label_lookup=None):
    pages = geom.read_pages(path)
    R = reader()
    d = R.read(pages)
    text = " ".join(c["t"] for p in pages for c in p["cells"]).lower()
    has_table = any(R.table_header(p) for p in pages)
    d["pages"] = len(pages); d["text_source"] = pages[0]["source"] if pages else None
    d["engine"] = "geometry"
    if has_table or d["items"] or "commercial invoice" in text:
        d["doc_type"] = "commercial_invoice"
    elif re.search(r"cp72|customs declaration", text):
        d["doc_type"] = "cp72_declaration"
    else:
        d["doc_type"] = "unknown"
    checks.run_checks(d, label_lookup)
    if d["doc_type"] != "commercial_invoice":
        d["status"] = "unsupported"
        d["checks"].insert(0, {"name": "document_is_a_commercial_invoice", "ok": False,
            "detail": {"cp72_declaration": "This is a CP72 postal declaration: label-service already reads those with the label.",
                       "unknown": "Not recognised as a commercial invoice."}[d["doc_type"]]})
    elif d["status"] == "review":
        from . import llm
        if llm.enabled():
            try:
                alt = llm.extract(path)
                alt.update({"pages": d["pages"], "text_source": d["text_source"], "doc_type": "commercial_invoice", "engine": "llm"})
                checks.run_checks(alt, label_lookup)
                if alt["confidence"] >= d["confidence"]: d = alt
            except Exception as e:                       # never lose the local result because the fallback failed
                d["checks"].append({"name": "llm_fallback", "ok": None, "detail": f"not used: {e}"})
    return d
