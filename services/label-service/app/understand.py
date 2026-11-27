"""
Open-schema label understanding.

    raw layer  ->  semantic layer  ->  normalised record  ->  validation

`build_details()` takes everything the pipeline saw on one label and
returns ONE JSON-able dict with:

  carrier, shipment, sender, recipient, package, references, customs,
  routing, barcodes, raw_lines, unknown_fields, validation

Design rules
  * Nothing is thrown away. A "KEY: value" line the code does not
    recognise goes into `unknown_fields` with its printed label, and the
    full raw lines are kept.
  * Known keys are matched by MEANING through synonym tables, not by one
    fixed wording (TRK# / TRACKING # / AWB ... all mean tracking).
  * Critical fields are validated, not trusted: carrier checksum,
    barcode vs printed text, OCR look-alike confusions.
  * Carrier rules are optional extras on top of the generic pass; an
    unknown carrier still gets every generic field.
"""
from __future__ import annotations

import re

from .extract import (
    CARRIERS, COUNTRY_LINE, DAYFIRST, PHONE_LINE, _iso, STREET_WORDS, _SECONDARY, _clean_lines, _looks_like_address_end,
    US_STATES, DATE_PATTERN, _parse_date, fix_ocr, find_carrier, find_parties, guess_company_name,
)

# ======================================================================
# Key synonyms: printed label -> (group, canonical field)
# ======================================================================
_KEYS: list[tuple[str, str, str]] = [
    # tracking / identity
    (r"usps\s*tracking\s*(?:#|no\.?|number)?", "shipment", "tracking"),
    (r"tracking\s*(?:#|no\.?|number|id)?", "shipment", "tracking"),
    (r"trk\s*(?:#|no\.?)?", "shipment", "tracking"),
    (r"awb(?:\s*(?:#|no\.?))?", "shipment", "tracking"),
    (r"way\s*bill(?:\s*(?:#|no\.?))?", "shipment", "tracking"),
    (r"pkg\s*id|package\s*id", "shipment", "package_id"),
    (r"label\s*id", "shipment", "label_id"),
    (r"shipment\s*(?:id|no\.?|#|number)", "shipment", "shipment_id"),
    (r"master\s*(?:tracking|awb)?\s*(?:#|no\.?)?", "shipment", "master_tracking"),
    # service / dates / billing
    (r"service(?:\s*type)?", "shipment", "service"),
    (r"ship(?:ping|ped)?\s*date|date\s*shipped", "shipment", "ship_date"),
    (r"deliver(?:y)?\s*date|del\s*date|est(?:imated)?\s*delivery", "shipment", "delivery_date"),
    (r"(?:label\s*|date\s*)?created(?:\s*(?:on|date))?", "shipment", "created_date"),
    (r"billing|bill\s*(?:sender|recipient|third\s*party|to)|payment|payor", "shipment", "billing"),
    # weights / size
    (r"act(?:ual)?\s*(?:wgt|wt|weight)", "package", "actual_weight"),
    (r"dim\s*(?:wgt|wt|weight)", "package", "dim_weight"),
    (r"(?:gross\s*)?(?:weight|wt|wgt)", "package", "weight"),
    (r"dims?|dimmed|dimensions?", "package", "dimensions"),
    # references
    (r"reference\s*no\.?\s*\d*|ref(?:erence)?\s*\d*|customer\s*ref", "references", "REF"),
    (r"inv(?:oice)?(?:\s*(?:no\.?|#))?", "references", "INV"),
    (r"p\.?o\.?(?:\s*(?:no\.?|#))?|purchase\s*order", "references", "PO"),
    (r"order(?:\s*(?:no\.?|#|number|id))?", "references", "ORDER"),
    (r"dept(?:artment)?", "references", "DEPT"),
    (r"cust(?:omer)?\s*(?:id|no\.?|#)", "references", "CUSTOMER"),
    # customs / commercial
    (r"customs?\s*value|declared\s*value", "customs", "customs_value"),
    (r"carriage\s*value", "customs", "carriage_value"),
    (r"ctry\s*/?\s*terr\s*mfr|country\s*(?:of\s*)?(?:manufacture|origin)|origin\s*country", "customs", "country_of_origin"),
    (r"desc(?:ription)?\s*\d*|contents?|commodity", "customs", "description"),
    (r"eei(?:\s*(?:#|no\.?|citation))?", "customs", "eei"),
    (r"ein\s*/?\s*vat|ein|vat|tax\s*id|gstin", "customs", "ein_vat"),
    (r"terms|incoterms?", "customs", "terms"),
    (r"hs\s*code|tariff", "customs", "hs_code"),
    (r"duties|taxes", "customs", "duties_taxes"),
    # routing
    (r"origin\s*id", "routing", "origin_id"),
    (r"cad", "routing", "cad"),
    (r"zone", "routing", "zone"),
    (r"depot(?:\s*(?:code|ref(?:erence)?))?", "routing", "depot"),
    (r"sort(?:ation)?\s*(?:id|code)?", "routing", "sort_code"),
    (r"rdc", "routing", "rdc"),
    (r"route(?:\s*code)?", "routing", "route_code"),
    (r"manifest(?:\s*(?:id|no\.?))?", "routing", "manifest"),
    (r"facility(?:\s*code)?", "routing", "facility"),
    # contact (consumed by the party parser, never "unknown")
    (r"ph(?:one)?|tel(?:ephone)?|mob(?:ile)?", "contact", "phone"),
    (r"e-?mail", "contact", "email"),
    (r"attn|attention", "contact", "attention"),
]
_KEY_RES = [(re.compile(rf"^(?:{p})$", re.I), g, f) for p, g, f in _KEYS]
_KEY_ALT = "|".join(f"(?:{p})" for p, _, _ in _KEYS)
# a known key followed by ':' or '#'  (used to split lines holding several pairs)
_KEY_POS = re.compile(rf"(?<![A-Za-z0-9])({_KEY_ALT})\s*[:#]\s*", re.I)
# generic "SOME LABEL: value" for keys we do NOT know
_ANY_KV = re.compile(r"^\s*([A-Za-z][A-Za-z0-9 ./&()\-]{1,30}?)\s*[:#]+\s*(\S.{0,100}?)\s*$")


def _classify_key(key: str):
    k = re.sub(r"\s+", " ", key.strip().strip(":#")).strip()
    # OCR often reads the letter O as a zero inside a word ("CUST0MS VALUE"); repair that in keys only
    k = re.sub(r"(?<=[A-Za-z])0|0(?=[A-Za-z])", "O", k)
    for rx, group, field in _KEY_RES:
        if rx.match(k):
            return group, field
    return None


# ======================================================================
# Value normalisers
# ======================================================================
_WEIGHT = re.compile(r"(\d+(?:[.,]\d+)?)\s*(lbs?|kgs?|oz|g|grams?)?\b", re.I)
_UNIT_NORM = {"lb": "LB", "lbs": "LB", "kg": "KG", "kgs": "KG", "oz": "OZ", "g": "G", "gram": "G", "grams": "G"}
_DIMS = re.compile(r"(\d+(?:\.\d+)?)\s*[xX×*]\s*(\d+(?:\.\d+)?)\s*[xX×*]\s*(\d+(?:\.\d+)?)\s*(in|inch|inches|cm|mm)?", re.I)
_MONEY = re.compile(r"(?:(USD|EUR|GBP|INR|CAD|AUD|HKD|CNY|JPY)\s*)?(\d[\d,]*(?:\.\d+)?)\s*(USD|EUR|GBP|INR|CAD|AUD|HKD|CNY|JPY)?", re.I)


_LB_OZ = re.compile(r"(\d+)\s*lbs?\.?\s+(\d+(?:\.\d+)?)\s*oz", re.I)


def parse_weight(raw: str) -> dict | None:
    lo = _LB_OZ.search(raw or "")
    if lo:  # USPS prints '0 lb 4 oz'
        return {"value": round(int(lo.group(1)) + float(lo.group(2)) / 16, 3), "unit": "LB", "raw": raw.strip()}
    m = _WEIGHT.search(raw or "")
    if not m:
        return None
    unit = _UNIT_NORM.get((m.group(2) or "").lower())
    return {"value": float(m.group(1).replace(",", ".")), "unit": unit, "raw": raw.strip()}


def parse_dims(raw: str) -> dict | None:
    m = _DIMS.search(raw or "")
    if not m:
        return None
    unit = (m.group(4) or "").lower()
    unit = {"in": "IN", "inch": "IN", "inches": "IN", "cm": "CM", "mm": "MM"}.get(unit)
    return {"length": float(m.group(1)), "width": float(m.group(2)), "height": float(m.group(3)),
            "unit": unit, "raw": raw.strip()}


def parse_money(raw: str) -> dict | None:
    m = _MONEY.search(raw or "")
    if not m:
        return None
    return {"value": float(m.group(2).replace(",", "")), "currency": (m.group(1) or m.group(3) or "").upper() or None,
            "raw": raw.strip()}


# ======================================================================
# Party (sender / recipient) parsing
# ======================================================================
_CORP = re.compile(
    r"\b(?:inc|llc|ltd|limited|corp|corporation|co|company|pvt|llp|gmbh|plc|ag|bv|sa|traders|stores|logistics|"
    r"retail|industries|enterprises|solutions|services|warehouse|shipping\s*dept|dept|department|supplies|"
    r"systems|group|holdings|international|exports?|imports?)\b\.?", re.I)
_COUNTRY_CANON = {"USA": "US", "U.S.A": "US", "U.S.": "US", "UNITED STATES": "US", "UNITED STATES OF AMERICA": "US",
                  "UK": "GB", "UNITED KINGDOM": "GB", "INDIA": "IN", "HONG KONG": "HK", "CANADA": "CA", "CHINA": "CN",
                  "GERMANY": "DE", "AUSTRALIA": "AU", "FRANCE": "FR", "JAPAN": "JP", "SINGAPORE": "SG", "UAE": "AE"}
_US_CSZ = re.compile(r"^(?P<city>.*?)[,\s]+(?P<state>[A-Z]{2}),?\s+(?P<zip>\d{5}(?:-\d{4})?)(?:\s+(?P<ctry>US|USA))?$")
_CA_CSZ = re.compile(r"^(?P<city>.*?)[,\s]+(?P<state>[A-Z]{2})\s+(?P<zip>[A-Z]\d[A-Z]\s?\d[A-Z]\d)(?:\s+(?P<ctry>CA))?$")
_COUNTRY_CODE = re.compile(r"^(?:US|USA|CA|GB|UK|IN|HK|CN|DE|AU|FR|JP|SG|AE|MX|IT|ES|NL|BR|ZA|NZ|IE)$", re.I)
_UK_CSZ = re.compile(r"^(?P<city>.*?)[,\s]+(?P<zip>[A-Z]{1,2}\d[A-Z\d]?\s?\d[A-Z]{2})$")
_IN_CSZ = re.compile(r"^(?P<city>.*?)[,\s]+(?:(?P<state>[A-Za-z][A-Za-z ]+?)[,\s]+)?(?P<zip>[1-9]\d{5})$")
_CITY_REGION = re.compile(r"^(?P<city>.*?),\s*(?P<state>[A-Za-z]{2,3})$")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def _canon_country(s: str) -> str:
    t = s.strip().upper().rstrip(".").strip("()")
    if _COUNTRY_CANON.get(t):
        return _COUNTRY_CANON[t]
    m = re.match(r"^(?:UNITED STATES(?: OF AMERICA)?|CANADA|UNITED KINGDOM|INDIA|HONG KONG)\s+([A-Z]{2})$", t)
    if m:                                  # 'UNITED STATES US'
        return m.group(1)
    return t


_DEPT = re.compile(r"(?i)\b(?:shipping|receiving|mail|accounts?|sales|dispatch|returns?)\s*(?:dept|department)\b|\bdept\.?$")
_CAREOF = re.compile(r"(?i)\b(?:postal facility|c/o|care of)\b")


def parse_party(block: list[str], extra_contacts: list[str] | None = None) -> dict:
    """Splits one address block into name / company / department /
    address / city / state / postal code / country / phone / email.
    Fields that are not present stay None."""
    p = {"name": None, "company": None, "department": None, "care_of": None, "address": None,
         "address_line_1": None, "address_line_2": None, "city": None, "state": None, "postal_code": None,
         "country": None, "phone": None, "email": None}
    lines = [l.strip() for l in block if l and l.strip()]
    for ln in list(lines) + list(extra_contacts or []):
        em = _EMAIL.search(ln)
        if em:
            p["email"] = em.group(0)
        if PHONE_LINE.match(ln):
            p["phone"] = re.sub(r"^(?:ph|phone|tel|mob|mobile)[\s:.]*", "", ln, flags=re.I).strip()
    clean = []
    for l in lines:
        if _EMAIL.search(l) or PHONE_LINE.match(l):
            continue
        if re.fullmatch(r"\([A-Z]{2}\)", l):          # '(CA)': a country code printed in brackets
            p["country"] = l.strip("()")
            continue
        if re.fullmatch(r"(?i)n/?a(?:\s+[A-Z]{2})?", l):  # 'N/A HK': no postal code
            continue
        clean.append(l)
    lines = clean
    if not lines:
        return p

    while len(lines) > 1 and COUNTRY_LINE.match(lines[-1]):
        c = _canon_country(lines.pop())
        if len(c) == 2 or not p["country"]:  # prefer the 2-letter code over the spelled-out name
            p["country"] = c

    # locate the city / region / postal line
    ci = None
    for i in range(len(lines) - 1, -1, -1):
        if _looks_like_address_end(lines[i]):
            ci = i
            break
    if ci is None and len(lines) > 1:
        last = lines[-1]
        if _CITY_REGION.match(last):
            ci = len(lines) - 1
        elif not re.search(r"\d", last) and len(last.split()) <= 3 and any(re.search(r"\d", x) for x in lines[:-1]):
            p["city"] = last.strip(" ,")      # e.g. 'Mid-Levels' on a label with no postal code
            lines = lines[:-1]
    if ci is not None:
        line = lines[ci].strip().rstrip(",")
        for rx in (_US_CSZ, _CA_CSZ, _UK_CSZ, _IN_CSZ, _CITY_REGION):
            m = rx.match(line)
            if m:
                g = m.groupdict()
                p["city"] = (g.get("city") or "").strip(" ,") or None
                p["state"] = (g.get("state") or None)
                p["postal_code"] = g.get("zip")
                if g.get("ctry") and not p["country"]:
                    p["country"] = _canon_country(g["ctry"])
                if rx is _CITY_REGION and not p["country"] and _COUNTRY_CODE.match(p["state"] or ""):
                    p["country"], p["state"] = _canon_country(p["state"]), None
                break
        else:
            p["city"] = line
        head = lines[:ci]
    else:
        head = lines

    # street lines are read upwards from the city line; what is left is name / company / department
    street: list[str] = []
    i = len(head) - 1
    while i >= 0 and len(street) < 3 and (re.search(r"\d", head[i]) or STREET_WORDS.search(head[i])):
        street.insert(0, head[i])
        i -= 1
    names = head[: i + 1]
    if street:
        # secondary lines (APT 3 / STE 127 / bare unit number) go after the main street line
        primary = [s for s in street if not _SECONDARY.match(s)] or street[:1]
        secondary = [s for s in street if s not in primary]
        ordered = primary + secondary
        p["address_line_1"] = ordered[0]
        p["address_line_2"] = ", ".join(ordered[1:]) or None
        p["address"] = ", ".join(ordered)

    if p["postal_code"] and re.fullmatch(r"[A-Z]\d[A-Z]\d[A-Z]\d", p["postal_code"]):
        p["postal_code"] = f"{p['postal_code'][:3]} {p['postal_code'][3:]}"      # 'H2Z1B1' -> 'H2Z 1B1'
    if len(street) > 1 and re.search(r"(?i)\s(?:suite|ste|apt|unit)\s*$", street[0]) \
            and re.match(r"(?i)(?:suite|ste|apt|unit)\b", street[1]):
        street[0] = re.sub(r"(?i)\s(?:suite|ste|apt|unit)\s*$", "", street[0])  # stray label word before the number
        primary = [s for s in street if not _SECONDARY.match(s)] or street[:1]
        ordered = primary + [s for s in street if s not in primary]
        p["address_line_1"], p["address_line_2"] = ordered[0], ", ".join(ordered[1:]) or None
        p["address"] = ", ".join(ordered)
    if not p["country"] and p["postal_code"]:
        if p["state"] in ("AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "PQ", "SK", "YT") \
                and re.fullmatch(r"[A-Z]\d[A-Z] \d[A-Z]\d", p["postal_code"]):
            p["country"] = "CA"
            p["inferred"] = ["country (from province and postal code)"]
        elif p["state"] in US_STATES and re.fullmatch(r"\d{5}(?:-\d{4})?", p["postal_code"]):
            p["country"] = "US"
            p["inferred"] = ["country (from state and ZIP)"]
    if names and _CAREOF.search(names[0]) and len(names) > 1:
        p["care_of"] = names.pop(0)
    for x in [n for n in names if _DEPT.search(n)]:
        names.remove(x)
        p["department"] = p["department"] or x
    if len(names) == 1:
        if _CORP.search(names[0]) or p["department"]:
            p["company"] = names[0]      # a department line next to it means this is the company
        else:
            p["name"] = names[0]
    elif len(names) >= 2:
        a, b = names[0], names[1]
        if _CORP.search(a) and not _CORP.search(b):
            p["company"], p["name"] = a, b
        else:
            p["name"], p["company"] = a, b
    return p


# ======================================================================
# Tracking validation
# ======================================================================
def _ups_val(c: str) -> int:
    return int(c) if c.isdigit() else (ord(c) - ord("A") + 2) % 10


def checksum_ok(tn: str) -> bool | None:
    """True / False when the number's carrier has a published check
    digit we can verify; None when there is nothing to verify."""
    t = re.sub(r"[\s-]", "", tn or "").upper()
    if re.fullmatch(r"1Z[0-9A-Z]{16}", t):  # UPS
        v = [_ups_val(c) for c in t[2:17]]
        return (10 - (sum(v[0::2]) + 2 * sum(v[1::2])) % 10) % 10 == _ups_val(t[17])
    if t.isdigit() and len(t) == 12:  # FedEx Express
        w = [3, 1, 7, 3, 1, 7, 3, 1, 7, 3, 1]
        return (sum(int(c) * x for c, x in zip(t[:11], w)) % 11) % 10 == int(t[11])
    if t.isdigit() and len(t) in (20, 22, 26, 30, 34) and t[:2] in ("92", "93", "94", "95", "91", "82"):  # USPS
        d = [int(c) for c in t]
        s = sum(x * (3 if i % 2 == 0 else 1) for i, x in enumerate(d[:-1][::-1]))
        return (10 - s % 10) % 10 == d[-1]
    return None


def carrier_from_tracking(tn: str) -> tuple[str, float] | None:
    """Carrier implied by the number itself, with how much to trust it."""
    t = re.sub(r"[\s-]", "", tn or "").upper()
    if re.fullmatch(r"1Z[0-9A-Z]{16}", t):
        return "UPS", 0.85 if checksum_ok(t) else 0.7
    if re.fullmatch(r"9[1-5]\d{18,24}", t):
        return "USPS", 0.8 if checksum_ok(t) else 0.65
    if re.fullmatch(r"(?:JJD|JD)\d{16,20}", t):
        return "DHL", 0.7
    if re.fullmatch(r"TBA\d{9,14}", t):
        return "Amazon Logistics", 0.7
    if re.fullmatch(r"[A-Z]{2}\d{9}IN", t):
        return "India Post", 0.7
    if re.fullmatch(r"[A-Z]{2}\d{9}GB", t):
        return "Royal Mail", 0.7
    if re.fullmatch(r"\d{12}", t) and checksum_ok(t):
        return "FedEx", 0.6  # a valid 12-digit FedEx check digit; 1-in-10 chance a random number passes
    return None


_CONFUSABLE = str.maketrans({"S": "5", "O": "0", "I": "1", "L": "1", "B": "8", "Z": "2", "G": "6", "Q": "0", "D": "0"})


def _same_after_confusables(a: str, b: str) -> bool:
    return a.upper().translate(_CONFUSABLE) == b.upper().translate(_CONFUSABLE)


def scan_valid_numbers(text: str) -> list[str]:
    """Finds printed tracking numbers anywhere in the text (even when the
    'TRK#' label is far away from the number) and keeps only those whose
    check digit is correct."""
    found: list[str] = []
    for rx in (r"\b1Z(?:[ ]?[0-9A-Z]){16}\b", r"\b9[1-5](?:[ ]?\d){18,24}\b", r"(?<![\d ])\d{4}[ ]\d{4}[ ]\d{4}(?![ ]?\d)"):
        for m in re.finditer(rx, text.upper()):
            v = re.sub(r"\s", "", m.group(0))
            if checksum_ok(v) is True and v not in found:
                found.append(v)
    return found


# ======================================================================
# Barcodes
# ======================================================================
_SEPS = "\u241c\u241d\u241e\u241f\x1c\x1d\x1e\x1f"


def _fedex_window(digits: str) -> str | None:
    """A 12-digit FedEx number with a valid check digit hiding at the
    start or end of a longer digit string (form codes, 34-digit barcodes)."""
    for w in (digits[:12], digits[-12:]):
        if len(w) == 12 and checksum_ok(w) is True:
            return w
    return None


def interpret_barcode(value: str, fmt: str | None) -> dict:
    """Says what a decoded barcode is. Carriers wrap the tracking number
    in routing data (USPS '420'+ZIP, GS1 application identifiers, FedEx
    34-digit codes) or pack a whole shipment record into a 2D code."""
    v = value or ""
    out = {"value": v, "format": fmt, "kind": "unrecognised", "tracking_candidate": None,
           "carrier_hint": None, "note": None}
    spaced = re.sub(f"[{_SEPS}]", " ", v)

    if len(v) > 60 or v.startswith("[)>") or re.search(f"[{_SEPS}]", v):
        out["kind"] = "2d-payload"
        m = re.search(r"(?<![0-9A-Z])31Z(\d{34})(?!\d)", spaced)
        if m:
            out.update(tracking_candidate=m.group(1)[-12:], carrier_hint="FedEx",
                       note="FedEx 2D data; tracking = last 12 digits of the 34-digit field")
        else:
            m = re.search(r"\b1Z[0-9A-Z]{16}\b", spaced)
            if m and re.search(r"UPS", spaced):
                out.update(tracking_candidate=m.group(0), carrier_hint="UPS", note="UPS 2D data")
        if not out["carrier_hint"] and re.search(r"(?<![A-Z])FD[EX](?![A-Z])", spaced):
            out["carrier_hint"] = "FedEx"
        return out

    ais = re.findall(r"\((\d{2,4})\)([^()]+)", v)
    clean = re.sub(r"[\s\-]", "", v).upper()
    if ais:
        d = dict(ais)
        for ai, val in ais:
            if ai in ("91", "92", "93", "94", "95") and val.isdigit():
                trk = ai + val
                out.update(kind="tracking", tracking_candidate=trk, note="GS1 barcode; USPS tracking number"
                           + (f" (ZIP routing {d['420']})" if "420" in d else ""))
                return out
        if "420" in d:
            out.update(kind="postal-routing", note=f"ZIP routing code {d['420']}")
            return out
    m = re.fullmatch(r"420(\d{5}|\d{9})(9[1-5]\d{20})", clean)
    if m:
        out.update(kind="tracking", tracking_candidate=m.group(2), note=f"USPS tracking with ZIP routing prefix {m.group(1)}")
        return out
    m = re.fullmatch(r"420(\d{5}|\d{9})", clean)
    if m:
        out.update(kind="postal-routing", note=f"ZIP routing code {m.group(1)}")
        return out
    if re.fullmatch(r"1Z[0-9A-Z]{16}", clean):
        out.update(kind="tracking", tracking_candidate=clean)
        return out
    if clean.isdigit():
        w = _fedex_window(clean) if len(clean) >= 12 else None
        if len(clean) == 34 and w:
            out.update(kind="tracking", tracking_candidate=w, carrier_hint="FedEx",
                       note="FedEx 34-digit barcode; tracking = last 12 digits")
            return out
        if len(clean) == 34:  # FedEx 34-digit with an unverifiable tail
            out.update(kind="tracking", tracking_candidate=clean[-12:], note="34-digit barcode; tracking = last 12 digits")
            return out
        if len(clean) in (20, 22, 26, 30) and clean[:2] in ("91", "92", "93", "94", "95"):
            out.update(kind="tracking", tracking_candidate=clean)
            return out
        if w and (len(clean) == 12 or len(clean) >= 20):     # 13-19 digits is a whole tracking number of some other carrier; a 12-digit window passes the FedEx check by chance 1 time in 10
            out.update(kind="tracking", tracking_candidate=w,
                       note="tracking number followed by an extra form code" if len(clean) > 12 else None)
            return out
    if re.fullmatch(r"(?:JJD|JD)\d{16,20}|TBA\d{9,14}", clean):
        out.update(kind="tracking", tracking_candidate=clean)
        return out
    if clean.isdigit() and 13 <= len(clean) <= 19:               # a plain long number in a 1D barcode: most likely some carrier's own tracking number
        out.update(kind="tracking", tracking_candidate=clean, note=f"{len(clean)}-digit barcode (carrier format not recognised)")
        return out
    return out


# ======================================================================
# Main entry
# ======================================================================
_FLAGS = [
    (r"signature\s*required|adult\s*signature|direct\s*signature|sig(?:nature)?\s*req", "signature required"),
    (r"saturday\s*delivery|sat\s*delivery", "saturday delivery"),
    (r"\bfragile\b", "fragile"),
    (r"residential|\bres\b", "residential"),
    (r"\bnsr\b", "no signature required"),
    (r"this\s*side\s*up", "this side up"),
    (r"perishable", "perishable"),
    (r"hold\s*for\s*pick-?up", "hold for pickup"),
    (r"\bcod\b", "cash on delivery"),
]
_PKG_COUNT = re.compile(r"\b(\d+)\s+OF\s+(\d+)\b", re.I)
_ADDRESS_NOISE = re.compile(r"^(?:ship\s*(?:to|from)|from|to|deliver\s*to)$", re.I)
_BILL_LINE = re.compile(r"(?i)^bill\s+(sender|recipient|third\s*party|duties.*|to\b.*)$")
_DATED = re.compile(r"(?i)^\s*(ship\s*date|date\s*shipped|label\s*created|created|delivery\s*date)\s*[:\-]?\s*("
                    + DATE_PATTERN + r")\s*$")
_RDC = re.compile(r"(?i)^\s*rdc\s+([A-Z0-9]{1,6})\s*$")
_MAILED = re.compile(r"(?i)^\s*mailed\s+from\s+(\d{5}(?:-\d{4})?)\s*$")
_PKG_GLUED = re.compile(r"(?i)^\s*(pkg\s*id|package\s*id|label\s*id)\s*[:#]?\s*([A-Z0-9][A-Z0-9\-]{4,})\s*$")
_TRACKING_FIELDS = {"tracking", "package_id", "label_id", "shipment_id", "master_tracking"}
_NEXT_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 \-/.]{0,23}$")
_NAME_FOR_FILE = [(n, p) for n, p, _ in CARRIERS]


def _add_ref(refs: list, label: str, value: str):
    item = {"label": label.strip(), "value": value.strip()}
    if item["value"] and item not in refs:
        refs.append(item)


def build_details(text: str, barcode_info: list[dict] | None = None, raw_lines: list[dict] | None = None,
                  flat: dict | None = None, filename: str | None = None) -> dict:
    """Builds the full record for ONE page. `flat` is the result of
    extract_fields() on the same text and is reused where it already
    found something."""
    barcode_info = barcode_info or []
    text = fix_ocr(text or "")
    lines = _clean_lines(text)
    flat = flat or {}

    warnings: list[str] = []
    conflicts: list[str] = []

    # ---------------------------------------------------------- parties
    parties = find_parties(lines, header=guess_company_name(lines))
    ranges = parties.get("_ranges", [])
    contacts = parties.get("_contacts", {"sender": [], "recipient": []})
    blocks = parties.get("_blocks", {})
    sender = parse_party(blocks.get("sender") or [], contacts.get("sender"))
    recipient = parse_party(blocks.get("recipient") or [], contacts.get("recipient"))

    # ---------------------------------------------------------- key/value pass
    shipment: dict = {}
    package: dict = {}
    customs: dict = {}
    routing: dict = {}
    references: list[dict] = []
    unknown: list[dict] = []
    tracking_cands: list[tuple[str, str]] = []  # (value, source)
    desc_parts: list[str] = []

    consumed: set[int] = set()
    for a, b in ranges:
        consumed.update(range(a, b + 1))
    used: set[int] = set()  # lines claimed by a field (for the "other text" list)

    def handle(group: str, field: str, key_text: str, value: str):
        value = value.strip().strip(",;")
        if not value:
            return
        if group == "shipment":
            if field in ("tracking", "master_tracking"):
                if re.search(r"\d{6}", value):
                    cleaned = re.sub(r"[\s-]", "", value).upper() if len(value) < 45 else value
                    tracking_cands.append((cleaned, f"text ({key_text.strip()})"))
            elif field in ("ship_date", "delivery_date", "created_date"):
                iso = _parse_date(value)
                shipment[field] = iso or value
                if iso and iso != value:
                    shipment[field + "_printed"] = value
            elif field == "billing":
                shipment[field] = value.lower()
            else:
                shipment[field] = value
        elif group == "package":
            if field in ("weight", "actual_weight", "dim_weight"):
                w = parse_weight(value)
                package[field] = w if w else {"raw": value}
            elif field == "dimensions":
                d = parse_dims(value)
                package["dimensions"] = d if d else {"raw": value}
        elif group == "references":
            label = key_text.strip().rstrip(":#").upper() if field == "REF" else field
            _add_ref(references, label, value)
        elif group == "customs":
            if field in ("customs_value", "carriage_value"):
                m = parse_money(value)
                customs[field] = m if m else {"raw": value}
            elif field == "description":
                desc_parts.append(value)
            else:
                customs[field] = value
        elif group == "routing":
            routing[field] = value

    for i, ln in enumerate(lines):
        if not ln:
            continue
        bl = _BILL_LINE.match(ln.strip())
        if bl:
            shipment["billing"] = bl.group(1).lower()
            used.add(i)
            continue
        dm = _DATED.match(ln)
        if dm:
            key = re.sub(r"\s+", " ", dm.group(1).lower())
            handle("shipment", "created_date" if "creat" in key else "delivery_date" if "deliver" in key else "ship_date",
                   key, dm.group(2))
            used.add(i)
            continue
        rd = _RDC.match(ln)
        if rd:
            routing["rdc"] = rd.group(1)
            used.add(i)
            continue
        mf = _MAILED.match(ln)
        if mf:
            shipment["mailed_from"] = mf.group(1)
            used.add(i)
            continue
        pk = _PKG_GLUED.match(ln)
        if pk:
            handle("shipment", "package_id" if "pkg" in pk.group(1).lower() or "package" in pk.group(1).lower()
                   else "label_id", pk.group(1), pk.group(2))
            used.add(i)
            continue
        pos = list(_KEY_POS.finditer(ln))
        if len(pos) >= 2:
            # several known pairs on one line ("REF: A  INV: B  PO: C")
            for j, m in enumerate(pos):
                cls = _classify_key(m.group(1))
                end = pos[j + 1].start() if j + 1 < len(pos) else len(ln)
                if cls:
                    handle(cls[0], cls[1], m.group(1), ln[m.end(): end])
            used.add(i)
            continue
        stripped = ln.strip().rstrip(":#").strip()
        cls = _classify_key(stripped)
        # a known key printed ALONE ("TRK#", "DEPT:") -- take the next line only when it plainly is its value
        if cls and cls[0] != "contact" and ln.strip().endswith((":", "#")) or (cls and ln.strip() == stripped and cls[0] in ("shipment",)):
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            if nxt:
                if cls[1] in _TRACKING_FIELDS:
                    ok = bool(re.search(r"\d{6}", nxt)) and not _classify_key(nxt.rstrip(":#"))
                elif cls[0] in ("references", "routing"):
                    ok = bool(_NEXT_OK.match(nxt)) and ":" not in nxt and re.search(r"\d", nxt) is not None \
                        and not _classify_key(nxt.rstrip(":#")) and (i + 1) not in consumed
                else:
                    ok = False  # customs/package keys: an empty value must not borrow a neighbouring line
                if ok:
                    handle(cls[0], cls[1], stripped, nxt.strip())
                    consumed.add(i + 1)
                    used.update((i, i + 1))
                    continue
        # one "LABEL: value" on the line: judge the WHOLE label, so "SPECIAL ROUTE"
        # is not mistaken for the known key "ROUTE". Unknown labels are kept.
        m = _ANY_KV.match(ln)
        if not m:
            continue
        label, value = m.group(1).strip(), m.group(2).strip()
        cls = _classify_key(label)
        if not cls and len(label.split()) > 1:          # text glued before a known key: try its last 1-3 words
            words = label.split()
            for k in (1, 2, 3):
                tail = " ".join(words[-k:])
                if k < len(words) and _classify_key(tail):
                    cls, label = _classify_key(tail), tail
                    break
        if cls and cls[0] == "contact":
            continue
        if cls:
            if cls[1] in _TRACKING_FIELDS and not re.search(r"\d{6}", value):
                nxt = lines[i + 1] if i + 1 < len(lines) else ""
                if re.search(r"\d{6}", nxt):  # 'USPS TRACKING # USPS Ship' then the number on the next line
                    value = nxt
                    consumed.add(i + 1)
                    used.add(i + 1)
            handle(cls[0], cls[1], label, value)
            used.add(i)
        elif i not in consumed and not _ADDRESS_NOISE.match(label) and len(label.split()) <= 4 \
                and "http" not in ln.lower() and not re.fullmatch(r"\d{1,2}", label):
            unknown.append({"label": label, "value": value, "line": i + 1})
            used.add(i)

    if desc_parts:
        customs["description"] = " | ".join(desc_parts)

    # ---------------------------------------------------------- flat fallbacks
    if "service" not in shipment and flat.get("service_type"):
        shipment["service"] = flat["service_type"]
    if "ship_date" not in shipment and "created_date" not in shipment and flat.get("ship_date"):
        shipment["ship_date"] = flat["ship_date"]
    if "weight" not in package and "actual_weight" not in package and flat.get("weight"):
        w = parse_weight(flat["weight"].replace("(unit not printed)", ""))
        package["weight"] = w or {"raw": flat["weight"]}
    if "dimensions" not in package and flat.get("dimensions"):
        d = parse_dims(flat["dimensions"])
        package["dimensions"] = d or {"raw": flat["dimensions"]}
    pc = _PKG_COUNT.search(text)
    if pc and int(pc.group(2)) <= 50 and int(pc.group(1)) <= int(pc.group(2)):
        package["package_count"] = {"index": int(pc.group(1)), "total": int(pc.group(2))}
    flags = [name for rx, name in _FLAGS if re.search(rx, text, re.I)]
    if flags:
        shipment["special_handling"] = flags

    # ---------------------------------------------------------- barcodes
    barcode_out = []
    carrier_hints: list[str] = []
    for b in barcode_info:
        bi = interpret_barcode(b["value"], b.get("format"))
        t_clean = re.sub(r"[\s-]", "", bi["value"]).upper()
        bi["found_in_text"] = bool(t_clean and t_clean in re.sub(r"[\s-]", "", text).upper())
        if bi["kind"] == "2d-payload":
            bi["value"] = bi["value"].replace("\u241d", "|").replace("\u241e", "|").replace("\u241c", "|")[:300] + \
                ("…" if len(b["value"]) > 300 else "")
        barcode_out.append(bi)
        if bi["tracking_candidate"]:
            tracking_cands.append((bi["tracking_candidate"], "barcode"))
        if bi["carrier_hint"]:
            carrier_hints.append(bi["carrier_hint"])

    # printed numbers anywhere in the text whose check digit is correct
    for v in scan_valid_numbers(text):
        tracking_cands.append((v, "text (valid check digit)"))
    ft = flat.get("tracking_number")
    cleaned_codes = {re.sub(r"[\s-]", "", b["value"]).upper() for b in barcode_info}
    if ft and re.search(r"\d{6}", ft) and ft not in cleaned_codes:
        tracking_cands.append((ft, "text pattern"))

    by_value: dict[str, list[str]] = {}
    for v, s in tracking_cands:
        by_value.setdefault(v, [])
        if s not in by_value[v]:
            by_value[v].append(s)

    # ---------------------------------------------------------- carrier (evidence, strongest first)
    carrier_name = find_carrier(text)
    detected_from, carrier_conf = ("printed text", 0.95) if carrier_name else (None, 0.0)
    if not carrier_name and carrier_hints:
        carrier_name, detected_from, carrier_conf = carrier_hints[0], "2D barcode data", 0.9
    if not carrier_name:
        for v in by_value:
            ct = carrier_from_tracking(v)
            if ct and (checksum_ok(v) is True or re.fullmatch(r"1Z[0-9A-Z]{16}|9[1-5]\d{18,24}|(?:JJD|JD)\d+|TBA\d+", v)):
                carrier_name, detected_from, carrier_conf = ct[0], "tracking number format", ct[1]
                break
    if not carrier_name and filename:
        up = filename.upper()
        for n, pats in _NAME_FOR_FILE:
            if any(re.search(p, up) for p in pats):
                carrier_name, detected_from, carrier_conf = n, "file name", 0.5
                break
    if not carrier_name:
        guess = flat.get("detected_name") or guess_company_name(lines)
        if guess and not re.search(r"\d", guess):
            carrier_name, detected_from, carrier_conf = guess, "name guessed from top of label", 0.35

    # ---------------------------------------------------------- choose the tracking number by evidence
    carrier_rx = next((rx for n, _, rx in CARRIERS if n == carrier_name), None)

    def score(v: str) -> int:
        srcs = by_value[v]
        s = 0
        cs = checksum_ok(v)
        if cs is True:
            s += 4
        elif cs is False:
            s -= 3
        if "barcode" in srcs:
            s += 3
        if any(x.startswith("text (") and "check digit" not in x for x in srcs):
            s += 2
        if any(x == "text pattern" for x in srcs):
            s += 1
        if carrier_rx and (re.fullmatch(carrier_rx, v, re.I) or re.fullmatch(carrier_rx.replace(r"\b", ""), v, re.I)):
            s += 1
        if sum(c.isdigit() for c in v) < 8:
            s -= 2
        return s

    chosen, from_unrecognised = None, False
    if by_value:
        best = max(by_value, key=lambda v: (score(v), "barcode" in by_value[v]))
        if score(best) > 0:
            chosen = best
    if not chosen:
        for bi in barcode_out:  # last resort: an unrecognised barcode (e.g. a generator / warehouse label id)
            if bi["kind"] == "unrecognised" and len(bi["value"]) <= 40 and re.search(r"\d{6}", bi["value"]):
                chosen, from_unrecognised = bi["value"], True
                by_value.setdefault(chosen, ["barcode"])
                break

    agree = bool(chosen and "barcode" in by_value.get(chosen, []) and
                 any(x != "barcode" for x in by_value.get(chosen, [])))
    if chosen and "barcode" in by_value[chosen]:
        for tv, srcs in by_value.items():
            if tv != chosen and "barcode" not in srcs and len(tv) >= 8 and checksum_ok(tv) is not True:
                if _same_after_confusables(tv, chosen) or chosen in tv or tv in chosen:
                    warnings.append(f"printed tracking text '{tv}' differs from the barcode '{chosen}' only by "
                                    "look-alike characters or a prefix; the barcode value was used")
                elif tv.isalnum() and len(tv) >= 12 and tv[:2] == chosen[:2]:
                    conflicts.append(f"barcode says '{chosen}' but printed text says '{tv}'; the barcode value was used")
    if from_unrecognised:
        warnings.append("tracking number taken from a barcode in an unrecognised format "
                        "(not a known carrier tracking number)")

    cs = checksum_ok(chosen) if chosen else None
    if cs is False:
        warnings.append(f"tracking number '{chosen}' fails its carrier check digit; "
                        "check the original (OCR misread or a placeholder number)")
    if chosen and carrier_name and carrier_rx and cs is not True and not from_unrecognised:
        if not (re.fullmatch(carrier_rx, chosen, re.I) or re.fullmatch(carrier_rx.replace(r"\b", ""), chosen, re.I)):
            warnings.append(f"tracking number '{chosen}' does not match the usual {carrier_name} format")

    shipment["tracking_numbers"] = [v for v in by_value if v == chosen or (checksum_ok(v) is not False and sum(c.isdigit() for c in v) >= 8)]
    shipment["tracking_number"] = chosen
    shipment["tracking_checksum_valid"] = cs
    shipment["tracking_sources"] = by_value.get(chosen, [])

    if not chosen:
        t_conf = 0.0
    elif from_unrecognised:
        t_conf = 0.35
    elif agree:
        t_conf = 0.95
    elif "barcode" in by_value[chosen]:
        t_conf = 0.8
    else:
        t_conf = 0.55
    if conflicts:
        t_conf *= 0.6
    if cs is True:
        t_conf = min(1.0, t_conf + 0.1)
    elif cs is False:
        t_conf *= 0.7

    # ---------------------------------------------------------- text not assigned to any field
    sc = (shipment.get("service") or "").upper()
    other = []
    for i, ln in enumerate(lines):
        t = ln.strip()
        if len(t) < 2 or i in consumed or i in used:
            continue
        if chosen and chosen in re.sub(r"[\s-]", "", t).upper():
            continue
        if sc and sc.replace(" ", "") in re.sub(r"[\s]", "", t.upper()):
            continue
        other.append({"text": t, "line": i + 1})

    def clean(d):
        return {k: v for k, v in d.items() if v not in (None, "", [], {})}

    ocr_conf = None
    if raw_lines:
        cf = [l.get("confidence") for l in raw_lines if isinstance(l.get("confidence"), (int, float))]
        if cf:
            ocr_conf = round(sum(cf) / len(cf), 3)

    details = {
        "schema_version": 2,
        "pages": [1],
        "carrier": {"name": carrier_name or "Unknown", "confidence": round(carrier_conf, 2),
                    "detected_from": detected_from or "none"},
        "shipment": clean(shipment),
        "sender": clean(sender),
        "recipient": clean(recipient),
        "package": clean(package),
        "references": references,
        "customs": clean(customs),
        "routing": clean(routing),
        "barcodes": barcode_out,
        "unknown_fields": unknown,
        "other_lines": other[:60],
        "raw_lines": (raw_lines or [{"text": l} for l in lines if l])[:400],
        "validation": {
            "ocr_confidence": ocr_conf,
            "tracking_confidence": round(t_conf, 2),
            "inferred_parties": bool(flat.get("notes") and "inferred" in (flat.get("notes") or "")),
            "tracking_warnings": list(dict.fromkeys(warnings)),
            "conflicts": list(dict.fromkeys(conflicts)),
        },
        "_chosen_tracking": chosen,
    }
    _dayfirst_fix(details, text)
    finalize(details)
    return details


NO_POSTAL = {"HK", "AE", "QA", "KW", "BH"}  # countries that do not use postal codes


_DAYFIRST_CARRIER = re.compile(r"royal mail|parcelforce|evri|hermes|delhivery|dtdc|blue ?dart|india post|ecom express|australia post|"
                               r"dpd|colissimo|correos|poste italiane|deutsche post", re.I)


def _dayfirst_fix(details: dict, text: str) -> None:
    """'04/11/2026' is 4 November in most of the world and 11 April in the US. Decide by where the label was printed
    (sender / recipient country, or a carrier that only operates day-first); if neither says, keep US order and warn."""
    sh = details.get("shipment", {})
    key = "ship_date" if sh.get("ship_date") else ("created_date" if sh.get("created_date") else None)
    if not key: return
    m = re.search(r"(?:ship(?:ping|ped)?\s*date|date\s*shipped|posted|mailed|order\s*date|created|date)\s*[:\-]?\s*(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})\b", text, re.I)
    if not m: return
    a, b, y = (int(x) for x in m.groups())
    if a > 12 or b > 12 or a == b: return                          # not ambiguous
    countries = {str(details.get(r, {}).get("country") or "").upper() for r in ("sender", "recipient")}
    day_first = bool(countries & DAYFIRST) or bool(_DAYFIRST_CARRIER.search(str(details.get("carrier", {}).get("name") or "")))
    if day_first:
        iso = _iso(y, b, a)
        if iso: sh[key] = iso; sh[key + "_printed"] = m.group(0).split()[-1]
    else:
        details.setdefault("_date_ambiguous", True)


def finalize(d: dict) -> dict:
    """(Re)computes warnings, status and the score from the record.
    Called after building a page and again after pages are merged."""
    v = d["validation"]
    warnings = list(v.get("tracking_warnings", []))
    sender, recipient = d.get("sender", {}), d.get("recipient", {})
    carrier = d["carrier"]
    if d.pop("_date_ambiguous", False): warnings.append("date could be DD/MM or MM/DD - printed order not certain")
    if carrier["detected_from"] in ("none", "name guessed from top of label", "file name"):
        warnings.append("carrier not confirmed" + (f" ({carrier['detected_from']})" if carrier["detected_from"] != "none" else ""))
    if not d["shipment"].get("tracking_number"):
        warnings.append("no tracking number found")
    if not (recipient.get("name") or recipient.get("address") or recipient.get("company")):
        warnings.append("recipient not found")
    if not (sender.get("name") or sender.get("address") or sender.get("company")):
        warnings.append("sender not found")
    for who, p in (("recipient", recipient), ("sender", sender)):
        if (p.get("address") or p.get("city")) and not p.get("postal_code") and p.get("country") not in NO_POSTAL:
            warnings.append(f"{who} postal code not found")

    have_r = bool(recipient.get("name") or recipient.get("address"))
    have_s = bool(sender.get("name") or sender.get("address"))
    if have_r and have_s:
        p_conf = 0.7 if v.get("inferred_parties") else 1.0
    elif have_r or have_s:
        p_conf = 0.5
    else:
        p_conf = 0.15
    overall = 0.5 * v.get("tracking_confidence", 0) + 0.2 * carrier["confidence"] + 0.3 * p_conf
    if v.get("ocr_confidence"):
        overall *= 0.85 + 0.15 * min(1.0, v["ocr_confidence"] / 0.9)
    overall = round(max(0.0, min(1.0, overall)), 2)
    conflicts = v.get("conflicts", [])
    v.update({
        "status": "conflict" if conflicts else ("review" if (warnings or overall < 0.7) else "ok"),
        "confidence": overall,
        "confidence_basis": "0.5*tracking + 0.2*carrier + 0.3*parties, scaled by OCR confidence when OCR was used",
        "warnings": list(dict.fromkeys(warnings)),
    })
    return d


# ======================================================================
# Pages of the same shipment (e.g. FedEx label + customs invoice copies)
# ======================================================================
def merge_details(primary: dict, other: dict, page_no: int) -> dict:
    """Folds a later page of the same shipment (same tracking number)
    into the first. Only EMPTY slots are filled, so a clean label page is
    never overwritten by a messier invoice page."""
    for grp in ("shipment", "package", "customs", "routing"):
        for k, v in other.get(grp, {}).items():
            if k not in primary[grp] and k not in ("tracking_numbers", "tracking_sources"):
                primary[grp][k] = v
    for grp in ("sender", "recipient"):
        if not primary[grp] and other.get(grp):
            primary[grp] = other[grp]
    for r in other.get("references", []):
        _add_ref(primary["references"], r["label"], r["value"])
    known = {(u["label"], u["value"]) for u in primary["unknown_fields"]}
    for u in other.get("unknown_fields", []):
        if (u["label"], u["value"]) not in known:
            primary["unknown_fields"].append({**u, "page": page_no})
    have = {b["value"] for b in primary["barcodes"]}
    primary["barcodes"] += [b for b in other.get("barcodes", []) if b["value"] not in have]
    seen = {o["text"] for o in primary["other_lines"]}
    primary["other_lines"] += [{**o, "page": page_no} for o in other.get("other_lines", []) if o["text"] not in seen][:40]
    primary["raw_lines"] += [{**l, "page": page_no} for l in other.get("raw_lines", [])]
    primary["raw_lines"] = primary["raw_lines"][:800]
    primary["pages"] = sorted(set(primary["pages"]) | {page_no})
    primary["validation"]["tracking_warnings"] = [w for w in primary["validation"]["tracking_warnings"]]
    finalize(primary)
    return primary
