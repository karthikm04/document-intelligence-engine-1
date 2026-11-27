"""Editable Word copy of an extracted shipping label.

Built from the same JSON the app shows (clean_label), and written GENERICALLY: every section and every key in that JSON
becomes a real Word table row, so a field the reader finds on a new kind of label appears in the Word file without any
change here. Normal paragraphs and real bordered tables only (no floating frames), so it behaves the same in Word,
LibreOffice and Google Docs."""
import re
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, Inches, RGBColor

FONT = "Arial"
HEAD_FILL, LABEL_FILL = "E8ECF1", "F4F6F8"
SECTION_TITLES = {"shipment": "Shipment", "sender": "Sender (from)", "recipient": "Recipient (to)", "package": "Package",
                  "references": "References", "customs": "Customs", "routing": "Routing", "barcodes": "Barcodes",
                  "other_fields": "Other fields printed on the label", "other_text": "Other text on the label", "quality": "Automatic checks"}
ORDER = ["carrier", "shipment", "sender", "recipient", "package", "references", "customs", "routing", "barcodes", "other_fields", "other_text", "quality"]
SKIP = {"export_version", "label_id", "source", "raw_text"}
ACRONYMS = {"id": "ID", "zip": "ZIP", "upc": "UPC", "hs": "HS", "gs1": "GS1", "ocr": "OCR", "ups": "UPS", "usps": "USPS", "dhl": "DHL"}


def pretty(k):
    k = str(k).replace("_", " ").strip()
    return " ".join(ACRONYMS.get(w.lower(), w) for w in (k[:1].upper() + k[1:]).split(" "))


def scalar(v):
    if isinstance(v, bool): return "yes" if v else "no"
    if isinstance(v, float): return f"{v:g}"
    return "" if v is None else str(v)


def flat_text(v):
    """Any JSON value -> readable text (nested dicts become 'key: value' lines, lists become lines)."""
    if isinstance(v, dict):
        return "\n".join(f"{pretty(k)}: {flat_text(x)}" if not isinstance(x, (dict, list)) else f"{pretty(k)}: {flat_text(x).replace(chr(10), '; ')}" for k, x in v.items())
    if isinstance(v, list): return "\n".join(flat_text(x) if not isinstance(x, dict) else "; ".join(f"{pretty(k)}: {scalar(y)}" for k, y in x.items()) for x in v)
    return scalar(v)


def _shade(cell, fill):
    pr = cell._tc.get_or_add_tcPr(); sh = OxmlElement("w:shd")
    sh.set(qn("w:val"), "clear"); sh.set(qn("w:color"), "auto"); sh.set(qn("w:fill"), fill); pr.append(sh)


def _borders(table, color="7F8790", sz=6):
    b = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        e = OxmlElement(f"w:{edge}"); e.set(qn("w:val"), "single"); e.set(qn("w:sz"), str(sz)); e.set(qn("w:space"), "0"); e.set(qn("w:color"), color); b.append(e)
    table._tbl.tblPr.append(b)


def _margins(table):
    m = OxmlElement("w:tblCellMar")
    for k, v in (("top", 40), ("left", 80), ("bottom", 40), ("right", 80)):
        e = OxmlElement(f"w:{k}"); e.set(qn("w:w"), str(v)); e.set(qn("w:type"), "dxa"); m.append(e)
    table._tbl.tblPr.append(m)


def _fixed(table, widths):
    table.autofit = False
    for col, w in zip(table.columns, widths): col.width = Inches(w)
    for row in table.rows:
        for c, w in zip(row.cells, widths): c.width = Inches(w)
    tblPr = table._tbl.tblPr
    for old in tblPr.findall(qn("w:tblW")): tblPr.remove(old)
    tw = OxmlElement("w:tblW"); tw.set(qn("w:w"), str(int(sum(widths) * 1440))); tw.set(qn("w:type"), "dxa"); tblPr.append(tw)


def _put(cell, text, bold=False, size=9, color=None):
    cell.text = ""
    for i, ln in enumerate(str(text).split("\n") or [""]):
        p = cell.paragraphs[0] if i == 0 else cell.add_paragraph()
        p.paragraph_format.space_after = Pt(0); p.paragraph_format.space_before = Pt(0)
        r = p.add_run(ln); r.font.size = Pt(size); r.font.name = FONT; r.bold = bold
        r._element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
        if color: r.font.color.rgb = RGBColor.from_string(color)


def _heading(doc, text):
    p = doc.add_paragraph(); p.paragraph_format.space_before = Pt(10); p.paragraph_format.space_after = Pt(3); p.paragraph_format.keep_with_next = True
    r = p.add_run(text); r.bold = True; r.font.size = Pt(10.5); r.font.name = FONT


def _kv_table(doc, rows, usable):
    rows = [(k, v) for k, v in rows if v not in ("", None)]
    if not rows: return False
    tb = doc.add_table(rows=len(rows), cols=2); tb.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, (k, v) in enumerate(rows):
        _put(tb.cell(i, 0), k, bold=True, size=8.5); _shade(tb.cell(i, 0), LABEL_FILL); _put(tb.cell(i, 1), v)
        cs = OxmlElement("w:cantSplit"); cs.set(qn("w:val"), "true"); tb.rows[i]._tr.get_or_add_trPr().append(cs)
    _borders(tb); _margins(tb); _fixed(tb, [usable * 0.3, usable * 0.7]); return True


def _list_table(doc, items, usable):
    """List of dicts -> one real table whose columns are the union of the keys."""
    cols = list(dict.fromkeys(k for it in items for k in it))
    tb = doc.add_table(rows=1 + len(items), cols=len(cols)); tb.alignment = WD_TABLE_ALIGNMENT.CENTER
    for j, k in enumerate(cols): _put(tb.cell(0, j), pretty(k), bold=True, size=8.5); _shade(tb.cell(0, j), HEAD_FILL)
    for i, it in enumerate(items, 1):
        for j, k in enumerate(cols): _put(tb.cell(i, j), flat_text(it.get(k)), size=8.5)
    _borders(tb); _margins(tb); _fixed(tb, [usable / len(cols)] * len(cols))
    th = OxmlElement("w:tblHeader"); th.set(qn("w:val"), "true"); tb.rows[0]._tr.get_or_add_trPr().append(th)


_TBL_ORDER = {
    "tblPr": ["tblStyle", "tblpPr", "tblOverlap", "bidiVisual", "tblStyleRowBandSize", "tblStyleColBandSize", "tblW", "jc", "tblCellSpacing", "tblInd",
              "tblBorders", "shd", "tblLayout", "tblCellMar", "tblLook", "tblCaption", "tblDescription"],
    "trPr": ["cnfStyle", "divId", "gridBefore", "gridAfter", "wBefore", "wAfter", "cantSplit", "trHeight", "tblHeader", "tblCellSpacing", "jc", "hidden"],
    "tcPr": ["cnfStyle", "tcW", "gridSpan", "hMerge", "vMerge", "tcBorders", "shd", "noWrap", "tcMar", "textDirection", "tcFitText", "vAlign", "hideMark"]}


def _schema_order(doc):
    """Word is strict about child order inside tblPr / trPr / tcPr; sort them into schema order."""
    for tag, order in _TBL_ORDER.items():
        for el in doc.element.body.iter(qn(f"w:{tag}")):
            kids = list(el); rank = lambda k: order.index(k.tag.split("}")[1]) if k.tag.split("}")[1] in order else len(order)
            for k in kids: el.remove(k)
            for k in sorted(kids, key=rank): el.append(k)
    z = doc.settings.element.find(qn("w:zoom"))
    if z is not None and z.get(qn("w:percent")) is None: z.set(qn("w:percent"), "100")


def build_label_docx(label: dict, out_path: str) -> str:
    doc = Document(); sec = doc.sections[0]
    sec.page_width, sec.page_height = Inches(8.5), Inches(11)
    sec.left_margin = sec.right_margin = Inches(0.7); sec.top_margin = sec.bottom_margin = Inches(0.6); usable = 8.5 - 1.4
    st = doc.styles["Normal"]; st.font.name = FONT; st.font.size = Pt(9); st.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)

    carrier = (label.get("carrier") or {}).get("name") or "Shipping"
    t = doc.add_paragraph(); t.alignment = WD_ALIGN_PARAGRAPH.CENTER; t.paragraph_format.space_after = Pt(2)
    r = t.add_run(f"{carrier} shipping label".upper()); r.bold = True; r.font.size = Pt(15); r.font.name = FONT
    src = label.get("source") or {}; q = label.get("quality") or {}
    note = f"Editable copy of {src.get('filename')}" if src.get("filename") else "Editable copy"
    if q.get("status") and q["status"] != "ok": note += f"  -  status: {q['status']} (please review)"
    s = doc.add_paragraph(); s.alignment = WD_ALIGN_PARAGRAPH.CENTER; s.paragraph_format.space_after = Pt(6)
    r = s.add_run(note); r.italic = True; r.font.size = Pt(8); r.font.name = FONT; r.font.color.rgb = RGBColor(0x6B, 0x72, 0x80)

    keys = [k for k in ORDER if k in label] + [k for k in label if k not in ORDER and k not in SKIP]      # unknown future sections still appear
    for k in keys:
        v = label.get(k)
        if v in (None, "", [], {}) or k in SKIP: continue
        if k == "carrier": v = {kk: vv for kk, vv in v.items() if vv not in (None, "")}
        title = SECTION_TITLES.get(k, pretty(k))
        if isinstance(v, dict):
            rows = [(pretty(kk), flat_text(vv)) for kk, vv in v.items()]
            if any(x[1] for x in rows): _heading(doc, title); _kv_table(doc, rows, usable)
        elif isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
            _heading(doc, title); _list_table(doc, v, usable)
        elif isinstance(v, list):
            _heading(doc, title); p = doc.add_paragraph(); p.paragraph_format.space_after = Pt(2)
            rr = p.add_run("\n".join(scalar(x) for x in v)); rr.font.size = Pt(8.5); rr.font.name = FONT
        else:
            _heading(doc, title); doc.add_paragraph(scalar(v))
    _schema_order(doc); doc.save(out_path); return out_path
