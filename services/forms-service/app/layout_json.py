"""PDF -> layout JSON. Records what is on each page and where: text (position, font, size, bold, colour),
tables (rows/cells), drawn boxes and lines, images, form fields. Text-layer PDFs use PyMuPDF; scans fall back to RapidOCR.
Nothing here is specific to any carrier or form design."""
import os, io, json, re, time
import numpy as np
import pymupdf

SCHEMA_VERSION = "1.0"
r2 = lambda v: round(float(v), 2)
bb = lambda b: [r2(b[0]), r2(b[1]), r2(b[2]), r2(b[3])]
col = lambda c: "#%06x" % c

def _text_blocks(page):
    out = []
    d = page.get_text("dict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_MEDIABOX_CLIP)
    for bi, b in enumerate(d["blocks"]):
        if b["type"] != 0: continue
        lines = []
        for ln in b["lines"]:
            spans = [{"text": s["text"], "bbox": bb(s["bbox"]), "font": s["font"], "size": r2(s["size"]),
                      "bold": bool(s["flags"] & 16) or "bold" in s["font"].lower(), "italic": bool(s["flags"] & 2),
                      "color": col(s["color"])} for s in ln["spans"] if s["text"].strip()]
            if spans:
                lines.append({"text": "".join(s["text"] for s in spans).strip(), "bbox": bb(ln["bbox"]),
                              "rotated": abs(ln["dir"][1]) > 0.5, "spans": spans})
        if lines:
            out.append({"type": "text", "bbox": bb(b["bbox"]), "text": "\n".join(l["text"] for l in lines), "lines": lines})
    return out

def _cell_text(cell_bbox, lines):
    """Text of one cell = the text lines whose centre falls inside it, joined in reading order (keeps spaces and decimals)."""
    x0, y0, x1, y1 = cell_bbox; hit = []
    for ln in lines:
        lx0, ly0, lx1, ly1 = ln["bbox"]; cx, cy = (lx0 + lx1) / 2, (ly0 + ly1) / 2
        if x0 - 1 <= cx <= x1 + 1 and y0 - 1 <= cy <= y1 + 1: hit.append(ln)
    hit.sort(key=lambda l: (round(l["bbox"][1] / 4), l["bbox"][0]))
    return " ".join(l["text"] for l in hit).strip()

def _tables(page, lines, page_area):
    res = []
    try:
        for t in page.find_tables().tables:
            if t.row_count < 2 or t.col_count < 2: continue
            data, cells = [], []
            for ri, row in enumerate(t.rows):
                r = []
                for ci, cb in enumerate(row.cells):
                    txt = _cell_text(cb, lines) if cb is not None else ""
                    r.append(txt)
                    if cb is not None: cells.append({"row": ri, "col": ci, "bbox": bb(cb), "text": txt})
                data.append(r)
            total = sum(len(r) for r in data) or 1; empty = sum(1 for r in data for c in r if not c)
            x0, y0, x1, y1 = t.bbox; area = (x1 - x0) * (y1 - y0) / page_area
            # a boxed page layout (big, mostly empty cells) is a form grid, not a data table
            kind = "form_grid" if (area > 0.45 or empty / total > 0.6) else "table"
            res.append({"type": kind, "bbox": bb(t.bbox), "rows": t.row_count, "cols": t.col_count,
                        "empty_cell_ratio": round(empty / total, 2), "data": data, "cells": cells})
    except Exception as e:
        res.append({"type": "table_error", "detail": str(e)})
    return res

def _cells(page, gap=9.0, ytol=3.0):
    """Words on one visual row closer than `gap` pt form one cell; a bigger gap is a column break."""
    ws = sorted(page.get_text("words"), key=lambda w: ((w[1] + w[3]) / 2, w[0])); rows = []
    for w in ws:
        cy = (w[1] + w[3]) / 2
        for r in rows:
            if abs(r["cy"] - cy) <= ytol: r["w"].append(w); break
        else: rows.append({"cy": cy, "w": [w]})
    cells = []
    for r in sorted(rows, key=lambda r: r["cy"]):
        cur = None
        for w in sorted(r["w"], key=lambda w: w[0]):
            if cur and w[0] - cur["x1"] <= gap:
                cur["text"] += " " + w[4]; cur["x1"] = w[2]; cur["y0"] = min(cur["y0"], w[1]); cur["y1"] = max(cur["y1"], w[3])
            else:
                cur = {"text": w[4], "x0": w[0], "y0": w[1], "x1": w[2], "y1": w[3]}; cells.append(cur)
    return cells

def _key_values(page):
    """'Label: value' in one cell, or 'Label:' with a value to its right / directly below.
    If another label sits right below, the value is left empty (never borrowed from the next field)."""
    cells = _cells(page); kvs = []
    is_key = lambda c: ":" in c["text"] and len(c["text"].split(":", 1)[0]) <= 60
    for c in cells:
        if not is_key(c): continue
        k, v = c["text"].split(":", 1); k, v = k.strip(), v.strip()
        if len(k) < 2: continue
        if not v:
            cy = (c["y0"] + c["y1"]) / 2
            right = [o for o in cells if o is not c and abs((o["y0"] + o["y1"]) / 2 - cy) < 6 and o["x0"] >= c["x1"] - 1 and o["x0"] - c["x1"] < 140 and not is_key(o)]
            if right: v = min(right, key=lambda o: (round(abs((o["y0"] + o["y1"]) / 2 - cy) / 3), o["x0"]))["text"]
            else:
                below = sorted([o for o in cells if o["y0"] > c["y1"] - 1 and o["y0"] - c["y1"] < 24 and abs(o["x0"] - c["x0"]) < 18], key=lambda o: o["y0"])
                if below and not is_key(below[0]): v = below[0]["text"]
        kvs.append({"key": k, "value": v, "bbox": bb((c["x0"], c["y0"], c["x1"], c["y1"]))})
    return kvs

def _graphics(page, cap=1500):
    rects, lines = [], []
    for d in page.get_drawings():
        for it in d["items"]:
            if it[0] == "l":
                p1, p2 = it[1], it[2]
                lines.append({"from": [r2(p1.x), r2(p1.y)], "to": [r2(p2.x), r2(p2.y)], "width": r2(d.get("width") or 0)})
            elif it[0] == "re":
                r = it[1]
                rects.append({"bbox": bb(r), "stroke": col_f(d.get("color")), "fill": col_f(d.get("fill"))})
            elif it[0] == "qu":
                rects.append({"bbox": bb(it[1].rect), "stroke": col_f(d.get("color")), "fill": col_f(d.get("fill"))})
    return {"rects": rects[:cap], "lines": lines[:cap], "truncated": len(rects) > cap or len(lines) > cap}

def col_f(c):
    return None if c is None else "#%02x%02x%02x" % tuple(int(round(x * 255)) for x in c[:3])

def _images(page):
    out = []
    for info in page.get_image_info(xrefs=True):
        out.append({"type": "image", "bbox": bb(info["bbox"]), "width_px": info.get("width"), "height_px": info.get("height"), "xref": info.get("xref")})
    return out

def _widgets(page):
    out = []
    try:
        for w in page.widgets() or []:
            out.append({"name": w.field_name, "type": w.field_type_string, "value": w.field_value, "bbox": bb(w.rect)})
    except Exception: pass
    return out

_ocr = None
def _ocr_blocks(page, dpi=200):
    global _ocr
    if _ocr is None:
        from rapidocr_onnxruntime import RapidOCR; _ocr = RapidOCR()
    pix = page.get_pixmap(dpi=dpi, alpha=False)
    img = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, pix.n)[:, :, :3]
    res, _ = _ocr(img); s = 72.0 / dpi; out = []
    for box, t, conf in (res or []):
        x0, y0, x1, y1 = box[0][0]*s, box[0][1]*s, box[2][0]*s, box[2][1]*s
        out.append({"type": "text", "bbox": bb((x0, y0, x1, y1)), "text": t, "ocr_confidence": r2(float(conf)),
                    "lines": [{"text": t, "bbox": bb((x0, y0, x1, y1)), "rotated": False,
                               "spans": [{"text": t, "bbox": bb((x0, y0, x1, y1)), "size": r2(y1 - y0), "font": None, "bold": False, "italic": False, "color": None}]}]})
    return out

def _reading_order(blocks):
    """top-to-bottom, left-to-right, with a tolerance so cells on one visual row stay together."""
    return sorted(blocks, key=lambda b: (round(b["bbox"][1] / 6), b["bbox"][0]))

def _inside(b, t):
    x0, y0, x1, y1 = b["bbox"]; tx0, ty0, tx1, ty1 = t["bbox"]
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return tx0 - 1 <= cx <= tx1 + 1 and ty0 - 1 <= cy <= ty1 + 1

def pdf_to_layout(path, include_graphics=True, ocr_if_scanned=True):
    t0 = time.time(); doc = pymupdf.open(path)
    out = {"schema_version": SCHEMA_VERSION, "source_file": os.path.basename(path), "page_count": len(doc),
           "metadata": {k: v for k, v in (doc.metadata or {}).items() if v}, "pages": []}
    for i, page in enumerate(doc):
        text = _text_blocks(page); source = "text-layer"
        if sum(len(b["text"]) for b in text) < 25 and ocr_if_scanned:
            text = _ocr_blocks(page); source = "ocr"
        all_lines = [ln for b in text for ln in b["lines"]]
        tables = _tables(page, all_lines, page.rect.width * page.rect.height) if source == "text-layer" else []
        real = [t for t in tables if t["type"] == "table"]
        for b in text:                                       # mark text that belongs to a data table so it is not read twice
            for ti, t in enumerate(real):
                if _inside(b, t): b["in_table"] = ti; break
        pg = {"page": i + 1, "width": r2(page.rect.width), "height": r2(page.rect.height), "rotation": page.rotation,
              "text_source": source, "text_blocks": _reading_order(text),
              "tables": real, "form_grids": [t for t in tables if t["type"] == "form_grid"], "key_values": _key_values(page) if source == "text-layer" else [], "images": _images(page), "form_fields": _widgets(page)}
        if include_graphics: pg["graphics"] = _graphics(page)
        pg["reading_order_text"] = "\n".join(b["text"] for b in pg["text_blocks"] if "in_table" not in b)
        out["pages"].append(pg)
    out["summary"] = {"text_blocks": sum(len(p["text_blocks"]) for p in out["pages"]), "tables": sum(len(p["tables"]) for p in out["pages"]), "form_grids": sum(len(p["form_grids"]) for p in out["pages"]), "key_values": sum(len(p["key_values"]) for p in out["pages"]),
                      "images": sum(len(p["images"]) for p in out["pages"]), "scanned_pages": sum(p["text_source"] == "ocr" for p in out["pages"]),
                      "seconds": round(time.time() - t0, 2)}
    return out

if __name__ == "__main__":
    import sys
    for p in sys.argv[1:]:
        j = pdf_to_layout(p); o = os.path.splitext(os.path.basename(p))[0] + ".layout.json"
        json.dump(j, open(o, "w"), indent=1, ensure_ascii=False); print(o, j["summary"])
