"""Optional fallback for layouts the geometry engine cannot read. Off unless FORMS_LLM=on and ANTHROPIC_API_KEY is set.
NOTE: written to the documented API but NOT yet run end-to-end (no API key in the build sandbox)."""
import os, re, json, base64, pymupdf

SCHEMA = """Return ONLY JSON, no prose:
{"header":{"waybill":"","ship_date":"","invoice_no":"","po_no":"","incoterm":"","purpose":"","currency":""},
 "parties":{"exporter":{"company":"","contact":"","address":[""],"country":"","phone":"","tax_id":""},
            "consignee":{"company":"","contact":"","address":[""],"country":"","phone":"","tax_id":""}},
 "items":[{"qty":0,"weight":0,"unit":"","description":"","hs":"","origin":"","unit_value":0,"total":0}],
 "totals":{"subtotal":"","freight":"","insurance":"","total":"","packages":"","weight":""}}
Copy values exactly as printed. Use "" or 0 when a field is not printed. Never invent values. Include every item row."""

def enabled(): return os.getenv("FORMS_LLM", "off").lower() == "on" and bool(os.getenv("ANTHROPIC_API_KEY"))

def extract(path, max_pages=3):
    import anthropic
    content = []
    for pg in list(pymupdf.open(path))[:max_pages]:
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png",
                        "data": base64.b64encode(pg.get_pixmap(dpi=150).tobytes("png")).decode()}})
    content.append({"type": "text", "text": "This is a commercial invoice / customs form.\n" + SCHEMA})
    r = anthropic.Anthropic().messages.create(model=os.getenv("FORMS_LLM_MODEL", "claude-sonnet-4-6"), max_tokens=4000,
                                              messages=[{"role": "user", "content": content}])
    d = json.loads(re.sub(r"```json|```", "", "".join(b.text for b in r.content if b.type == "text")).strip())
    for i, it in enumerate(d.get("items", []), 1): it["line"] = i
    for p in d.get("parties", {}).values(): p.setdefault("lines", p.get("address", []))
    d.setdefault("header", {}); d.setdefault("totals", {})
    return d
