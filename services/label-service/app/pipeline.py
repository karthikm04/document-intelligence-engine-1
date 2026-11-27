"""
File -> pages -> (text, barcodes). One label per PDF page, so a
multi-page PDF yields several labels instead of only page 1 being read.

Text: the PDF's own text layer when it has one, otherwise RapidOCR.
OCR boxes are regrouped into reading-order lines by position, which
fixes the common "lines come out in the wrong order" problem on
multi-column labels.
Barcodes: zxing-cpp on the rendered page (tried upright and with
upscaling/rotation) -- more reliable than OCR for long digit strings.
"""
from __future__ import annotations

import logging
import os
import re

import cv2
import fitz  # PyMuPDF
import numpy as np

log = logging.getLogger("label-service.pipeline")

MAX_PAGES = int(os.getenv("LABEL_MAX_PAGES", "25"))
RENDER_DPI = 200
MIN_NATIVE_TEXT_CHARS = 25

_ocr = None


def get_ocr():
    global _ocr
    if _ocr is None:
        from rapidocr_onnxruntime import RapidOCR

        _ocr = RapidOCR()
    return _ocr


def ocr_lines(img: np.ndarray) -> str:
    """OCR -> text only (kept for callers that do not need positions)."""
    return ocr_structured(img)[0]


def _boxes(img: np.ndarray) -> list[dict]:
    result, _ = get_ocr()(img)
    items = []
    for box, text, conf in result or []:
        if not str(text).strip():
            continue
        try:
            cf = float(conf)
        except (TypeError, ValueError):
            cf = 1.0
        if cf < 0.3:
            continue
        ys = [p[1] for p in box]
        xs = [p[0] for p in box]
        items.append({"t": str(text).strip(), "x": min(xs), "x2": max(xs), "y1": min(ys), "y2": max(ys),
                      "yc": (min(ys) + max(ys)) / 2, "h": max(ys) - min(ys), "c": cf})
    return items


def _quality(items: list[dict]) -> float:
    return sum(len(i["t"]) * i["c"] for i in items if i["c"] >= 0.6)


def _layout(items: list[dict], width: float) -> tuple[str, list[dict]]:
    """Boxes -> lines in reading order. Boxes on the same row are joined
    into one line unless a wide gap shows they belong to different
    columns (UPS puts the sender block, weight and package count side by
    side); when any row is split that way, text is read column by
    column so each address block stays contiguous."""
    if not items:
        return "", []
    items = sorted(items, key=lambda i: i["yc"])
    rows, cur = [], [items[0]]
    for it in items[1:]:
        ref_h = max(8, sum(c["h"] for c in cur) / len(cur))
        if abs(it["yc"] - sum(c["yc"] for c in cur) / len(cur)) <= ref_h * 0.6:
            cur.append(it)
        else:
            rows.append(cur)
            cur = [it]
    rows.append(cur)

    segs_by_row, any_split = [], False
    for row in rows:
        row = sorted(row, key=lambda i: i["x"])
        h = max(8, sum(i["h"] for i in row) / len(row))
        segs, seg = [], [row[0]]
        for it in row[1:]:
            if it["x"] - seg[-1]["x2"] > max(1.3 * h, 0.02 * width):
                segs.append(seg)
                seg = [it]
            else:
                seg.append(it)
        segs.append(seg)
        any_split |= len(segs) > 1
        segs_by_row.append(segs)

    def seg_line(seg):
        return {
            "text": "  ".join(i["t"] for i in seg),
            "confidence": round(sum(i["c"] for i in seg) / len(seg), 3),
            "bbox": [round(min(i["x"] for i in seg)), round(min(i["y1"] for i in seg)),
                     round(max(i["x2"] for i in seg)), round(max(i["y2"] for i in seg))],
        }

    if not any_split:
        lines = [seg_line(s[0]) for s in segs_by_row]
    else:
        tol = 0.08 * width
        anchors: list[float] = []
        for segs in segs_by_row:
            if len(segs) > 1:
                for s in segs:
                    x = min(i["x"] for i in s)
                    if all(abs(x - a) > tol for a in anchors):
                        anchors.append(x)
        anchors.sort()
        cols: dict[int, list] = {k: [] for k in range(len(anchors))}
        for segs in segs_by_row:
            for s in segs:
                x = min(i["x"] for i in s)
                k = max([j for j, a in enumerate(anchors) if a <= x + tol] or [0])
                cols[k].append(seg_line(s))
        lines = [ln for k in sorted(cols) for ln in sorted(cols[k], key=lambda l: l["bbox"][1])]
    return "\n".join(l["text"] for l in lines), lines


def ocr_structured(img: np.ndarray) -> tuple[str, list[dict]]:
    """OCR -> (text, lines). Handles labels scanned sideways: when most
    detected boxes are tall, the image is also read rotated both ways and
    the reading with the most confident text wins."""
    items = _boxes(img)
    best_items, width = items, img.shape[1]
    tall = sum(1 for i in items if (i["y2"] - i["y1"]) > 1.5 * (i["x2"] - i["x"]) and len(i["t"]) >= 3)
    if not items or tall / max(1, len(items)) > 0.3:
        for code in (cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_90_COUNTERCLOCKWISE):
            rot = cv2.rotate(img, code)
            cand = _boxes(rot)
            if _quality(cand) > _quality(best_items):
                best_items, width = cand, rot.shape[1]
    return _layout(best_items, width)


def decode_barcodes(img: np.ndarray) -> list[str]:
    return [b["value"] for b in decode_barcodes_info(img)]


def fix_vertical_text(text: str) -> str:
    """Rotated words (FROM / TO printed sideways) come out of the PDF as one letter per line:
    'F','R','O','M'  or  'T' then 'O THOMAS ST. JOHN'. Re-join them so the normal anchors match.
    Generic: only touches runs of single-letter lines, never ordinary text."""
    lines = text.split("\n"); out = []; i = 0
    single = lambda s: len(s.strip()) == 1 and s.strip().isalpha()
    while i < len(lines):
        if single(lines[i]):
            j = i
            while j < len(lines) and single(lines[j]): j += 1
            run = "".join(l.strip() for l in lines[i:j])
            if j - i >= 2:                                   # F R O M
                out.append(run); i = j; continue
            nxt = lines[j] if j < len(lines) else ""         # T / "O THOMAS ..." -> "TO THOMAS ..."
            if re.match(r"^[A-Za-z]\s+\S", nxt):
                out.append(lines[i].strip() + nxt.strip()); i = j + 1; continue
        out.append(lines[i]); i += 1
    return "\n".join(out)


def decode_barcodes_info(img: np.ndarray) -> list[dict]:
    import zxingcpp

    found: list[dict] = []

    def run(image):
        try:
            for r in zxingcpp.read_barcodes(image):
                txt = (r.text or "").strip()
                if txt and all(f["value"] != txt for f in found):
                    found.append({"value": txt, "format": str(r.format).split(".")[-1]})
        except Exception as exc:  # noqa: BLE001
            log.warning("barcode decode attempt failed: %s", exc)

    gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY) if img.ndim == 3 else img
    run(gray)
    if not found:  # small / low-contrast barcodes: upscale and binarise
        big = cv2.resize(gray, None, fx=1.6, fy=1.6, interpolation=cv2.INTER_CUBIC)
        run(big)
        run(cv2.adaptiveThreshold(big, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 10))
    return found


def _render(page: "fitz.Page") -> np.ndarray:
    pix = page.get_pixmap(matrix=fitz.Matrix(RENDER_DPI / 72, RENDER_DPI / 72), alpha=False)
    return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)


def _native_lines(page) -> list[dict]:
    """Raw layer for PDFs that have a text layer: every text line with
    its box (confidence 1.0 -- it is the PDF's own text, not OCR)."""
    out = []
    for b in page.get_text("dict").get("blocks", []):
        for ln in b.get("lines", []):
            t = "".join(s.get("text", "") for s in ln.get("spans", [])).strip()
            if t:
                out.append({"text": t, "confidence": 1.0, "bbox": [round(v) for v in ln["bbox"]]})
    return out


def process_file(path: str, content_type: str | None, filename: str) -> list[dict]:
    """Returns one dict per label page: {page, text, barcodes, text_source}."""
    ext = os.path.splitext(filename.lower())[1]
    is_pdf = ext == ".pdf" or (content_type or "").lower() == "application/pdf"
    pages: list[dict] = []

    if is_pdf:
        pdf = fitz.open(path, filetype="pdf")
        for i in range(min(len(pdf), MAX_PAGES)):
            page = pdf[i]
            img = _render(page)
            native = page.get_text("text") or ""
            if len(native.strip()) >= MIN_NATIVE_TEXT_CHARS:
                text, source = fix_vertical_text(native), "pdf-text"
                raw = _native_lines(page)
            else:
                text, raw = ocr_structured(img)
                source = "ocr"
            info = decode_barcodes_info(img)
            pages.append({"page": i + 1, "text": text, "barcodes": [b["value"] for b in info],
                          "barcode_info": info, "raw_lines": raw, "text_source": source})
        if len(pdf) > MAX_PAGES:
            log.warning("%s has %d pages; only the first %d were read", filename, len(pdf), MAX_PAGES)
        pdf.close()
    else:
        data = np.fromfile(path, dtype=np.uint8)
        bgr = cv2.imdecode(data, cv2.IMREAD_COLOR)
        if bgr is None:
            raise ValueError("could not decode image")
        img = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        text, raw = ocr_structured(img)
        info = decode_barcodes_info(img)
        pages.append({"page": 1, "text": text, "barcodes": [b["value"] for b in info],
                      "barcode_info": info, "raw_lines": raw, "text_source": "ocr"})
    return pages
