"""Editable Word copy of a form: normal paragraphs and REAL bordered tables (no floating frames, no background picture),
so it opens and edits the same in Word, LibreOffice and Google Docs.

It is built from what the reader extracted (header, parties, items, totals) plus any long printed text the reader did not
map to a field (declarations, notes), so nothing important is dropped. It is a clean structured copy, not a pixel copy:
for the exact look use the layout replica (docx_layout.py)."""
import re
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, Inches, RGBColor

FONT = "Arial"
HEAD_FILL = "E8ECF1"
LABEL_FILL = "F4F6F8"

HEADER_LABELS = {"waybill": "Waybill / Tracking No.", "shipment_id": "Shipment ID", "invoice_no": "Invoice No.", "ship_date": "Date",
                 "po_no": "PO No.", "payment_terms": "Payment terms", "bill_of_lading": "Bill of lading", "purpose": "Reason for export",
                 "incoterm": "Terms of sale (Incoterm)", "currency": "Currency", "relationship": "Parties to transaction"}
TOTAL_LABELS = {"line_total": "Invoice line total", "discount": "Discount / rebate", "subtotal": "Invoice sub-total", "freight": "Freight",
                "insurance": "Insurance", "packing": "Packing", "handling": "Handling", "tax": "Tax", "other": "Other", "total": "Total invoice amount",
                "packages": "Total number of packages", "units": "Total units", "weight": "Total weight", "net_weight": "Net weight",
                "gross_weight": "Gross weight"}
PARTY_ROWS = [("company", "Company"), ("contact", "Contact name"), ("address", "Address"), ("country", "Country"),
              ("phone", "Phone"), ("email", "Email"), ("tax_id", "Tax ID / VAT"), ("eori", "EORI")]
PARTY_TITLES = {"exporter": "Exporter / From", "consignee": "Consignee / Ship to", "importer": "Sold to / Importer"}
ITEM_COLS = [("line", "#", 0.3, "c"), ("description", "Description of goods", 2.2, "l"), ("hs", "HS code", 0.8, "l"), ("origin", "Origin", 0.55, "c"),
             ("packages", "Pkgs", 0.4, "r"), ("qty", "Qty", 0.5, "r"), ("unit", "Unit", 0.45, "c"), ("weight", "Weight", 0.6, "r"),
             ("unit_value", "Unit value", 0.8, "r"), ("total", "Total value", 0.85, "r")]


def _shade(cell, fill):
    pr = cell._tc.get_or_add_tcPr(); sh = OxmlElement("w:shd")
    sh.set(qn("w:val"), "clear"); sh.set(qn("w:color"), "auto"); sh.set(qn("w:fill"), fill); pr.append(sh)


def _borders(table, color="7F8790", sz=6):
    """Visible single-line borders on every edge and between cells."""
    tblPr = table._tbl.tblPr; b = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        e = OxmlElement(f"w:{edge}"); e.set(qn("w:val"), "single"); e.set(qn("w:sz"), str(sz)); e.set(qn("w:space"), "0"); e.set(qn("w:color"), color); b.append(e)
    tblPr.append(b)


def _margins(table, top=40, bottom=40, left=80, right=80):
    tblPr = table._tbl.tblPr; m = OxmlElement("w:tblCellMar")
    for k, v in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        e = OxmlElement(f"w:{k}"); e.set(qn("w:w"), str(v)); e.set(qn("w:type"), "dxa"); m.append(e)
    tblPr.append(m)


def _fixed(table, widths_in):
    table.autofit = False
    tblPr = table._tbl.tblPr                                   # autofit=False above already writes <w:tblLayout fixed/>
    for col, w in zip(table.columns, widths_in): col.width = Inches(w)          # <w:tblGrid>: what Word/LibreOffice lay out by
    for row in table.rows:
        for c, w in zip(row.cells, widths_in): c.width = Inches(w)
    tw = OxmlElement("w:tblW"); tw.set(qn("w:w"), str(int(sum(widths_in) * 1440))); tw.set(qn("w:type"), "dxa")
    for old in tblPr.findall(qn("w:tblW")): tblPr.remove(old)
    tblPr.append(tw)


def _put(cell, text, bold=False, size=9, align="l", color=None):
    cell.text = ""
    lines = str(text if text is not None else "").split("\n") or [""]
    for i, ln in enumerate(lines):
        p = cell.paragraphs[0] if i == 0 else cell.add_paragraph()
        p.paragraph_format.space_after = Pt(0); p.paragraph_format.space_before = Pt(0)
        p.alignment = {"l": WD_ALIGN_PARAGRAPH.LEFT, "r": WD_ALIGN_PARAGRAPH.RIGHT, "c": WD_ALIGN_PARAGRAPH.CENTER}[align]
        r = p.add_run(ln); r.font.size = Pt(size); r.font.name = FONT; r.bold = bold
        r._element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
        if color: r.font.color.rgb = RGBColor.from_string(color)


def _heading(doc, text):
    p = doc.add_paragraph(); p.paragraph_format.space_before = Pt(10); p.paragraph_format.space_after = Pt(3); p.paragraph_format.keep_with_next = True
    r = p.add_run(text); r.bold = True; r.font.size = Pt(10.5); r.font.name = FONT
    return p


def _money(v):
    if isinstance(v, (int, float)): return f"{v:,.2f}"
    return "" if v is None else str(v)


def _num(v):
    if isinstance(v, float): return f"{v:g}"
    return "" if v is None else str(v)


def _leftover_text(pages, d):
    """Long printed text (declarations, notes) that is not a label or an extracted value."""
    used = []
    for grp in (d.get("header", {}), d.get("totals", {})): used += [str(v) for v in grp.values() if not isinstance(v, dict)]
    for p in d.get("parties", {}).values():
        used += [str(v) for k, v in p.items() if k not in ("lines", "address", "assumed_from") and v] + [str(x) for x in p.get("lines", [])]
    for it in d.get("items", []): used.append(str(it.get("description", "")))
    blob = re.sub(r"\s+", " ", " ".join(used)).lower()
    out, seen = [], set()
    for pg in pages:
        for c in sorted(pg["cells"], key=lambda c: (round(c["y0"] / 3), c["x0"])):
            t = re.sub(r"\s+", " ", c["t"]).strip()                      # only sentence-like text: labels and values are never this long
            if len(t) < 40 or len(t.split()) < 6 or t.lower() in blob or t in seen or ":" in t[:30]: continue
            seen.add(t); out.append(t)
    return out


_ORDER = {
    "tblPr": ["tblStyle", "tblpPr", "tblOverlap", "bidiVisual", "tblStyleRowBandSize", "tblStyleColBandSize", "tblW", "jc", "tblCellSpacing",
              "tblInd", "tblBorders", "shd", "tblLayout", "tblCellMar", "tblLook", "tblCaption", "tblDescription"],
    "trPr": ["cnfStyle", "divId", "gridBefore", "gridAfter", "wBefore", "wAfter", "cantSplit", "trHeight", "tblHeader", "tblCellSpacing", "jc", "hidden"],
    "tcPr": ["cnfStyle", "tcW", "gridSpan", "hMerge", "vMerge", "tcBorders", "shd", "noWrap", "tcMar", "textDirection", "tcFitText", "vAlign", "hideMark"],
}


def _schema_order(doc):
    """Word is strict about child order inside tblPr / trPr / tcPr; python-docx appends in call order. Sort them into schema order."""
    body = doc.element.body
    for tag, order in _ORDER.items():
        for el in body.iter(qn(f"w:{tag}")):
            kids = list(el); rank = lambda k: order.index(k.tag.split("}")[1]) if k.tag.split("}")[1] in order else len(order)
            for k in kids: el.remove(k)
            for k in sorted(kids, key=rank): el.append(k)
    z = doc.settings.element.find(qn("w:zoom"))
    if z is not None and z.get(qn("w:percent")) is None: z.set(qn("w:percent"), "100")


def build_docx_editable(d, out_path, page_w_pt=612, page_h_pt=792, pages=None, source_name=None):
    doc = Document()
    sec = doc.sections[0]
    land = page_w_pt > page_h_pt
    sec.page_width, sec.page_height = Inches(page_w_pt / 72), Inches(page_h_pt / 72)
    sec.left_margin = sec.right_margin = Inches(0.6); sec.top_margin = sec.bottom_margin = Inches(0.6)
    usable = page_w_pt / 72 - 1.2
    st = doc.styles["Normal"]; st.font.name = FONT; st.font.size = Pt(9); st.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)

    t = doc.add_paragraph(); t.alignment = WD_ALIGN_PARAGRAPH.CENTER; t.paragraph_format.space_after = Pt(2)
    r = t.add_run("COMMERCIAL INVOICE"); r.bold = True; r.font.size = Pt(16); r.font.name = FONT
    sub = doc.add_paragraph(); sub.alignment = WD_ALIGN_PARAGRAPH.CENTER; sub.paragraph_format.space_after = Pt(6)
    note = f"Editable copy of {source_name}" if source_name else "Editable copy"
    if d.get("status") in ("review", "unsupported"): note += "  -  please review: some automatic checks did not pass"
    r = sub.add_run(note); r.font.size = Pt(8); r.italic = True; r.font.color.rgb = RGBColor(0x6B, 0x72, 0x80); r.font.name = FONT

    # ---- shipment details: 4 columns (label | value | label | value)
    hdr = [(HEADER_LABELS.get(k, k.replace("_", " ").title()), v) for k, v in d.get("header", {}).items() if v not in (None, "")]
    if hdr:
        _heading(doc, "Shipment details")
        rows = (len(hdr) + 1) // 2; tb = doc.add_table(rows=rows, cols=4); tb.alignment = WD_TABLE_ALIGNMENT.CENTER
        for i, (k, v) in enumerate(hdr):
            r_, c_ = divmod(i, 2); kc, vc = tb.cell(r_, c_ * 2), tb.cell(r_, c_ * 2 + 1)
            _put(kc, k, bold=True, size=8.5); _shade(kc, LABEL_FILL); _put(vc, v)
        for r_ in range(rows):
            for c_ in range(4):
                cell = tb.cell(r_, c_)
                if not cell.text and c_ % 2 == 0: _shade(cell, LABEL_FILL)
        _borders(tb); _margins(tb); _fixed(tb, [usable * 0.22, usable * 0.28, usable * 0.22, usable * 0.28])

    # ---- parties side by side
    P = d.get("parties", {}); roles = [r for r in ("exporter", "consignee", "importer") if P.get(r)]
    if roles:
        _heading(doc, "Parties")
        rows = [(lab, key) for key, lab in PARTY_ROWS if any(P[r].get(key) for r in roles)]
        tb = doc.add_table(rows=1 + len(rows), cols=1 + len(roles)); tb.alignment = WD_TABLE_ALIGNMENT.CENTER
        _put(tb.cell(0, 0), "", bold=True); _shade(tb.cell(0, 0), HEAD_FILL)
        for j, r_ in enumerate(roles, 1):
            _put(tb.cell(0, j), PARTY_TITLES[r_] + ("  (same as sold to)" if P[r_].get("assumed_from") else ""), bold=True); _shade(tb.cell(0, j), HEAD_FILL)
        for i, (lab, key) in enumerate(rows, 1):
            _put(tb.cell(i, 0), lab, bold=True, size=8.5); _shade(tb.cell(i, 0), LABEL_FILL)
            for j, r_ in enumerate(roles, 1):
                v = P[r_].get(key); _put(tb.cell(i, j), "\n".join(v) if isinstance(v, list) else (v or ""))
        w0 = 0.14 * usable; wr = (usable - w0) / len(roles)
        _borders(tb); _margins(tb); _fixed(tb, [w0] + [wr] * len(roles))

    # ---- items
    items = d.get("items", [])
    if items:
        _heading(doc, "Items")
        cols = [c for c in ITEM_COLS if c[0] in ("line", "description", "total") or any(it.get(c[0]) not in (None, "") for it in items)]
        tb = doc.add_table(rows=1 + len(items), cols=len(cols)); tb.alignment = WD_TABLE_ALIGNMENT.CENTER
        for j, (k, lab, w, al) in enumerate(cols):
            _put(tb.cell(0, j), lab, bold=True, size=8.5, align="c" if al != "l" else "l"); _shade(tb.cell(0, j), HEAD_FILL)
        for i, it in enumerate(items, 1):
            for j, (k, lab, w, al) in enumerate(cols):
                v = it.get(k); txt = _money(v) if k in ("unit_value", "total") else _num(v)
                _put(tb.cell(i, j), txt, align=al)
        base = sum(c[2] for c in cols); _borders(tb); _margins(tb); _fixed(tb, [c[2] / base * usable for c in cols])
        # repeat the header row on every page, never split a row across pages
        trPr = tb.rows[0]._tr.get_or_add_trPr(); th = OxmlElement("w:tblHeader"); th.set(qn("w:val"), "true"); trPr.append(th)
        for row in tb.rows:
            cs = OxmlElement("w:cantSplit"); cs.set(qn("w:val"), "true"); row._tr.get_or_add_trPr().append(cs)

    # ---- totals
    tot = [(TOTAL_LABELS.get(k, k.replace("_", " ").title()), v) for k, v in d.get("totals", {}).items() if v not in (None, "") and not isinstance(v, dict)]
    if tot:
        _heading(doc, "Totals")
        tb = doc.add_table(rows=len(tot), cols=2); tb.alignment = WD_TABLE_ALIGNMENT.LEFT
        for i, (k, v) in enumerate(tot):
            _put(tb.cell(i, 0), k, bold=True, size=8.5); _shade(tb.cell(i, 0), LABEL_FILL); _put(tb.cell(i, 1), v, align="r")
        _borders(tb); _margins(tb); _fixed(tb, [2.4, 1.6])

    # ---- everything else the form printed
    if d.get("other_fields"):
        _heading(doc, "Other fields printed on the form")
        tb = doc.add_table(rows=len(d["other_fields"]), cols=2)
        for i, f in enumerate(d["other_fields"]):
            _put(tb.cell(i, 0), f["key"], bold=True, size=8.5); _shade(tb.cell(i, 0), LABEL_FILL); _put(tb.cell(i, 1), f["value"])
        _borders(tb); _margins(tb); _fixed(tb, [usable * 0.3, usable * 0.7])
    left = _leftover_text(pages or [], d)
    if left:
        _heading(doc, "Notes and declarations printed on the form")
        p = doc.add_paragraph(); p.paragraph_format.space_after = Pt(2)
        r = p.add_run(" ".join(left)); r.font.size = Pt(8); r.font.name = FONT

    _schema_order(doc)
    doc.save(out_path)
    return out_path
