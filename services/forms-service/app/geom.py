"""PDF/image -> positioned words and cells. Text layer if present, RapidOCR otherwise."""
import os, hashlib, re, html
import numpy as np
import pymupdf

_ENT = re.compile(r"&?#(\d{2,4});")
def fix_text(t):
    """Repair text the PDF generator mangled: '#233;' -> 'é', '&amp;' -> '&', zero-width/odd spaces."""
    if not t: return t
    t = _ENT.sub(lambda m: chr(int(m.group(1))) if 32 <= int(m.group(1)) < 0x2fff else m.group(0), t)
    t = html.unescape(t) if "&" in t else t
    return t.replace("\u00a0", " ").replace("\u200b", "")

_ocr = None
def _ocr_words(page, dpi=200):
    global _ocr
    if _ocr is None:
        from rapidocr_onnxruntime import RapidOCR
        _ocr = RapidOCR()
    pix = page.get_pixmap(dpi=dpi, alpha=False)
    img = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, pix.n)[:, :, :3]
    res, _ = _ocr(img)
    s = 72.0 / dpi; out = []
    for b, t, _c in (res or []):
        x0, y0, x1, y1 = b[0][0]*s, b[0][1]*s, b[2][0]*s, b[2][1]*s
        toks = t.split(); wd = (x1 - x0) / max(len(t), 1)
        x = x0
        for tk in toks:                       # OCR gives phrases; split to words with estimated widths
            out.append((x, y0, x + wd*len(tk), y1, tk)); x += wd*(len(tk)+1)
    return out

def read_pages(path, max_pages=30):
    pages = []
    if path.lower().endswith(".pdf"):
        doc = pymupdf.open(path)
        srcs = [(i, doc[i]) for i in range(min(len(doc), max_pages))]
    else:
        doc = pymupdf.open(path); srcs = [(0, doc[0])]   # PyMuPDF opens PNG/JPG as one page
    for i, pg in srcs:
        ws = [(w[0], w[1], w[2], w[3], fix_text(w[4])) for w in pg.get_text("words")]
        src = "text"
        if len(ws) < 15:
            ws = _ocr_words(pg); src = "ocr"
        pages.append({"page": i + 1, "w": pg.rect.width, "h": pg.rect.height, "source": src,
                      "words": ws, "lines": to_lines(ws), "cells": to_cells(ws)})
    return pages

def to_lines(words, ytol=3.0):
    """Group words into visual lines (y-cluster), each a left->right list of word dicts."""
    ws = sorted(words, key=lambda w: ((w[1]+w[3])/2, w[0]))
    lines = []
    for w in ws:
        cy = (w[1]+w[3])/2
        for L in lines:
            if abs(L["cy"] - cy) <= ytol:
                L["w"].append(w); L["cy"] = (L["cy"]*(len(L["w"])-1) + cy)/len(L["w"]); break
        else:
            lines.append({"cy": cy, "w": [w]})
    out = []
    for L in sorted(lines, key=lambda L: L["cy"]):
        L["w"].sort(key=lambda w: w[0])
        out.append({"y": L["cy"], "y0": min(w[1] for w in L["w"]), "y1": max(w[3] for w in L["w"]),
                    "w": [{"t": w[4], "x0": w[0], "x1": w[2], "y0": w[1], "y1": w[3]} for w in L["w"]]})
    return out

def to_cells(words, gap=9.0):
    """Words on a line closer than `gap` pt are one cell; a bigger gap starts a new cell (column break)."""
    cells = []
    for L in to_lines(words):
        cur = None
        for w in L["w"]:
            if cur and w["x0"] - cur["x1"] <= gap:
                cur["t"] += " " + w["t"]; cur["x1"] = w["x1"]; cur["y0"] = min(cur["y0"], w["y0"]); cur["y1"] = max(cur["y1"], w["y1"])
            else:
                cur = {"t": w["t"], "x0": w["x0"], "x1": w["x1"], "y0": w["y0"], "y1": w["y1"]}; cells.append(cur)
    return cells

def signature(page):
    return hashlib.md5("|".join(c["t"] for c in page["cells"]).encode()).hexdigest()
