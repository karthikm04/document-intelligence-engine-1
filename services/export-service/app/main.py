"""
Export Service
---------------
Turns an uploaded PDF into a real, editable Word doc or PowerPoint —
ONE lightweight PyMuPDF + RapidOCR pass over the PDF, whose result
feeds both builders. Both DOCX and PPTX are built straight from the
original PDF's own layout (not from Docling's restructured output in
docling-service), so both preserve the PDF's page-by-page structure.

  GET /export/{document_id}/docx  -> editable Word doc: real
                                      paragraphs/headings, real
                                      tables, real embedded images,
                                      one Word page-break per PDF
                                      page, with per-page autofit so
                                      text is shrunk to fit rather
                                      than overflowing.

  GET /export/{document_id}/pptx  -> editable PowerPoint: one slide
                                      per PDF page, with real
                                      textboxes placed at each text
                                      line's exact position (font,
                                      size, bold/italic, color all
                                      copied over), real tables, and
                                      real images at their exact
                                      position/size. Fully editable —
                                      not a picture of the page.

Page analysis (text/OCR extraction, table detection, diagram/box
detection, image extraction) runs once per document and is shared by
both builders and by /analyze, via a small cache — requesting DOCX
then PPTX for the same document doesn't re-run the expensive part
twice. Pages are analyzed in parallel across worker processes, since
OCR is the dominant cost on scanned/image-heavy PDFs and pages are
otherwise fully independent of each other.
"""
import base64
import logging
import math
import os
import shutil
import tempfile
import threading
from concurrent.futures import ProcessPoolExecutor, as_completed

import cv2
import fitz  # PyMuPDF
import numpy as np
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pptx import Presentation
from pptx.dml.color import RGBColor as PptxRGBColor
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches as PptxInches
from pptx.util import Pt as PptxPt
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("export-service")

app = FastAPI(title="Doc Pipeline Export Service", version="0.3.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

UPLOAD_DIR = "/data/uploads"
OUTPUT_DIR = "/data/exports"

MAX_ANALYSIS_WORKERS = min(8, max(1, (os.cpu_count() or 2) - 1))
_ocr_engine = None


def get_ocr():
    """Lazily load RapidOCR so the service can boot without waiting
    on model weights, and so a pure-native-text PDF never pays for
    it at all. Each worker process gets its own copy of this global
    the first time it's needed (process pool workers don't share
    memory with the main process or each other)."""
    global _ocr_engine
    if _ocr_engine is None:
        from rapidocr_onnxruntime import RapidOCR

        _ocr_engine = RapidOCR()
    return _ocr_engine


@app.get("/health")
def health():
    return {"status": "ok", "service": "export-service"}


def _uploaded_pdf_path(document_id: str) -> str:
    path = os.path.join(UPLOAD_DIR, document_id)
    if not os.path.exists(path):
        raise HTTPException(
            status_code=404,
            detail=f"No uploaded file found for {document_id}. Was it uploaded via the API Gateway?",
        )
    return path


# =================================================================
# Shared extraction pass
# =================================================================
def clean_font_name(name):
    if not name:
        return "Arial"
    name = str(name)
    if "+" in name:
        name = name.split("+", 1)[1]
    return name.strip() or "Arial"


def pdf_rgb(color):
    try:
        color = int(color)
        return ((color >> 16) & 255, (color >> 8) & 255, color & 255)
    except Exception:
        return (0, 0, 0)


def is_bold(span):
    flags = int(span.get("flags", 0))
    font = str(span.get("font", "")).lower()
    return bool(flags & 16) or "bold" in font or "black" in font or "heavy" in font


def is_italic(span):
    flags = int(span.get("flags", 0))
    font = str(span.get("font", "")).lower()
    return bool(flags & 2) or "italic" in font or "oblique" in font


def block_text(block):
    lines = []
    for line in block.get("lines", []):
        text = "".join(s.get("text", "") for s in line.get("spans", []))
        if text.strip():
            lines.append(text.strip())
    return "\n".join(lines)


def extract_native_blocks(page):
    data = page.get_text("dict")
    blocks = []
    for block in data.get("blocks", []):
        if block.get("type") != 0:
            continue
        lines = []
        for line in block.get("lines", []):
            spans = []
            for span in line.get("spans", []):
                text = span.get("text", "")
                if not text.strip():
                    continue
                spans.append(
                    {
                        "text": text,
                        "bbox": list(span.get("bbox", [0, 0, 0, 0])),
                        "font": span.get("font", "Arial"),
                        "size": float(span.get("size", 10)),
                        "color": span.get("color", 0),
                        "flags": span.get("flags", 0),
                    }
                )
            if spans:
                lines.append({"bbox": list(line.get("bbox", [0, 0, 0, 0])), "spans": spans})
        if lines:
            blocks.append({"bbox": list(block.get("bbox", [0, 0, 0, 0])), "lines": lines})
    return blocks


def render_for_ocr(page):
    pix = page.get_pixmap(matrix=fitz.Matrix(2.0, 2.0), alpha=False)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    if pix.n == 4:
        img = cv2.cvtColor(img, cv2.COLOR_RGBA2RGB)
    return img, pix


def needs_ocr(page, native_blocks):
    native = "\n".join(block_text(b) for b in native_blocks).strip()
    if len(native) >= 30:
        return False
    img, _ = render_for_ocr(page)
    gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
    non_white = np.mean(gray < 245)
    return len(native) < 30 and non_white > 0.015


def extract_ocr_blocks(page):
    img, pix = render_for_ocr(page)
    result, _ = get_ocr()(img)
    blocks = []
    if not result:
        return blocks
    sx = page.rect.width / pix.width
    sy = page.rect.height / pix.height
    for item in result:
        if len(item) < 3:
            continue
        box, text, confidence = item[0], str(item[1]), item[2]
        try:
            confidence = float(confidence)
        except Exception:
            confidence = 1.0
        if confidence < 0.35 or not text.strip():
            continue
        xs = [float(p[0]) for p in box]
        ys = [float(p[1]) for p in box]
        x0, y0, x1, y1 = min(xs) * sx, min(ys) * sy, max(xs) * sx, max(ys) * sy
        height = max(y1 - y0, 8)
        span = {
            "text": text,
            "bbox": [x0, y0, x1, y1],
            "font": "Arial",
            "size": max(8, height * 0.75),
            "color": 0,
            "flags": 0,
        }
        blocks.append({"bbox": [x0, y0, x1, y1], "lines": [{"bbox": [x0, y0, x1, y1], "spans": [span]}]})
    blocks.sort(key=lambda b: (round(b["bbox"][1] / 5), b["bbox"][0]))
    return blocks


def _approximate_cell_bboxes(table_bbox, rows):
    """Fallback when the installed PyMuPDF version doesn't expose
    per-cell boxes: divides the table's outer bbox evenly into a
    rows x cols grid. Less precise than real cell boxes but still
    narrow enough to target one cell without touching the rest of
    the table."""
    tx0, ty0, tx1, ty1 = table_bbox
    n_rows = len(rows)
    n_cols = max((len(r) for r in rows), default=0)
    if not n_rows or not n_cols:
        return []
    row_h = (ty1 - ty0) / n_rows
    col_w = (tx1 - tx0) / n_cols
    grid = []
    for r in range(n_rows):
        row_cells = []
        for c in range(n_cols):
            row_cells.append([
                tx0 + c * col_w, ty0 + r * row_h,
                tx0 + (c + 1) * col_w, ty0 + (r + 1) * row_h,
            ])
        grid.append(row_cells)
    return grid


def detect_tables(page):
    """Detect tables using PyMuPDF's built-in table finder, which
    recognizes both bordered (ruled-line) tables AND borderless
    tables laid out purely with text alignment/whitespace, and
    return each cell's own bbox alongside its text so a single cell
    can be targeted for a scoped edit."""
    try:
        finder = page.find_tables()
    except Exception as exc:  # noqa: BLE001
        log.warning("Table detection failed on a page: %s", exc)
        return []

    tables = []
    for t in finder.tables:
        try:
            rows = t.extract()
        except Exception:
            continue
        if not rows or not any(any((cell or "").strip() for cell in row) for row in rows):
            continue

        n_cols = max((len(r) for r in rows), default=0)
        raw_cells = getattr(t, "cells", None)  # PyMuPDF >=1.23: row-major list of Rects
        if raw_cells and n_cols:
            grid = []
            for r in range(len(rows)):
                row_cells = []
                for c in range(n_cols):
                    idx = r * n_cols + c
                    bbox = raw_cells[idx] if idx < len(raw_cells) else None
                    row_cells.append(list(bbox) if bbox else None)
                grid.append(row_cells)
        else:
            grid = _approximate_cell_bboxes(tuple(t.bbox), rows)

        tables.append({"bbox": tuple(t.bbox), "rows": rows, "cells": grid})
    return tables


MIN_BOX_WIDTH_PT = 20
MIN_BOX_HEIGHT_PT = 12
NODE_CLUSTER_GAP_RATIO = 1.8
MIN_DIAGRAM_IMAGE_WIDTH_PT = 100
MIN_DIAGRAM_IMAGE_HEIGHT_PT = 80


def detect_diagrams(page, blocks, table_bboxes, images):
    """Detects block diagrams / flowcharts built from real PDF vector
    shapes: several box-like shapes connected by thin lines, with text
    sitting inside individual boxes. Each returned diagram includes a
    'nodes' list — one entry per box with its exact bbox and the text
    found inside it — which is what edit features target to rewrite
    one box's label without touching anything else."""
    drawings = page.get_drawings()
    boxes, connectors = [], []
    for drawing in drawings:
        rect = drawing.get("rect")
        if not rect:
            continue
        w, h = abs(rect.x1 - rect.x0), abs(rect.y1 - rect.y0)
        if w >= 20 and h >= 12:
            boxes.append(rect)
        elif (w <= 3 and h >= 8) or (h <= 3 and w >= 8):
            connectors.append(rect)

    if len(boxes) < 3 or len(connectors) < 1:
        return []

    def overlaps_any(b, bboxes):
        return any(
            b.x0 >= bx0 - 2 and b.y0 >= by0 - 2 and b.x1 <= bx1 + 2 and b.y1 <= by1 + 2
            for bx0, by0, bx1, by1 in bboxes
        )

    boxes = [b for b in boxes if not overlaps_any(b, table_bboxes)]
    image_bboxes = [tuple(im["bbox"]) for im in images]
    boxes = [b for b in boxes if not overlaps_any(b, image_bboxes)]
    if len(boxes) < 3:
        return []

    nodes = []
    for box in boxes:
        parts = []
        for block in blocks:
            bx0, by0, bx1, by1 = block["bbox"]
            cx, cy = (bx0 + bx1) / 2, (by0 + by1) / 2
            if box.x0 <= cx <= box.x1 and box.y0 <= cy <= box.y1:
                parts.append(block_text(block))
        nodes.append({"bbox": [box.x0, box.y0, box.x1, box.y1], "text": "\n".join(parts).strip()})

    if sum(1 for n in nodes if n["text"]) < 2:
        return []

    minx = min(b.x0 for b in boxes)
    miny = min(b.y0 for b in boxes)
    maxx = max(b.x1 for b in boxes)
    maxy = max(b.y1 for b in boxes)
    return [{"bbox": [minx, miny, maxx, maxy], "nodes": nodes, "source": "vector"}]


def detect_standalone_boxes(page, blocks, table_bboxes, existing_diagram_bboxes, images):
    """Catches individual rectangular vector boxes (callouts, single
    process boxes, bordered sections) that detect_diagrams() skips
    because they don't form a >=3-box flowchart with connectors.
    Each becomes its own single-node 'box' entry so it's addressable
    through the same page+rect diagram_edits path as real diagrams."""
    drawings = page.get_drawings()
    image_bboxes = [tuple(im["bbox"]) for im in images]

    def overlaps_any(b, bboxes):
        return any(
            b.x0 >= bx0 - 2 and b.y0 >= by0 - 2 and b.x1 <= bx1 + 2 and b.y1 <= by1 + 2
            for bx0, by0, bx1, by1 in bboxes
        )

    seen, result = [], []
    for drawing in drawings:
        rect = drawing.get("rect")
        if not rect:
            continue
        w, h = abs(rect.x1 - rect.x0), abs(rect.y1 - rect.y0)
        if w < MIN_BOX_WIDTH_PT or h < MIN_BOX_HEIGHT_PT:
            continue
        if overlaps_any(rect, table_bboxes) or overlaps_any(rect, image_bboxes):
            continue
        if overlaps_any(rect, existing_diagram_bboxes):
            continue  # already covered by a real flowchart
        rect_list = [rect.x0, rect.y0, rect.x1, rect.y1]

        def _overlap_ratio(a, b):
            ax0, ay0, ax1, ay1 = a
            bx0, by0, bx1, by1 = b
            ix0, iy0 = max(ax0, bx0), max(ay0, by0)
            ix1, iy1 = min(ax1, bx1), min(ay1, by1)
            if ix1 <= ix0 or iy1 <= iy0:
                return 0.0
            inter = (ix1 - ix0) * (iy1 - iy0)
            area_a = max(1.0, (ax1 - ax0) * (ay1 - ay0))
            area_b = max(1.0, (bx1 - bx0) * (by1 - by0))
            return inter / min(area_a, area_b)

        if any(_overlap_ratio(rect_list, s) > 0.7 for s in seen):
            continue  # duplicate from a double-stroked border

        parts = []
        for block in blocks:
            bx0, by0, bx1, by1 = block["bbox"]
            cx, cy = (bx0 + bx1) / 2, (by0 + by1) / 2
            if rect.x0 <= cx <= rect.x1 and rect.y0 <= cy <= rect.y1:
                parts.append(block_text(block))
        text = "\n".join(parts).strip()
        if not text:
            continue

        seen.append(rect_list)
        result.append({"bbox": rect_list, "nodes": [{"bbox": rect_list, "text": text}], "source": "box"})
    return result


def cluster_ocr_boxes_into_nodes(ocr_items):
    """Union-find over OCR word/phrase boxes: two boxes belong to the
    same node if they're within a small gap of each other, merging
    multi-line text inside one flowchart box into a single node."""
    if not ocr_items:
        return []
    heights = [b["bbox"][3] - b["bbox"][1] for b in ocr_items]
    avg_height = sum(heights) / len(heights) if heights else 10
    gap = avg_height * NODE_CLUSTER_GAP_RATIO
    n = len(ocr_items)
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    def close(a, b):
        ax0, ay0, ax1, ay1 = a["bbox"]
        bx0, by0, bx1, by1 = b["bbox"]
        ex0, ey0, ex1, ey1 = ax0 - gap, ay0 - gap, ax1 + gap, ay1 + gap
        return not (bx1 < ex0 or bx0 > ex1 or by1 < ey0 or by0 > ey1)

    for i in range(n):
        for j in range(i + 1, n):
            if close(ocr_items[i], ocr_items[j]):
                union(i, j)

    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(ocr_items[i])

    nodes = []
    for group in groups.values():
        xs0 = min(g["bbox"][0] for g in group)
        ys0 = min(g["bbox"][1] for g in group)
        xs1 = max(g["bbox"][2] for g in group)
        ys1 = max(g["bbox"][3] for g in group)
        group_sorted = sorted(group, key=lambda g: (round(g["bbox"][1] / 5), g["bbox"][0]))
        text = " ".join(g["text"] for g in group_sorted)
        nodes.append({"bbox": [xs0, ys0, xs1, ys1], "text": text})
    return nodes


def detect_image_diagram_nodes(image_info):
    """Most flowcharts in real PDFs are actually pasted-in screenshots
    with no vector geometry at all — invisible to detect_diagrams()
    above. This runs OCR on the image itself and clusters the result
    into node-like text groups instead."""
    x0, y0, x1, y1 = image_info["bbox"]
    disp_w, disp_h = x1 - x0, y1 - y0
    if disp_w < MIN_DIAGRAM_IMAGE_WIDTH_PT or disp_h < MIN_DIAGRAM_IMAGE_HEIGHT_PT:
        return None

    img = cv2.imread(image_info["path"])
    if img is None:
        return None
    h_px, w_px = img.shape[:2]

    try:
        result, _ = get_ocr()(img)
    except Exception:
        return None
    if not result:
        return None

    sx, sy = disp_w / max(1, w_px), disp_h / max(1, h_px)
    ocr_items = []
    for item in result:
        if len(item) < 3:
            continue
        box, text, confidence = item[0], str(item[1]), item[2]
        try:
            confidence = float(confidence)
        except Exception:
            confidence = 1.0
        if confidence < 0.35 or not text.strip():
            continue
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        ocr_items.append(
            {
                "bbox": [x0 + min(xs) * sx, y0 + min(ys) * sy, x0 + max(xs) * sx, y0 + max(ys) * sy],
                "text": text.strip(),
            }
        )

    if len(ocr_items) < 2:
        return None
    nodes = cluster_ocr_boxes_into_nodes(ocr_items)
    if len(nodes) < 2:
        return None

    minx = min(n["bbox"][0] for n in nodes)
    miny = min(n["bbox"][1] for n in nodes)
    maxx = max(n["bbox"][2] for n in nodes)
    maxy = max(n["bbox"][3] for n in nodes)
    return {"bbox": [minx, miny, maxx, maxy], "nodes": nodes, "source": "image_ocr"}

'''
MIN_TABLE_IMAGE_ROWS = 2
MIN_TABLE_IMAGE_COLS = 2
TABLE_ROW_GAP_RATIO = 0.6
TABLE_COL_GAP_RATIO = 1.5
TABLE_MIN_FILL_RATIO = 0.4


def _cluster_1d(values, gap):
    if not values:
        return []
    order = sorted(range(len(values)), key=lambda i: values[i])
    clusters = [[order[0]]]
    for idx in order[1:]:
        if values[idx] - values[clusters[-1][-1]] <= gap:
            clusters[-1].append(idx)
        else:
            clusters.append([idx])
    return clusters


def detect_image_table(image_info):
    x0, y0, x1, y1 = image_info["bbox"]
    disp_w, disp_h = x1 - x0, y1 - y0
    if disp_w < MIN_DIAGRAM_IMAGE_WIDTH_PT or disp_h < MIN_DIAGRAM_IMAGE_HEIGHT_PT:
        return None

    img = cv2.imread(image_info["path"])
    if img is None:
        return None
    h_px, w_px = img.shape[:2]

    try:
        result, _ = get_ocr()(img)
    except Exception:
        return None
    if not result:
        return None

    sx, sy = disp_w / max(1, w_px), disp_h / max(1, h_px)
    items = []
    for item in result:
        if len(item) < 3:
            continue
        box, text, confidence = item[0], str(item[1]), item[2]
        try:
            confidence = float(confidence)
        except Exception:
            confidence = 1.0
        if confidence < 0.35 or not text.strip():
            continue
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        items.append(
            {
                "bbox": [x0 + min(xs) * sx, y0 + min(ys) * sy, x0 + max(xs) * sx, y0 + max(ys) * sy],
                "text": text.strip(),
            }
        )

    if len(items) < 4:
        return None

    heights = [it["bbox"][3] - it["bbox"][1] for it in items]
    avg_height = sum(heights) / len(heights)
    row_gap = avg_height * TABLE_ROW_GAP_RATIO
    col_gap = avg_height * TABLE_COL_GAP_RATIO

    y_centers = [(it["bbox"][1] + it["bbox"][3]) / 2 for it in items]
    row_clusters = _cluster_1d(y_centers, row_gap)
    if len(row_clusters) < MIN_TABLE_IMAGE_ROWS:
        return None

    x_starts = [it["bbox"][0] for it in items]
    col_clusters = _cluster_1d(x_starts, col_gap)
    if len(col_clusters) < MIN_TABLE_IMAGE_COLS:
        return None

    col_clusters.sort(key=lambda idxs: min(x_starts[i] for i in idxs))
    col_starts = [min(x_starts[i] for i in idxs) for idxs in col_clusters]
    col_ends = [max(items[i]["bbox"][2] for i in idxs) for idxs in col_clusters]
    n_cols = len(col_clusters)

    row_clusters.sort(key=lambda idxs: min(y_centers[i] for i in idxs))
    n_rows = len(row_clusters)

    def col_index_for(x_left):
        best_i, best_d = 0, float("inf")
        for i in range(n_cols):
            d = abs(x_left - col_starts[i])
            if d < best_d:
                best_d, best_i = d, i
        return best_i

    rows = [["" for _ in range(n_cols)] for _ in range(n_rows)]
    cells = [[None for _ in range(n_cols)] for _ in range(n_rows)]
    filled = 0

    for r, row_idxs in enumerate(row_clusters):
        row_items = sorted((items[i] for i in row_idxs), key=lambda it: it["bbox"][0])
        for it in row_items:
            c = col_index_for(it["bbox"][0])
            existing = rows[r][c]
            rows[r][c] = (existing + " " + it["text"]).strip() if existing else it["text"]
            if cells[r][c] is None:
                cells[r][c] = list(it["bbox"])
            else:
                cells[r][c] = [
                    min(cells[r][c][0], it["bbox"][0]), min(cells[r][c][1], it["bbox"][1]),
                    max(cells[r][c][2], it["bbox"][2]), max(cells[r][c][3], it["bbox"][3]),
                ]
        filled += sum(1 for v in rows[r] if v)

    fill_ratio = filled / (n_rows * n_cols)
    if fill_ratio < TABLE_MIN_FILL_RATIO:
        return None

    for r in range(n_rows):
        for c in range(n_cols):
            if cells[r][c] is None:
                row_y0 = min(items[i]["bbox"][1] for i in row_clusters[r])
                row_y1 = max(items[i]["bbox"][3] for i in row_clusters[r])
                cells[r][c] = [col_starts[c], row_y0, col_ends[c], row_y1]

    table_bbox = [
        min(col_starts), min(items[i]["bbox"][1] for idxs in row_clusters for i in idxs),
        max(col_ends), max(items[i]["bbox"][3] for idxs in row_clusters for i in idxs),
    ]
    return {"bbox": table_bbox, "rows": rows, "cells": cells, "source": "image_ocr"}'''


def _bbox_overlap_ratio(a, b):
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    ix0, iy0 = max(ax0, bx0), max(ay0, by0)
    ix1, iy1 = min(ax1, bx1), min(ay1, by1)
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    inter = (ix1 - ix0) * (iy1 - iy0)
    area_a = max(1.0, (ax1 - ax0) * (ay1 - ay0))
    area_b = max(1.0, (bx1 - bx0) * (by1 - by0))
    return inter / min(area_a, area_b)


def dedupe_overlapping_blocks(blocks):
    """Some PDFs (often Word exports with auto-numbered headings) place
    two separate text blocks — e.g. a section number and its heading —
    at nearly the same bounding box. Left as-is, that produces visibly
    overlapping textboxes in the PPTX and a spurious extra line in the
    DOCX. When two blocks overlap heavily, merge them into one instead
    of dropping either — keeps both pieces of text, just combined.

    Every candidate is tested against the ORIGINAL seed block's bbox
    (b["bbox"]), never against the group's accumulated union, so this
    can't "walk" across the page merging unrelated blocks."""
    if not blocks:
        return blocks
    kept = []
    consumed = [False] * len(blocks)
    for i, b in enumerate(blocks):
        if consumed[i]:
            continue
        group = [b]
        for j in range(i + 1, len(blocks)):
            if consumed[j]:
                continue
            other = blocks[j]
            if _bbox_overlap_ratio(b["bbox"], other["bbox"]) > 0.5:
                group.append(other)
                consumed[j] = True
        if len(group) == 1:
            kept.append(b)
            continue
        merged_lines = []
        for g in group:
            merged_lines.extend(g["lines"])
        bbox = [
            min(g["bbox"][0] for g in group),
            min(g["bbox"][1] for g in group),
            max(g["bbox"][2] for g in group),
            max(g["bbox"][3] for g in group),
        ]
        kept.append({"bbox": bbox, "lines": merged_lines})
    return kept


def extract_images(page, pdf, page_number, out_dir):
    images = []
    seen = set()
    for info in page.get_images(full=True):
        xref = info[0]
        if xref in seen:
            continue
        seen.add(xref)
        try:
            data = pdf.extract_image(xref)
            ext = data["ext"]
            path = os.path.join(out_dir, f"img_{page_number}_{xref}.{ext}")
            with open(path, "wb") as f:
                f.write(data["image"])
            for rect in page.get_image_rects(xref):
                images.append({"path": path, "bbox": [rect.x0, rect.y0, rect.x1, rect.y1]})
        except Exception:
            pass
    return images


def _analyze_single_page(pdf_path: str, page_index: int, tmp_dir: str):
    """Runs in a worker process — opens its own PyMuPDF handle (fitz
    Document/Page objects can't be shared across processes) and
    analyzes exactly one page: native-or-OCR text blocks, tables (with
    per-cell bboxes), images, and diagram/box detection. Kept as a
    plain module-level function so ProcessPoolExecutor can pickle it."""
    pdf = fitz.open(pdf_path, filetype="pdf")
    page = pdf[page_index]
    page_number = page_index + 1

    native_blocks = extract_native_blocks(page)
    use_ocr = needs_ocr(page, native_blocks)
    blocks = extract_ocr_blocks(page) if use_ocr else native_blocks
    blocks = dedupe_overlapping_blocks(blocks)
    tables = detect_tables(page)
    images = extract_images(page, pdf, page_number, tmp_dir)

    table_bboxes = [t["bbox"] for t in tables]
    diagrams = detect_diagrams(page, blocks, table_bboxes, images)
    if not use_ocr:
        for image_info in images:
            image_diagram = detect_image_diagram_nodes(image_info)
            if image_diagram:
                diagrams.append(image_diagram)
    diagram_bboxes = [d["bbox"] for d in diagrams]

    diagrams += detect_standalone_boxes(page, blocks, table_bboxes, diagram_bboxes, images)

    result = {
        "page_number": page_number,
        "width": page.rect.width,
        "height": page.rect.height,
        "source": "ocr" if use_ocr else "native",
        "blocks": blocks,
        "tables": tables,
        "images": images,
        "diagrams": diagrams,
    }
    pdf.close()
    return result


def analyze_pdf(pdf_path: str, tmp_dir: str):
    """One pass over the PDF: per page, native-or-OCR text blocks, a
    detected table (if any), and extracted images. This is the single
    source both the DOCX and PPTX builders read from. Pages are
    independent of each other, so they're farmed out across a process
    pool — OCR (page-level and per-image) is the dominant cost on a
    scanned/image-heavy PDF, and running every page sequentially on
    one core left the rest of the CPU idle the whole time."""
    pdf = fitz.open(pdf_path, filetype="pdf")
    n_pages = len(pdf)
    pdf.close()

    if n_pages <= 1 or MAX_ANALYSIS_WORKERS <= 1:
        pages = [_analyze_single_page(pdf_path, i, tmp_dir) for i in range(n_pages)]
    else:
        pages = [None] * n_pages
        with ProcessPoolExecutor(max_workers=MAX_ANALYSIS_WORKERS) as pool:
            futures = {pool.submit(_analyze_single_page, pdf_path, i, tmp_dir): i for i in range(n_pages)}
            for future in as_completed(futures):
                i = futures[future]
                try:
                    pages[i] = future.result()
                except Exception as exc:  # noqa: BLE001
                    log.warning("Page %d analysis failed, using empty page: %s", i + 1, exc)
                    pages[i] = {
                        "page_number": i + 1, "width": 612, "height": 792,
                        "source": "error", "blocks": [], "tables": [], "images": [], "diagrams": [],
                    }

    for p in pages:
        log.info(
            "Analyzed page %d/%d (%s) — %d blocks, %d tables, %d images, %d diagrams",
            p["page_number"], n_pages, p["source"], len(p["blocks"]), len(p["tables"]),
            len(p["images"]), len(p["diagrams"]),
        )
    return pages


# =================================================================
# Cached wrapper around analyze_pdf()
# =================================================================
_ANALYSIS_CACHE_DIR = os.path.join(OUTPUT_DIR, "_analysis_cache")
_analysis_cache = {}  # document_id -> (source_mtime, pages)
_analysis_cache_lock = threading.Lock()
_ANALYSIS_CACHE_MAX_ENTRIES = 20


def get_analyzed_pages(document_id: str, pdf_path: str):
    mtime = os.path.getmtime(pdf_path)

    with _analysis_cache_lock:
        cached = _analysis_cache.get(document_id)
        if cached and cached[0] == mtime:
            return cached[1]

    tmp_dir = os.path.join(_ANALYSIS_CACHE_DIR, document_id)
    shutil.rmtree(tmp_dir, ignore_errors=True)
    os.makedirs(tmp_dir, exist_ok=True)

    pages = analyze_pdf(pdf_path, tmp_dir)

    with _analysis_cache_lock:
        _analysis_cache[document_id] = (mtime, pages)
        while len(_analysis_cache) > _ANALYSIS_CACHE_MAX_ENTRIES:
            oldest_id = next(iter(_analysis_cache))
            _analysis_cache.pop(oldest_id, None)
            shutil.rmtree(os.path.join(_ANALYSIS_CACHE_DIR, oldest_id), ignore_errors=True)

    return pages


# =================================================================
# DOCX builder — real paragraphs/headings, real tables, real
# images, one page-break per PDF page, with autofit tuned to shrink
# rather than overflow
# =================================================================
def is_heading(block):
    text = block_text(block).strip()
    if not text:
        return False
    if text[0].islower():
        return False
    if any(marker in text for marker in ("•", "●", "▪", "◦")):
        return False
    spans = [s for line in block["lines"] for s in line["spans"]]
    if not spans:
        return False
    avg_size = sum(s["size"] for s in spans) / len(spans)
    bold_ratio = sum(is_bold(s) for s in spans) / len(spans)
    if len(text) <= 120:
        if avg_size >= 16:
            return True
        if avg_size >= 12 and bold_ratio >= 0.75:
            return True
    return False


def merge_into_paragraphs(blocks):
    if not blocks:
        return blocks

    def font_size(b):
        sizes = [s["size"] for l in b["lines"] for s in l["spans"]]
        return sum(sizes) / len(sizes) if sizes else 10

    sorted_blocks = sorted(blocks, key=lambda b: b["bbox"][1])
    merged = []
    current = None

    for b in sorted_blocks:
        if not block_text(b).strip():
            continue
        if current is None:
            current = {"bbox": list(b["bbox"]), "lines": list(b["lines"])}
            continue

        gap = b["bbox"][1] - current["bbox"][3]
        size_cur, size_b = font_size(current), font_size(b)
        same_size = abs(size_cur - size_b) < 1.5
        left_aligned = abs(b["bbox"][0] - current["bbox"][0]) < 15
        line_height = size_cur * 1.5
        close_enough = gap < line_height
        neither_heading = not is_heading(current) and not is_heading(b)

        if same_size and left_aligned and close_enough and neither_heading:
            current["lines"].extend(b["lines"])
            current["bbox"] = [
                min(current["bbox"][0], b["bbox"][0]),
                current["bbox"][1],
                max(current["bbox"][2], b["bbox"][2]),
                b["bbox"][3],
            ]
        else:
            merged.append(current)
            current = {"bbox": list(b["bbox"]), "lines": list(b["lines"])}

    if current is not None:
        merged.append(current)
    return merged


# Autofit tuning: these three constants control how aggressively text
# gets shrunk to keep each PDF page's content on roughly one Word
# page instead of spilling over.
#   - CHARS_PER_PT_WIDTH lowered (0.50 -> 0.42): assumes FEWER
#     characters fit per line at a given width, so the height
#     estimate comes out larger -> triggers more shrinking sooner.
#   - MIN_FONT_SCALE lowered (0.55 -> 0.35): allows text to shrink
#     much further before giving up, instead of stopping at a size
#     that still overflows a dense page.
#   - EXTRA_SHRINK is a flat multiplier applied on top of the
#     computed autofit scale, for a directly adjustable "make
#     everything smaller" knob independent of the estimation math.
CHARS_PER_PT_WIDTH = 0.42
AUTOFIT_LINE_SPACING = 1.15
MIN_FONT_SCALE = 0.35
MIN_FONT_PT = 6
EXTRA_SHRINK = 0.85


def estimate_text_height_pt(text, font_size_pt, content_width_pt):
    if not text.strip():
        return 0
    chars_per_line = max(10, content_width_pt / (font_size_pt * CHARS_PER_PT_WIDTH))
    total_lines = sum(
        math.ceil(max(1, len(raw_line)) / chars_per_line) for raw_line in text.split("\n")
    )
    return total_lines * font_size_pt * AUTOFIT_LINE_SPACING


def estimate_table_height_pt(rows, font_size_pt, content_width_pt):
    n_rows = len(rows)
    n_cols = max((len(r) for r in rows), default=1) or 1
    col_width_pt = content_width_pt / n_cols
    row_height = font_size_pt * AUTOFIT_LINE_SPACING + 6
    all_cells = [c for row in rows for c in row if c]
    avg_cell_len = (sum(len(c) for c in all_cells) / len(all_cells)) if all_cells else 0
    chars_per_cell_line = max(8, col_width_pt / (font_size_pt * CHARS_PER_PT_WIDTH))
    extra_lines = max(0, math.ceil(avg_cell_len / chars_per_cell_line) - 1)
    row_height += extra_lines * font_size_pt * AUTOFIT_LINE_SPACING
    return n_rows * row_height


def estimate_image_height_pt(image, max_width_pt):
    x0, y0, x1, y1 = image["bbox"]
    width_pt, height_pt = max(1, x1 - x0), max(1, y1 - y0)
    if width_pt > max_width_pt:
        height_pt *= max_width_pt / width_pt
    return height_pt


def estimate_page_height_pt(text_blocks, tables, images, font_scale, content_width_pt):
    total = 0
    base_size = 11 * font_scale
    for block in text_blocks:
        size = (base_size * 1.4) if is_heading(block) else base_size
        total += estimate_text_height_pt(block_text(block), size, content_width_pt) + 6 * font_scale
    for table in tables:
        total += estimate_table_height_pt(table["rows"], max(MIN_FONT_PT, 10 * font_scale), content_width_pt) + 10
    for image in images:
        total += estimate_image_height_pt(image, content_width_pt) + 8
    return total


def compute_autofit_scale(text_blocks, tables, images, available_height_pt, content_width_pt):
    scale = 1.0
    for _ in range(8):
        estimated = estimate_page_height_pt(text_blocks, tables, images, scale, content_width_pt)
        if estimated <= available_height_pt or scale <= MIN_FONT_SCALE:
            break
        ratio = available_height_pt / max(1, estimated)
        scale = max(MIN_FONT_SCALE, scale * max(0.5, ratio))
    scale = max(scale * EXTRA_SHRINK, MIN_FONT_SCALE)
    return scale


DOCX_TOP_BOTTOM_MARGIN_IN = 0.65
DOCX_SIDE_MARGIN_IN = 0.7


def build_docx(pages, out_path: str):
    doc = Document()

    normal = doc.styles["Normal"]
    normal.font.name = "Arial"
    normal.font.size = Pt(11)
    normal.paragraph_format.widow_control = True

    first_page = pages[0]
    section = doc.sections[0]
    section.page_width = Pt(first_page["width"])
    section.page_height = Pt(first_page["height"])
    section.top_margin = Inches(DOCX_TOP_BOTTOM_MARGIN_IN)
    section.bottom_margin = Inches(DOCX_TOP_BOTTOM_MARGIN_IN)
    section.left_margin = Inches(DOCX_SIDE_MARGIN_IN)
    section.right_margin = Inches(DOCX_SIDE_MARGIN_IN)

    content_width_pt = first_page["width"] - 2 * DOCX_SIDE_MARGIN_IN * 72
    available_height_pt = first_page["height"] - 2 * DOCX_TOP_BOTTOM_MARGIN_IN * 72

    for i, page in enumerate(pages):
        tables = page.get("tables") or []
        table_bboxes = [t["bbox"] for t in tables]

        def in_any_table(block):
            bx0, by0, bx1, by1 = block["bbox"]
            cx, cy = (bx0 + bx1) / 2, (by0 + by1) / 2
            for tx0, ty0, tx1, ty1 in table_bboxes:
                if tx0 <= cx <= tx1 and ty0 <= cy <= ty1:
                    return True
            return False

        non_table_blocks = [b for b in page["blocks"] if not in_any_table(b)]

        scale = compute_autofit_scale(
            non_table_blocks, tables, page["images"], available_height_pt, content_width_pt
        )

        # Build one combined list of page elements (paragraphs, tables,
        # images), each tagged with its vertical position on the PDF
        # page, and emit them in that order. Emitting all text, then
        # all tables, then all images -- as three separate loops --
        # was the bug: a PDF page laid out as text/image/text came out
        # as text/text/image in the DOCX, since insertion order never
        # matched reading order.
        page_items = []
        for block in merge_into_paragraphs(non_table_blocks):
            if block_text(block).strip():
                page_items.append(("paragraph", block["bbox"][1], block))
        for table in tables:
            page_items.append(("table", table["bbox"][1], table))
        for image in page["images"]:
            page_items.append(("image", image["bbox"][1], image))
        page_items.sort(key=lambda item: item[1])

        for kind, _, item in page_items:
            if kind == "paragraph":
                block = item
                text = block_text(block)
                spans = [s for line in block["lines"] for s in line["spans"]]
                avg_size = (sum(s["size"] for s in spans) / len(spans)) if spans else 11
                bold = is_bold(spans[0]) if spans else False

                p = doc.add_paragraph()
                p.paragraph_format.space_after = Pt(max(2, 6 * scale))

                if is_heading(block):
                    p.style = "Heading 2"
                    p.paragraph_format.keep_with_next = True
                    run = p.add_run(text.replace("\n", " "))
                    run.font.size = Pt(max(MIN_FONT_PT + 2, avg_size * scale * 1.15))
                else:
                    run = p.add_run(text.replace("\n", " "))
                    run.font.size = Pt(max(MIN_FONT_PT, avg_size * scale))
                    run.bold = bold

                run.font.name = "Arial"

            elif kind == "table":
                table = item
                rows = table["rows"]
                n_rows = len(rows)
                n_cols = max((len(r) for r in rows), default=0)
                if not (0 < n_rows <= 200 and 0 < n_cols <= 30):
                    continue

                docx_table = doc.add_table(rows=n_rows, cols=n_cols)
                docx_table.style = "Table Grid"
                docx_table.alignment = WD_TABLE_ALIGNMENT.CENTER
                for r, row in enumerate(rows):
                    for c in range(n_cols):
                        cell_text = row[c] if c < len(row) and row[c] else ""
                        cell = docx_table.cell(r, c)
                        cell.text = cell_text
                        for para in cell.paragraphs:
                            for run in para.runs:
                                run.font.size = Pt(max(MIN_FONT_PT, 10 * scale))
                doc.add_paragraph()

            elif kind == "image":
                image = item
                try:
                    x0, y0, x1, y1 = image["bbox"]
                    width_in = max(0.4, min((x1 - x0) / 72 * scale, 6.5))
                    p = doc.add_paragraph()
                    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    p.add_run().add_picture(image["path"], width=Inches(width_in))
                except Exception as exc:  # noqa: BLE001
                    log.warning("Skipping image on page %d: %s", page["page_number"], exc)

        if i < len(pages) - 1:
            doc.add_page_break()

    doc.save(out_path)


# =================================================================
# PPTX builder — UNCHANGED, still one slide per page, real
# positioned/editable textboxes, real tables, real images
# =================================================================
def dedupe_overlapping_spans(spans):
    if not spans:
        return spans
    kept = []
    consumed = [False] * len(spans)
    for i, s in enumerate(spans):
        if consumed[i]:
            continue
        group = [s]
        for j in range(i + 1, len(spans)):
            if consumed[j]:
                continue
            other = spans[j]
            if _bbox_overlap_ratio(s["bbox"], other["bbox"]) > 0.5:
                group.append(other)
                consumed[j] = True
        if len(group) == 1:
            kept.append(s)
        else:
            group.sort(key=lambda g: g["bbox"][0])
            bbox = [
                min(g["bbox"][0] for g in group),
                min(g["bbox"][1] for g in group),
                max(g["bbox"][2] for g in group),
                max(g["bbox"][3] for g in group),
            ]
            combined_text = " ".join(g["text"].strip() for g in group if g["text"].strip())
            base = max(group, key=lambda g: len(g["text"]))
            merged_span = dict(base)
            merged_span["text"] = combined_text
            merged_span["bbox"] = bbox
            kept.append(merged_span)
    return kept


def add_pptx_text(slide, span):
    x0, y0, x1, y1 = span["bbox"]
    width_pt = max(1, (x1 - x0) * 1.15)
    height_pt = max(1, (y1 - y0) * 1.15)
    shape = slide.shapes.add_textbox(
        PptxInches(x0 / 72),
        PptxInches(y0 / 72),
        PptxInches(width_pt / 72),
        PptxInches(height_pt / 72),
    )
    tf = shape.text_frame
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = MSO_ANCHOR.TOP
    tf.word_wrap = False
    paragraph = tf.paragraphs[0]
    paragraph.alignment = PP_ALIGN.LEFT
    run = paragraph.add_run()
    run.text = span["text"]
    run.font.name = clean_font_name(span.get("font"))
    run.font.size = PptxPt(max(1, span.get("size", 10)))
    run.font.bold = is_bold(span)
    run.font.italic = is_italic(span)
    r, g, b = pdf_rgb(span.get("color", 0))
    run.font.color.rgb = PptxRGBColor(r, g, b)


def build_pptx(pages, out_path: str):
    prs = Presentation()
    while len(prs.slides._sldIdLst):
        prs.slides._sldIdLst.remove(prs.slides._sldIdLst[0])

    first = pages[0]
    width_in = min(56, first["width"] / 72)
    height_in = min(56, first["height"] / 72)
    prs.slide_width = PptxInches(width_in)
    prs.slide_height = PptxInches(height_in)
    blank_layout = prs.slide_layouts[6]

    for page in pages:
        slide = prs.slides.add_slide(blank_layout)

        tables = page.get("tables") or []
        table_bboxes = [t["bbox"] for t in tables]

        def in_any_table(span):
            sx0, sy0, sx1, sy1 = span["bbox"]
            scx, scy = (sx0 + sx1) / 2, (sy0 + sy1) / 2
            for tx0, ty0, tx1, ty1 in table_bboxes:
                if tx0 <= scx <= tx1 and ty0 <= scy <= ty1:
                    return True
            return False

        all_spans = [
            span
            for block in page["blocks"]
            for line in block["lines"]
            for span in line["spans"]
            if not in_any_table(span)
        ]
        for span in dedupe_overlapping_spans(all_spans):
            add_pptx_text(slide, span)

        for table in tables:
            rows_data = table["rows"]
            n_rows = len(rows_data)
            n_cols = max((len(r) for r in rows_data), default=0)
            if not (0 < n_rows <= 200 and 0 < n_cols <= 30):
                continue

            tx0, ty0, tx1, ty1 = table["bbox"]
            shape = slide.shapes.add_table(
                n_rows, n_cols,
                PptxInches(tx0 / 72), PptxInches(ty0 / 72),
                PptxInches(max(1, tx1 - tx0) / 72), PptxInches(max(1, ty1 - ty0) / 72),
            )
            pptx_table = shape.table
            for r, row in enumerate(rows_data):
                for c in range(n_cols):
                    cell_text = row[c] if c < len(row) and row[c] else ""
                    pptx_table.cell(r, c).text = cell_text

        for image in page["images"]:
            x0, y0, x1, y1 = image["bbox"]
            try:
                slide.shapes.add_picture(
                    image["path"],
                    PptxInches(x0 / 72), PptxInches(y0 / 72),
                    width=PptxInches((x1 - x0) / 72), height=PptxInches((y1 - y0) / 72),
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("Skipping image on page %d: %s", page["page_number"], exc)

    prs.save(out_path)


# =================================================================
# PDF editing — find/replace, rotate/reorder/delete pages, swap
# images, and scoped edits to one table cell or diagram node.
# UNCHANGED.
# =================================================================
def _apply_scoped_text_edit(src, page_num, rect_vals, find_text, replace_text):
    idx = page_num - 1
    if not (0 <= idx < len(src)):
        return
    page = src[idx]
    clip_rect = fitz.Rect(*rect_vals)

    matches = page.search_for(find_text, clip=clip_rect) if find_text else [clip_rect]
    if not matches:
        return

    for rect in matches:
        page.add_redact_annot(rect, fill=(1, 1, 1))
    page.apply_redactions()

    font_size = max(6, clip_rect.height * 0.65)
    page.insert_textbox(clip_rect, replace_text, fontsize=font_size, color=(0, 0, 0), align=0)


def apply_pdf_edits(input_path: str, output_path: str, edits: dict):
    src = fitz.open(input_path, filetype="pdf")

    find_replace = edits.get("find_replace") or []
    rotate_pages = edits.get("rotate_pages") or {}
    page_order = edits.get("page_order")
    replace_images = edits.get("replace_images") or []
    cell_edits = edits.get("cell_edits") or []
    diagram_edits = edits.get("diagram_edits") or []

    if find_replace:
        for page in src:
            pending = []
            for find_text, replace_text in find_replace:
                if not find_text:
                    continue
                for rect in page.search_for(find_text):
                    page.add_redact_annot(rect, fill=(1, 1, 1))
                    pending.append((rect, replace_text))
            if pending:
                page.apply_redactions()
                for rect, replace_text in pending:
                    font_size = max(6, rect.height * 0.65)
                    page.insert_textbox(rect, replace_text, fontsize=font_size, color=(0, 0, 0), align=0)

    for cell in cell_edits:
        page_num, rect_vals = cell.get("page"), cell.get("rect")
        if page_num and rect_vals:
            _apply_scoped_text_edit(src, page_num, rect_vals, cell.get("find"), cell.get("replace", ""))
    for diagram_edit in diagram_edits:
        page_num, rect_vals = diagram_edit.get("page"), diagram_edit.get("rect")
        if page_num and rect_vals:
            _apply_scoped_text_edit(
                src, page_num, rect_vals, diagram_edit.get("find"), diagram_edit.get("replace", "")
            )

    for repl in replace_images:
        page_num = repl.get("page")
        image_index = repl.get("image_index", 0)
        new_image_path = repl.get("new_image_path")
        if not page_num or not new_image_path:
            continue
        idx = page_num - 1
        if not (0 <= idx < len(src)):
            continue
        page = src[idx]
        images_on_page = page.get_images(full=True)
        if not (0 <= image_index < len(images_on_page)):
            log.warning(
                "Image replace: page %d has %d image(s), index %d out of range",
                page_num, len(images_on_page), image_index,
            )
            continue
        xref = images_on_page[image_index][0]
        try:
            src.replace_image(xref, filename=new_image_path)
        except Exception as exc:  # noqa: BLE001
            log.warning("Image replace failed on page %d: %s", page_num, exc)

    for page_num, degrees in rotate_pages.items():
        idx = int(page_num) - 1
        if 0 <= idx < len(src):
            src[idx].set_rotation(int(degrees) % 360)

    if page_order:
        zero_indexed = [p - 1 for p in page_order if 1 <= p <= len(src)]
        if zero_indexed:
            src.select(zero_indexed)

    src.save(output_path)
    src.close()


class FindReplaceItem(BaseModel):
    find: str
    replace: str


class ScopedEditItem(BaseModel):
    page: int
    rect: list[float]
    find: str | None = None
    replace: str = ""


class ReplaceImageItem(BaseModel):
    page: int
    image_index: int = 0
    image_base64: str


class EditRequest(BaseModel):
    find_replace: list[FindReplaceItem] = []
    rotate_pages: dict[str, int] = {}
    page_order: list[int] | None = None
    replace_images: list[ReplaceImageItem] = []
    cell_edits: list[ScopedEditItem] = []
    diagram_edits: list[ScopedEditItem] = []


class TableInfo(BaseModel):
    bbox: list[float]
    rows: list[list[str | None]]
    cells: list[list[list[float] | None]] = []


class DiagramNode(BaseModel):
    bbox: list[float]
    text: str


class DiagramInfo(BaseModel):
    bbox: list[float]
    nodes: list[DiagramNode]
    source: str


class PageAnalysis(BaseModel):
    page_number: int
    width: float
    height: float
    tables: list[TableInfo]
    diagrams: list[DiagramInfo]
    image_count: int


@app.get("/analyze/{document_id}", response_model=list[PageAnalysis])
def analyze_document(document_id: str):
    pdf_path = _uploaded_pdf_path(document_id)
    pages = get_analyzed_pages(document_id, pdf_path)
    return [
        PageAnalysis(
            page_number=p["page_number"],
            width=p["width"],
            height=p["height"],
            tables=[TableInfo(bbox=list(t["bbox"]), rows=t["rows"], cells=t.get("cells", [])) for t in p["tables"]],
            diagrams=[
                DiagramInfo(
                    bbox=d["bbox"],
                    nodes=[DiagramNode(**n) for n in d["nodes"]],
                    source=d["source"],
                )
                for d in p["diagrams"]
            ],
            image_count=len(p["images"]),
        )
        for p in pages
    ]


@app.post("/edit/{document_id}/pdf")
def edit_pdf(document_id: str, edits: EditRequest):
    pdf_path = _uploaded_pdf_path(document_id)
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    edits_dict = {
        "find_replace": [(item.find, item.replace) for item in edits.find_replace],
        "rotate_pages": edits.rotate_pages,
        "page_order": edits.page_order,
        "cell_edits": [item.model_dump() for item in edits.cell_edits],
        "diagram_edits": [item.model_dump() for item in edits.diagram_edits],
        "replace_images": [],
    }

    with tempfile.TemporaryDirectory() as tmp_dir:
        for item in edits.replace_images:
            try:
                image_bytes = base64.b64decode(item.image_base64)
            except Exception as exc:  # noqa: BLE001
                raise HTTPException(status_code=400, detail=f"Invalid base64 image data: {exc}") from exc
            img_path = os.path.join(tmp_dir, f"replace_{item.page}_{item.image_index}.png")
            with open(img_path, "wb") as f:
                f.write(image_bytes)
            edits_dict["replace_images"].append(
                {"page": item.page, "image_index": item.image_index, "new_image_path": img_path}
            )

        out_path = os.path.join(OUTPUT_DIR, f"{document_id}_edited.pdf")
        apply_pdf_edits(pdf_path, out_path, edits_dict)

    log.info("Applied PDF edits for %s", document_id)
    return FileResponse(out_path, media_type="application/pdf", filename=f"{document_id}_edited.pdf")


# =================================================================
# Endpoints
# =================================================================
@app.get("/export/{document_id}/pdf")
def export_pdf(document_id: str):
    """Serves the original uploaded PDF back as a download -- no
    conversion, so it's instant. A PDF itself isn't click-to-edit in
    any browser (Edge/Chrome only view it); to actually change its
    content use the DOCX/PPTX exports, or POST /edit/{id}/pdf for
    programmatic edits (find/replace, rotate, reorder, swap images)."""
    pdf_path = _uploaded_pdf_path(document_id)
    return FileResponse(
        pdf_path,
        media_type="application/pdf",
        filename=f"{document_id}.pdf",
    )


@app.get("/export/{document_id}/docx")
def export_docx(document_id: str):
    pdf_path = _uploaded_pdf_path(document_id)
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    pages = get_analyzed_pages(document_id, pdf_path)
    out_path = os.path.join(OUTPUT_DIR, f"{document_id}.docx")
    build_docx(pages, out_path)
    log.info("Built docx for %s (%d pages)", document_id, len(pages))
    return FileResponse(
        out_path,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename=f"{document_id}.docx",
    )


@app.get("/export/{document_id}/pptx")
def export_pptx(document_id: str):
    pdf_path = _uploaded_pdf_path(document_id)
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    pages = get_analyzed_pages(document_id, pdf_path)
    out_path = os.path.join(OUTPUT_DIR, f"{document_id}.pptx")
    build_pptx(pages, out_path)
    log.info("Built pptx for %s (%d slides)", document_id, len(pages))
    return FileResponse(
        out_path,
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        filename=f"{document_id}.pptx",
    )