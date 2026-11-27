"""
Layout-faithful DOCX for forms
------------------------------
The standard builder (build_docx in main.py) writes text as flowing paragraphs, which is right for
reports but destroys a form: boxes, columns, barcodes and spacing are lost. For documents that look
like forms this module rebuilds each PDF page as a Word page of the same size:

  * every line of text becomes a real, editable Word paragraph placed at its exact position
    (absolute frame), with the original font, size, bold/italic and colour;
  * the boxes, rules, shading, barcodes and images sit behind the text as a background picture
    (the page rendered with its text removed).

Lives in the forms service only. It is not wired into the PDF -> DOCX / PPTX export.
"""
import io
import re

import fitz  # PyMuPDF
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt


BG_DPI = 150

_FONT_MAP = (
    (("helvetica", "arial", "liberationsans", "dejavusans"), "Arial"),
    (("times", "liberationserif"), "Times New Roman"),
    (("courier", "liberationmono"), "Courier New"),
    (("calibri",), "Calibri"),
    (("verdana",), "Verdana"),
    (("tahoma",), "Tahoma"),
)


def _font(name):
    n = str(name or "")
    if "+" in n:
        n = n.split("+", 1)[1]
    key = re.sub(r"[^a-z]", "", n.lower())
    for keys, mapped in _FONT_MAP:
        if any(k in key for k in keys):
            return mapped
    return re.split(r"[-,]", n)[0] or "Arial"


def _rgb(color):
    c = int(color or 0)
    return "%02X%02X%02X" % ((c >> 16) & 255, (c >> 8) & 255, c & 255)


def _is_bold(span):
    f = str(span.get("font", "")).lower()
    return bool(int(span.get("flags", 0)) & 16) or any(w in f for w in ("bold", "black", "heavy"))


def _is_italic(span):
    f = str(span.get("font", "")).lower()
    return bool(int(span.get("flags", 0)) & 2) or "italic" in f or "oblique" in f


def _twips(pt):
    return int(round(pt * 20))


def _frame_paragraph(doc, line, spans, page_w=None):
    x0, y0, x1, y1 = line["bbox"]
    h = max(y1 - y0, 6.0)
    w = (x1 - x0) * 1.12 + 6.0          # headroom so a slightly wider substitute font never wraps
    if page_w:                           # a frame wider than the page gets pushed left by Word, so keep it inside
        w = min(w, max(page_w - x0 - 0.5, x1 - x0))
    p = doc.add_paragraph()
    pPr = p._p.get_or_add_pPr()
    frame = OxmlElement("w:framePr")
    for k, v in (("w", _twips(w)), ("h", _twips(h)), ("hRule", "atLeast"), ("hSpace", 0), ("vSpace", 0), ("wrap", "around"),
                 ("vAnchor", "page"), ("hAnchor", "page"), ("x", _twips(x0)), ("y", _twips(y0))):
        frame.set(qn("w:" + k), str(v))
    pPr.insert(0, frame)
    sp = OxmlElement("w:spacing")
    for k, v in (("before", 0), ("after", 0), ("line", _twips(h)), ("lineRule", "exact")):
        sp.set(qn("w:" + k), str(v))
    pPr.append(sp)
    for s in spans:
        from .geom import fix_text
        text = fix_text(s["text"])
        if not text:
            continue
        r = p.add_run(text)
        r.font.name = _font(s.get("font"))
        r._element.rPr.rFonts.set(qn("w:eastAsia"), _font(s.get("font")))
        r.font.size = Pt(max(float(s.get("size", 10)), 1.0))
        r.font.bold = _is_bold(s) or None
        r.font.italic = _is_italic(s) or None
        rgb = _rgb(s.get("color", 0))
        if rgb != "000000":
            color = OxmlElement("w:color")
            color.set(qn("w:val"), rgb)
            r._element.rPr.append(color)
    return p


def _background(doc, png, width_pt, height_pt, first):
    p = doc.add_paragraph()
    if not first:
        p.paragraph_format.page_break_before = True
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    run = p.add_run()
    run.add_picture(io.BytesIO(png), width=Pt(width_pt), height=Pt(height_pt))
    drawing = run._element.find(qn("w:drawing"))
    inline = drawing.find(qn("wp:inline"))
    anchor = OxmlElement("wp:anchor")
    for k, v in (("distT", 0), ("distB", 0), ("distL", 0), ("distR", 0), ("simplePos", 0), ("relativeHeight", 0),
                 ("behindDoc", 1), ("locked", 1), ("layoutInCell", 1), ("allowOverlap", 1)):
        anchor.set(k, str(v))
    sp = OxmlElement("wp:simplePos"); sp.set("x", "0"); sp.set("y", "0"); anchor.append(sp)
    for tag in ("wp:positionH", "wp:positionV"):
        pos = OxmlElement(tag); pos.set("relativeFrom", "page")
        off = OxmlElement("wp:posOffset"); off.text = "0"; pos.append(off); anchor.append(pos)
    anchor.append(inline.find(qn("wp:extent")))
    eff = OxmlElement("wp:effectExtent")
    for k in ("l", "t", "r", "b"):
        eff.set(k, "0")
    anchor.append(eff)
    anchor.append(OxmlElement("wp:wrapNone"))
    anchor.append(inline.find(qn("wp:docPr")))
    anchor.append(inline.find(qn("wp:cNvGraphicFramePr")))
    anchor.append(inline.find(qn("a:graphic")))
    drawing.replace(inline, anchor)


def _covered_spans(page):
    """Text that is drawn but then hidden by a later filled shape (e.g. a white box over an old title).
    Returns [(bbox, normalised text)] so those spans can be left out of the Word page, as they are not visible."""
    covered = []
    try:
        fills = [(d["seqno"], d["rect"]) for d in page.get_drawings()
                 if d.get("fill") is not None and (d.get("fill_opacity") is None or d["fill_opacity"] >= 0.95)]
        for t in page.get_texttrace():
            if t.get("opacity", 1) < 0.05 or t.get("type") == 3:
                hidden = True
            else:
                bb = fitz.Rect(t["bbox"])
                area = bb.get_area() or 1
                hidden = any(seq > t["seqno"] and (bb & r).get_area() / area >= 0.9 for seq, r in fills)
            if hidden:
                txt = "".join(chr(c[0]) for c in t["chars"])
                covered.append((fitz.Rect(t["bbox"]), re.sub(r"\s+", "", txt).lower()))
    except Exception:
        pass
    return covered


def _horizontal_lines(page):
    """Lines of horizontal text with their spans. Rotated text is left in the background picture."""
    covered = _covered_spans(page)

    def is_covered(span):
        txt = re.sub(r"\s+", "", span.get("text", "")).lower()
        if not txt:
            return False
        c = fitz.Rect(span["bbox"])
        return any(abs(c.x0 - r.x0) < 3 and abs(c.y0 - r.y0) < 4 and txt == t for r, t in covered)

    out = []
    for b in page.get_text("dict").get("blocks", []):
        if b.get("type") != 0:
            continue
        for ln in b.get("lines", []):
            dx, dy = ln.get("dir", (1, 0))
            spans = [s for s in ln.get("spans", []) if (s.get("text", "").strip() or s.get("text")) and not is_covered(s)]
            if abs(dy) > 0.3 or not any(s["text"].strip() for s in spans):
                continue
            out.append({"bbox": ln["bbox"], "spans": spans})
    return out


def build_docx_layout(pdf_path, out_path):
    src = fitz.open(pdf_path)
    doc = Document()
    first = src[0].rect
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Pt(first.width), Pt(first.height)
    sec.left_margin = sec.right_margin = sec.top_margin = sec.bottom_margin = Pt(0)
    sec.header_distance = sec.footer_distance = Pt(0)
    doc.styles["Normal"].paragraph_format.space_after = Pt(0)

    for i in range(len(src)):
        page = src[i]
        lines = _horizontal_lines(page)
        bg = fitz.open(pdf_path)[i]                       # a private copy: never touches the original file
        for ln in lines:
            r = fitz.Rect(ln["bbox"])
            bg.add_redact_annot(r, fill=False, cross_out=False)
        bg.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
        png = bg.get_pixmap(dpi=BG_DPI, alpha=False).tobytes("png")
        # Word anchors a frame to the ordinary paragraph that FOLLOWS it, so a page's frames go first and
        # that page's background paragraph (which carries the page break) comes last.
        for ln in lines:
            _frame_paragraph(doc, ln, ln["spans"], page.rect.width)
        _background(doc, png, page.rect.width, page.rect.height, first=(i == 0))
    doc.save(out_path)
    return out_path
