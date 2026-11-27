"""
Label field extraction (pure Python, no I/O) -- takes the text of one
shipping label plus any decoded barcode strings and returns structured
fields.

Two layers, so an unfamiliar carrier still gets real fields:
  1. A GENERIC pass that works on any layout using common wording
     (weight/dimension/date patterns, "Ship To" / "Ship From" style
     markers, tracking-shaped strings).
  2. A CARRIER refinement (UPS / FedEx / USPS / DHL / India carriers)
     that only overrides a field when it finds something better.

A field that cannot be found comes back as None -- never guessed. When
a value is inferred from position rather than a printed marker, a note
is added to `notes` so the UI can show it.
"""
from __future__ import annotations

import re
from datetime import date

FIELDS = (
    "carrier", "detected_name", "service_type", "tracking_number", "ship_date",
    "weight", "dimensions", "sender_name", "sender_address",
    "recipient_name", "recipient_address",
)

# ---------------------------------------------------------------- carriers
# (display name, text regexes that identify it, tracking regex)
CARRIERS = [
    ("DHL eCommerce", [r"DHL\s*E-?COMMERCE"], r"\b9[2-5](?:[ ]?\d){18,24}\b|\bGM\d{16,18}\b"),
    ("UPS", [r"\bUPS\b", r"UNITED PARCEL"], r"\b1Z(?:[ ]?[0-9A-Z]){16}\b"),
    ("FedEx", [r"FED\s?EX", r"FEDERAL EXPRESS"], r"\b\d{4}[ ]?\d{4}[ ]?\d{4}(?:[ ]?\d{3})?\b"),
    ("USPS", [r"\bUSPS\b", r"UNITED STATES POSTAL", r"PRIORITY MAIL", r"FIRST[- ]CLASS", r"GROUND ADVANTAGE"],
     r"\b9[2-5](?:[ ]?\d){18,24}\b"),
    ("DHL", [r"\bDHL\b"], r"\b(?:JJD|JD)\d{16,20}\b|\b\d{10}\b"),
    ("Amazon Logistics", [r"AMAZON LOGISTICS", r"\bAMZL\b"], r"\bTBA\d{9,14}\b"),
    ("OnTrac", [r"ON\s?TRAC"], r"\b[CD]\d{14}\b"),
    ("Canada Post", [r"CANADA POST", r"POSTES CANADA"], r"\b\d{16}\b"),
    ("Royal Mail", [r"ROYAL MAIL"], r"\b[A-Z]{2}\d{9}GB\b"),
    ("India Post", [r"INDIA POST", r"SPEED POST"], r"\b[A-Z]{2}\d{9}IN\b"),
    ("Blue Dart", [r"BLUE\s?DART"], r"\b\d{11}\b"),
    ("DTDC", [r"\bDTDC\b"], r"\b[A-Z]\d{8,10}\b"),
    ("Delhivery", [r"DELHIVERY"], r"\b\d{12,14}\b"),
    ("Ecom Express", [r"ECOM\s?EXPRESS"], r"\b\d{9,12}\b"),
    ("Xpressbees", [r"XPRESS\s?BEES"], r"\b\d{12,15}\b"),
    ("Aramex", [r"ARAMEX"], r"\b\d{10,11}\b"),
]

TRACKING_KEYWORDS = r"(?:tracking(?:\s*(?:no|number|#|id))?|trk|awb|waybill|way\s*bill|consignment(?:\s*no)?|docket(?:\s*no)?|lr\s*no|airway\s*bill)"

# ---------------------------------------------------------------- markers
SENDER_MARKER = re.compile(
    r"^\s*(?:ship(?:ped)?\s*from|from|sender|shipper|return\s*address|consignor|sold\s*by)\b[\s:.\-]*", re.I)
RECIP_MARKER = re.compile(
    r"^\s*(?:ship(?:ped)?\s*to|deliver(?:y)?\s*to|to|consignee|recipient|receiver|ship\s*address|attn)\b[\s:.\-]*", re.I)
# Lines that end an address block even though they are not a Ship To/From marker.
FIELD_LINE = re.compile(
    r"^\s*(?:weight|wt\b|wgt|dims?|dimensions?|ship\s*date|date|shipped|tracking|trk|awb|waybill|"
    r"service|ref(?:erence)?|invoice|po\b|dept|bill\s*(?:sender|recipient|to)|cod\b|"
    r"pkg|package|\d+\s*of\s*\d+|prepaid|payment|insured|signature|zone|sat(?:urday)?\s*delivery|"
    r"order|sku|contents|description|pcs|pieces|origin\s*id|ph(?:one)?\b[:.])", re.I)
PHONE_LINE = re.compile(
    r"^\s*(?:(?:ph|phone|tel|mob|mobile)[\s:.]*)?"
    r"(?:\+\d[\d\-\s().]{8,17}|\(?\d{3}\)?[\s.\-]?\d{3}[\s.\-]?\d{4}|\d{10,11})\s*$", re.I)
CITY_STATE_ZIP = re.compile(r".*\b[A-Z]{2},?\s+\d{5}(?:-\d{4})?\s*(?:US|USA)?\s*$")
IN_PIN = re.compile(r"^[^:#]*[A-Za-z][^:#]*[\s,][1-9]\d{5}\s*$")  # needs a word before the PIN, no "KEY:" prefix
CA_POSTAL = re.compile(r".*\b[A-Z]\d[A-Z]\s?\d[A-Z]\d\b(?:\s+CA)?\s*$")
UK_POSTCODE = re.compile(r".*\b[A-Z]{1,2}\d[A-Z\d]?\s?\d[A-Z]{2}\b\s*$")

MONTHS = {m: i + 1 for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"])}
MONTH_RE = r"(?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|SEPT|OCT|NOV|DEC)[A-Z]*"

SERVICES = [
    r"PRIORITY MAIL EXPRESS", r"PRIORITY MAIL", r"FIRST[- ]CLASS(?: PACKAGE)?(?: SERVICE)?", r"GROUND ADVANTAGE",
    r"MEDIA MAIL", r"PARCEL SELECT", r"FEDEX (?:GROUND|HOME DELIVERY|EXPRESS SAVER|2\s?DAY(?: A\.?M\.?)?|FIRST OVERNIGHT|PRIORITY OVERNIGHT|STANDARD OVERNIGHT|INTERNATIONAL (?:PRIORITY|ECONOMY))",
    r"(?:PRIORITY|STANDARD|FIRST) OVERNIGHT", r"2\s?DAY(?: A\.?M\.?)?", r"EXPRESS SAVER",
    r"UPS (?:GROUND(?: SAVER)?|NEXT DAY AIR(?: SAVER| EARLY)?|2(?:ND)? DAY AIR(?: A\.?M\.?)?|3 DAY SELECT|SUREPOST|STANDARD|WORLDWIDE (?:EXPRESS|SAVER|EXPEDITED))",
    r"EXPRESS WORLDWIDE", r"EXPRESS (?:12|9|DOMESTIC)", r"ECONOMY SELECT", r"DHL (?:EXPRESS|ECOMMERCE|PARCEL)[A-Z ]{0,15}",
    r"SPEED POST", r"SURFACE", r"AIR EXPRESS", r"GROUND", r"PRIORITY", r"ECONOMY",
]
SERVICE_RES = [re.compile(r"\b" + s + r"\b", re.I) for s in SERVICES]

GENERIC_CAPS = {
    "SHIP", "SHIP TO", "SHIP FROM", "TO", "FROM", "TRACKING", "WEIGHT", "DATE", "SERVICE", "PREPAID",
    "SHIPPING LABEL", "LABEL", "DELIVERY", "PACKAGE", "FRAGILE", "THIS SIDE UP", "HANDLE WITH CARE", "RETURN",
}


# ================================================================ helpers
US_STATES = set(
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH "
    "OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY PR GU VI AS MP".split())
STREET_SUFFIX = (r"(?:AVENUE|AVE|STREET|ST|ROAD|RD|DRIVE|DR|BOULEVARD|BLVD|LANE|LN|COURT|CT|CIRCLE|CIR|PLACE|PL|"
                 r"WAY|HIGHWAY|HWY|PIKE|TERRACE|TER|PARKWAY|PKWY|SQUARE|SQ|TRAIL|TRL)")
POSTAL_ONLY = re.compile(r"^(?:\d{5}(?:-\d{4})?(?:\s*(?:US|USA))?|[A-Z]\d[A-Z]\s?\d[A-Z]\d(?:\s*CA)?)$")
COUNTRY_LINE = re.compile(
    r"^\(?(?:(?:UNITED STATES(?: OF AMERICA)?|U\.?S\.?A?\.?|CANADA|UNITED KINGDOM|INDIA|HONG KONG|CHINA|GERMANY|"
    r"AUSTRALIA|FRANCE|JAPAN|SINGAPORE|UAE|MEXICO|ITALY|SPAIN|NETHERLANDS|BRAZIL|SOUTH AFRICA|NEW ZEALAND|IRELAND)"
    r"(?:\s+(?:US|USA|CA|GB|UK|IN|HK|CN|DE|AU|FR|JP|SG|AE|MX|IT|ES|NL|BR|ZA|NZ|IE))?|"
    r"US|USA|CA|GB|UK|IN|HK|CN|DE|AU|FR|JP|SG|AE|MX|IT|ES|NL|BR|ZA|NZ|IE)\)?$", re.I)


def _unglue_line(s: str) -> str:
    """Repairs OCR glue that breaks address detection, using only
    narrow patterns (street number + words, city+state+zip, zip+country,
    Canadian postal codes) so tracking numbers and other codes are left
    alone. Found by running real labels: '5324EASTAVE',
    'COUNTRYSIDE,IL60525', 'CHESAPEAKEVA23323', '60525US', 'R2C0T2CA'."""
    s = s.strip()
    s = re.sub(r"^[\[\]|{}<>_*~]+\s*", "", s)
    s = re.sub(r"\s*[\[\]|{}<>_*~]+$", "", s)
    s = re.sub(r"^(TO)(?=[A-Z][a-z]{2,})", r"\1 ", s)            # 'TOMeena Valke'
    s = re.sub(r"(?<=[A-Z]{2})0(?=[A-Z]{2})", "O", s)           # 'WALLB0ARD', 'COR0NA'
    if ":" in s or len(s) > 45:
        return s
    # street number glued to words: '5324EASTAVE', '708MARKSRD', '19THAVE'
    m = re.fullmatch(r"(\d{1,6})([A-Za-z]{3,}(?:\s.*)?)", s)
    if m:
        num, tail = m.group(1), m.group(2)
        ordinal = re.match(r"(?i)(ST|ND|RD|TH)(?=[A-Za-z]{2,})", tail)
        if ordinal:
            num, tail = num + tail[:2], tail[2:]
        first, _, rest = tail.partition(" ")
        sm = re.fullmatch(rf"([A-Za-z]{{3,}}?)({STREET_SUFFIX})", first, re.I)
        first = f"{sm.group(1)} {sm.group(2)}" if sm else first
        return f"{num} {first}" + (f" {rest}" if rest else "")
    # city + state + zip glued: 'COUNTRYSIDE,IL60525', 'CHESAPEAKEVA23323'
    m = re.fullmatch(r"([A-Za-z][A-Za-z .'\-]*?),?\s*([A-Z]{2})\s*(\d{5}(?:-\d{4})?)(\s*(?:US|USA))?", s)
    if m and m.group(2) in US_STATES and not re.search(r"[A-Za-z],?\s[A-Z]{2}\s\d{5}", s):
        city = m.group(1).strip(" ,")
        if len(city) >= 3:
            return f"{city}, {m.group(2)} {m.group(3)}" + (" US" if m.group(4) else "")
    m = re.fullmatch(r"(\d{5}(?:-\d{4})?)(US|USA)", s)            # '60525US'
    if m:
        return f"{m.group(1)} {m.group(2)}"
    m = re.fullmatch(r"([A-Z]\d[A-Z])\s?(\d[A-Z]\d)\s*(CA)?", s)      # 'R2C0T2CA'
    if m:
        return f"{m.group(1)} {m.group(2)}" + (f" {m.group(3)}" if m.group(3) else "")
    return s


def _merge_city_lines(lines: list[str]) -> list[str]:
    """Some labels print city, state and postal code on three separate
    lines ('Countryside' / 'IL' / '60525 US'); rejoin them."""
    out: list[str] = []
    i = 0
    while i < len(lines):
        if (i + 2 < len(lines) and re.fullmatch(r"[A-Za-z][A-Za-z .'\-]{1,30}", lines[i])
                and re.fullmatch(r"[A-Z]{2}", lines[i + 1]) and POSTAL_ONLY.match(lines[i + 2])):
            out.append(f"{lines[i]}, {lines[i + 1]} {lines[i + 2]}")
            i += 3
            continue
        out.append(lines[i])
        i += 1
    return out


_NAME_PHONE = re.compile(r"^([A-Za-z][A-Za-z .,'&\-]{2,40}?)\s+(\(?\d{3}\)?[\s.\-]?\d{3}[\s.\-]?\d{4})$")


def _clean_lines(text: str) -> list[str]:
    raw = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.replace("\r", "\n").split("\n")]
    out: list[str] = []
    for ln in raw:
        ln = _unglue_line(ln) if ln else ln
        m = _NAME_PHONE.match(ln)
        if m:                       # 'SHIPPING DEPT.  7576224580' (UPS prints the phone on the name row)
            out += [m.group(2), m.group(1)]
        else:
            out.append(ln)
    return _merge_city_lines(out)


def _norm_digits(s: str) -> str:
    return re.sub(r"[ \-]", "", s)


VALUE_LINE = re.compile(
    r"^\s*(?:\d+(?:[.,]\d+)?\s*(?:lbs?|kgs?|oz|g)\b|\d+(?:\.\d+)?\s*[xX×]\s*\d+(?:\.\d+)?\s*[xX×]|"
    r"(?:\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|\d{4}-\d{2}-\d{2})\s*$)", re.I)


def _is_stop(line: str) -> bool:
    return bool(SENDER_MARKER.match(line) or RECIP_MARKER.match(line)
                or FIELD_LINE.match(line) or VALUE_LINE.match(line))


def _strip_marker(line: str, marker: re.Pattern) -> str:
    return marker.sub("", line, count=1).strip(" :.-")


def address_block(lines: list[str], idx: int, marker: re.Pattern, max_lines: int = 6,
                  contacts: list | None = None, span: list | None = None) -> list[str]:
    """Collects the block of lines belonging to the marker at lines[idx].
    SHARED by every sender/recipient branch. It stops at the next marker
    (Ship To / From / TO ...), the next field line (weight, date,
    tracking ...), a barcode-like code, a blank line once started -- and,
    importantly, right after the city/state/postal line (plus an optional
    country and phone line), so trailing routing text is not swallowed."""
    block: list[str] = []
    last = idx
    inline = _strip_marker(lines[idx], marker)
    if inline:
        block.append(inline)
    pos = idx + 1
    end = min(len(lines), idx + 1 + max_lines + 4)
    while pos < end:
        ln = lines[pos]
        if not ln:
            if block:
                break
            pos += 1
            continue
        if block and re.fullmatch(r"(?i)(?:p\.?\s?o\.?(?:\s*box)?|rr|box)\s*#?\s*\d+", ln.strip()):
            block.append(ln)          # "PO 4375" inside an address (no colon) is a PO box, not a PO-number field
            last = pos; pos += 1; continue
        if _is_stop(ln):
            break
        if re.fullmatch(r"[\d \-]{12,}", ln):
            break
        if PHONE_LINE.match(ln):
            if contacts is not None:
                contacts.append(ln)
            last = pos
            pos += 1
            continue
        if re.fullmatch(r"\d{6,9}", ln) or (re.fullmatch(r"\S{10,}", ln) and len(re.findall(r"\d", ln)) >= 6):
            break  # a bare code / barcode text, not address
        block.append(ln)
        last = pos
        if _looks_like_address_end(ln):
            for j in (pos + 1, pos + 2):  # optional country / phone lines right after the postal line
                if j < len(lines) and lines[j]:
                    if COUNTRY_LINE.match(lines[j]):
                        block.append(lines[j])
                        last = j
                    elif PHONE_LINE.match(lines[j]):
                        if contacts is not None:
                            contacts.append(lines[j])
                        last = j
                    else:
                        break
            break
        if len(block) >= max_lines:
            break
        pos += 1
    if span is not None:
        span[:] = [idx, last]
    return block


def _split_name_address(block: list[str]) -> tuple[str | None, str | None]:
    if not block:
        return None, None
    name = block[0]
    rest = block[1:]
    if not rest:
        # a single line: if it looks like an address (digits + street words) it is not a name
        if re.search(r"\d", name) and len(name.split()) > 3:
            return None, name
        return name, None
    return name, ", ".join(rest)


def _looks_like_address_end(line: str) -> bool:
    return bool(CITY_STATE_ZIP.match(line) or IN_PIN.match(line) or CA_POSTAL.match(line)
                or UK_POSTCODE.match(line) or POSTAL_ONLY.match(line))


DAYFIRST = {"GB", "UK", "IE", "IN", "AU", "NZ", "ZA", "DE", "FR", "IT", "ES", "NL", "BE", "PT", "BR", "AR", "TR", "RU", "PL", "SG", "MY", "ID",
            "TH", "VN", "HK", "AE", "SA", "EG", "PK", "BD", "LK", "KE", "NG"}


def _parse_date(raw: str, dayfirst: bool = False) -> str | None:
    s = raw.strip().upper()
    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    if m:
        return _iso(int(m[1]), int(m[2]), int(m[3]))
    m = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})", s)
    if m:
        a, b, y = int(m[1]), int(m[2]), int(m[3])
        y += 2000 if y < 100 else 0
        # Ambiguous: 03/04/2026. A first number > 12 can only be a day.
        if a > 12:
            return _iso(y, b, a)
        if dayfirst and b <= 12:
            return _iso(y, b, a)            # label printed in a day-first country
        return _iso(y, a, b)  # US order by default; note: not verifiable from the label alone
    m = re.fullmatch(rf"(\d{{1,2}})[ \-]?({MONTH_RE})[ ,\-]*(\d{{2,4}})", s)
    if m:
        y = int(m[3]); y += 2000 if y < 100 else 0
        return _iso(y, MONTHS[m[2][:3]], int(m[1]))
    m = re.fullmatch(rf"({MONTH_RE})[ \-]?(\d{{1,2}})(?:ST|ND|RD|TH)?[ ,\-]*(\d{{2,4}})", s)
    if m:
        y = int(m[3]); y += 2000 if y < 100 else 0
        return _iso(y, MONTHS[m[1][:3]], int(m[2]))
    return None


def _iso(y: int, mth: int, d: int) -> str | None:
    try:
        return date(y, mth, d).isoformat()
    except ValueError:
        return None


DATE_PATTERN = (
    rf"\d{{4}}[-/.]\d{{1,2}}[-/.]\d{{1,2}}|\d{{1,2}}[-/.]\d{{1,2}}[-/.]\d{{2,4}}|"
    rf"\d{{1,2}}[ \-]?{MONTH_RE}[ ,\-]*\d{{2,4}}|{MONTH_RE}[ \-]?\d{{1,2}}(?:st|nd|rd|th)?[ ,\-]*\d{{2,4}}"
)


# ================================================================ generic fields
def find_carrier(text: str) -> str | None:
    up = text.upper()
    for name, patterns, _ in CARRIERS:
        if any(re.search(p, up) for p in patterns):
            return name
    return None


CANON_SERVICES = [
    "PRIORITY MAIL EXPRESS", "PRIORITY MAIL", "USPS GROUND ADVANTAGE", "GROUND ADVANTAGE", "USPS PARCEL SELECT",
    "PARCEL SELECT", "MEDIA MAIL", "FIRST-CLASS PACKAGE", "FIRST-CLASS MAIL",
    "FEDEX INTERNATIONAL ECONOMY", "FEDEX INTERNATIONAL PRIORITY", "INTL ECONOMY", "INTL PRIORITY",
    "FEDEX HOME DELIVERY", "FEDEX GROUND", "FEDEX EXPRESS SAVER", "FEDEX 2DAY", "FEDEX PRIORITY OVERNIGHT",
    "FEDEX STANDARD OVERNIGHT", "FEDEX FIRST OVERNIGHT",
    "UPS NEXT DAY AIR SAVER", "UPS NEXT DAY AIR", "UPS 2ND DAY AIR", "UPS 3 DAY SELECT", "UPS GROUND SAVER",
    "UPS GROUND", "UPS SUREPOST", "UPS WORLDWIDE EXPRESS", "UPS WORLDWIDE SAVER", "UPS STANDARD",
    "EXPRESS WORLDWIDE", "ECONOMY SELECT", "SPEED POST",
]


def find_service(text: str) -> str | None:
    m = re.search(r"service(?:\s*type)?\s*[:\-]\s*([A-Za-z0-9 .\-/]{3,40})", text, re.I)
    if m:
        return m.group(1).strip().rstrip(".")
    squashed = re.sub(r"[^A-Z0-9]", "", text.upper())
    for canon in CANON_SERVICES:
        if re.sub(r"[^A-Z0-9]", "", canon) in squashed:
            return canon
    for rx in SERVICE_RES:
        m = rx.search(text)
        if m:
            return re.sub(r"\s+", " ", m.group(0)).strip()
    return None


def find_weight(text: str) -> str | None:
    lo = re.search(r"\b(\d+)\s*lbs?\.?\s+(\d+(?:\.\d+)?)\s*oz\b", text, re.I)   # USPS: '0 lb 4 oz'
    if lo:
        return f"{lo.group(1)} lb {lo.group(2)} oz"
    kw = re.search(
        r"\b(?:weight|wt|wgt|gross\s*wt|chargeable)[^\d\n]{0,14}(\d+(?:[.,]\d+)?)\s*(lbs?|lb|kgs?|kg|oz|g|grams?)?\b", text, re.I)
    if kw:
        val = kw.group(1).replace(",", ".")
        unit = (kw.group(2) or "").lower()
        return f"{val} {unit}".strip() if unit else f"{val} (unit not printed)"
    m = re.search(r"\b(\d+(?:[.,]\d+)?)\s*(lbs?|kgs?|oz)\b", text, re.I)
    if m:
        return f"{m.group(1).replace(',', '.')} {m.group(2).lower()}"
    return None


def find_dimensions(text: str) -> str | None:
    m = re.search(
        r"(\d+(?:\.\d+)?)\s*[xX×*]\s*(\d+(?:\.\d+)?)\s*[xX×*]\s*(\d+(?:\.\d+)?)\s*(in|inch|inches|cm|mm)?\b", text)
    if m:
        unit = (m.group(4) or "").lower()
        return f"{m.group(1)} x {m.group(2)} x {m.group(3)}" + (f" {unit}" if unit else "")
    return None


def find_ship_date(text: str) -> str | None:
    kw = re.search(
        rf"(?:ship(?:ping|ped)?\s*date|date\s*shipped|date\s*of\s*shipment|pick-?up\s*date|dispatch\s*date|"
        rf"invoice\s*date|order\s*date|date)\s*[:\-]?\s*({DATE_PATTERN})", text, re.I)
    if kw:
        return _parse_date(kw.group(1)) or kw.group(1).strip()
    for m in re.finditer(DATE_PATTERN, text, re.I):
        raw = m.group(0)
        if m.start() > 0 and text[m.start() - 1].isalpha(): continue                  # 'XOL26.09.15': stuck to letters = a form code
        if re.fullmatch(r"\d{1,2}\.\d{1,2}\.\d{2}", raw): continue                        # dd.mm.yy with no label: a version stamp, not a ship date
        parsed = _parse_date(raw)
        if parsed:
            return parsed
    return None


def _clean_tracking(raw: str) -> str:
    return _norm_digits(raw).upper()


def tracking_from_barcodes(barcodes: list[str], carrier: str | None) -> str | None:
    """Barcodes are the most reliable source -- but carriers wrap the
    tracking number in routing data, so unwrap the known cases."""
    cands = []
    for raw in barcodes:
        b = _clean_tracking(raw)
        m = re.search(r"1Z[0-9A-Z]{16}", b)
        if m:
            cands.append((0, m.group(0)))
            continue
        m = re.search(r"9[2-5]\d{18,24}$", b)
        if m and (b.startswith("420") or len(b) <= 26):  # USPS, optionally prefixed by 420+ZIP
            cands.append((1, m.group(0)))
            continue
        if b.isdigit() and len(b) == 34:  # FedEx Express: routing prefix + 12-digit number
            cands.append((1, b[-12:]))
            continue
        if b.isdigit() and 12 <= len(b) <= 22:
            cands.append((2, b))
            continue
        if re.fullmatch(r"[A-Z0-9]{8,30}", b):
            cands.append((3, b))
    if not cands:
        return None
    cands.sort(key=lambda c: c[0])
    return cands[0][1]


def find_tracking_text(text: str, carrier: str | None) -> str | None:
    flat = text.upper()
    # 1. number printed next to a tracking-style keyword
    m = re.search(TRACKING_KEYWORDS + r"[^A-Z0-9\n]{0,6}([A-Z0-9][A-Z0-9 \-]{7,32})", flat, re.I)
    if m:
        cand = _clean_tracking(m.group(1))
        ups = re.match(r"1Z[0-9A-Z]{16}", cand)
        if ups:
            return ups.group(0)  # drop words OCR glued after the number ('...1962UPS2NDDAYAIR2')
        if len(cand) >= 8 and re.search(r"\d{5}", cand):
            return cand
    # 2. carrier-specific shape
    for name, _, rx in CARRIERS:
        if carrier and name != carrier:
            continue
        m = re.search(rx, flat)
        if m:
            return _clean_tracking(m.group(0))
    # 3. unknown carrier: any UPS/USPS/S10-looking string
    for rx in (r"\b1Z(?:[ ]?[0-9A-Z]){16}\b", r"\b9[2-5](?:[ ]?\d){18,24}\b", r"\b[A-Z]{2}\d{9}[A-Z]{2}\b"):
        m = re.search(rx, flat)
        if m:
            return _clean_tracking(m.group(0))
    return None


def guess_company_name(lines: list[str]) -> str | None:
    for ln in lines[:8]:
        t = ln.strip()
        if not (3 <= len(t) <= 40):
            continue
        letters = [c for c in t if c.isalpha()]
        if len(letters) < 3 or sum(c.isupper() for c in letters) / len(letters) < 0.85:
            continue
        if t.upper() in GENERIC_CAPS or _is_stop(t) or re.search(r"\d{4,}", t):
            continue
        if COUNTRY_LINE.match(t) or STREET_WORDS.search(t):          # 'GERMANY' or '5 HIGH STREET' is an address line, not a company
            continue
        return t
    return None


# ================================================================ parties
STREET_WORDS = re.compile(
    r"\b(?:st|street|ave|avenue|rd|road|blvd|boulevard|dr|drive|ln|lane|way|ct|court|pl|place|hwy|highway|"
    r"suite|ste|apt|unit|floor|flat|plot|sector|nagar|colony|layout|block|main|cross|marg|lane)\b", re.I)


_BOILER = re.compile(
    r"\b(?:postage|paid|usps|ship|mailed|created|rdc|fedex|ups|dhl|express|priority|ground|first[- ]class|label|"
    r"tracking|trk|service|bill|date|weight|ref|inv|desc|customs|apis?|copy|pouch|form|sign)\b", re.I)
_HEADERISH = re.compile(r"(?i)\b(?:logistics|express|courier|cargo|freight|parcel|delivery|post|mail|transport|carriers?)\b")
_SECONDARY = re.compile(r"^(?:apt|ste|suite|unit|floor|fl|rm|room|bldg|building|#)\b|^\d{1,5}$|^(?:p\.?\s?o\.?(?:\s*box)?|rr|r\.r\.|box|site|comp|stn|station)\s*#?\s*\d+", re.I)


def _name_ok(ln: str) -> bool:
    return bool(ln and not re.search(r"[:#\d]", ln) and len(ln.split()) <= 5 and len(ln) <= 40
                and not ln[0].islower() and not _is_stop(ln) and not _looks_like_address_end(ln)
                and not PHONE_LINE.match(ln) and not _BOILER.search(ln) and not COUNTRY_LINE.match(ln))


def _street_ok(ln: str) -> bool:
    return bool(ln and not re.search(r"[:#]", ln) and len(ln.split()) <= 8 and not _is_stop(ln)
                and not _looks_like_address_end(ln) and not PHONE_LINE.match(ln)
                and (re.match(r"^\d+[A-Za-z0-9 .#/\-]*[A-Za-z]", ln) or _SECONDARY.match(ln)
                     or (STREET_WORDS.search(ln) and not _BOILER.search(ln))))


def _block_ending_at(lines: list[str], end: int, header: str | None) -> tuple[int, int, list[str], list[str]]:
    """Reads an unmarked address block around a city/postal line:
    country / phone lines just after it, then upwards the street lines
    (up to 3), then name lines (up to 3). Boilerplate such as 'US
    POSTAGE' or sentences stop the walk, so they cannot become a name.
    Returns (start, end, lines, phones)."""
    block = [lines[end]]
    phones: list[str] = []
    stop = end
    for j in (end + 1, end + 2):  # optional country / phone lines
        if j < len(lines) and lines[j]:
            if COUNTRY_LINE.match(lines[j]):
                block.append(lines[j])
                stop = j
            elif PHONE_LINE.match(lines[j]):
                phones.append(lines[j])
                stop = j
            else:
                break
    i = end - 1
    street = 0
    while i >= 0 and street < 3 and _street_ok(lines[i]):
        block.insert(0, lines[i])
        street += 1
        i -= 1
    names = 0; odd_used = False; max_names = 3
    while i >= 0 and names < max_names:
        ln = lines[i]
        is_header = bool(header and ln.strip().upper() == header.strip().upper() and i == 0
                         and _HEADERISH.search(ln))
        odd = (not _name_ok(ln) and not _is_stop(ln) and not is_header and not odd_used and block
               and len(re.findall(r"[A-Za-z]", ln)) >= 6 and not COUNTRY_LINE.match(ln) and not PHONE_LINE.match(ln)
               and not re.search(r"\b\d{5}(?:-\d{4})?\b", ln) and not CITY_STATE_ZIP.match(ln)       # a city / postal line belongs to a different block
               and not re.match(r"^\s*(?:sign|cad|ref|inv|po|dept|origin|bill|no\s+eei)\b", ln, re.I))
        if odd:                                              # e.g. 'YE^ILTEPE MAHALLESI 8016.SOKAK NO:' - still an address line
            odd_used = True; block.insert(0, ln); i -= 1; max_names = 5; continue
        if not _name_ok(ln) or is_header:
            break
        block.insert(0, ln)
        names += 1
        i -= 1
    if i >= 0 and PHONE_LINE.match(lines[i] or ""):  # phone printed just above the block
        phones.append(lines[i])
    return i + 1, stop, block, phones


def _first_valid_marker(lines, marker, contacts, span_out):
    """First marker line whose block really looks like an address (has a
    city/postal line or at least 3 lines). A lone 'TO' followed by '(CA)'
    is not an address."""
    for i, l in enumerate(lines):
        if marker.match(l):
            sp: list = []
            ct: list = []
            blk = address_block(lines, i, marker, contacts=ct, span=sp)
            if any(_looks_like_address_end(x) for x in blk) or len(blk) >= 3:
                contacts.extend(ct)
                span_out[:] = sp
                return i, blk
    return None, []


def find_parties(lines: list[str], header: str | None = None) -> dict:
    out = {k: None for k in ("sender_name", "sender_address", "recipient_name", "recipient_address")}
    notes: list[str] = []
    ranges: list[tuple[int, int]] = []
    contacts: dict[str, list] = {"sender": [], "recipient": []}
    raw_blocks: dict[str, list[str]] = {"sender": [], "recipient": []}

    sp_s: list = []
    sp_r: list = []
    sender_idx, sblk = _first_valid_marker(lines, SENDER_MARKER, contacts["sender"], sp_s)
    recip_idx, rblk = _first_valid_marker(lines, RECIP_MARKER, contacts["recipient"], sp_r)
    sender_range = tuple(sp_s) if sender_idx is not None else None
    recip_span = tuple(sp_r) if recip_idx is not None else None
    if sender_idx is not None:
        out["sender_name"], out["sender_address"] = _split_name_address(sblk)
        ranges.append(sender_range)
        raw_blocks["sender"] = sblk
    if recip_idx is not None:
        out["recipient_name"], out["recipient_address"] = _split_name_address(rblk)
        ranges.append(recip_span)
        raw_blocks["recipient"] = rblk

    need_sender = not (out["sender_name"] or out["sender_address"])
    need_recip = not (out["recipient_name"] or out["recipient_address"])
    if not (need_sender or need_recip):
        return {**out, "_notes": notes, "_ranges": ranges, "_contacts": contacts, "_blocks": raw_blocks}

    # Unmarked blocks: anything that ends in a city/postal line.
    blocks = []  # (start, end, lines, phones)
    for i, ln in enumerate(lines):
        if ln and _looks_like_address_end(ln) and not POSTAL_ONLY.match(ln):
            start, stop, blk, phones = _block_ending_at(lines, i, header)
            if len(blk) >= 2:
                blocks.append((start, stop, blk, phones))
    if sender_range:
        blocks = [b for b in blocks if not (sender_range[0] <= b[1] <= sender_range[1])]
    if recip_span:
        blocks = [b for b in blocks if not (recip_span[0] <= b[1] <= recip_span[1])]

    def take(role: str, b):
        out[f"{role}_name"], out[f"{role}_address"] = _split_name_address(b[2])
        raw_blocks[role] = b[2]
        contacts[role].extend(b[3])

    if need_sender and recip_idx is not None:
        before = [b for b in blocks if b[1] < recip_idx]
        if before:
            take("sender", before[-1])
            notes.append("sender inferred from address position (no 'From' marker)")
    elif need_recip and sender_idx is not None:
        after = [b for b in blocks if b[0] > (sender_range[0] if sender_range else -1)]
        if after:
            take("recipient", after[0])
            notes.append("recipient inferred from address position (no 'To' marker)")
    elif need_sender and need_recip:
        if len(blocks) >= 2:
            take("sender", blocks[0])
            take("recipient", blocks[-1])
            notes.append("sender and recipient inferred from address order (no markers; first = sender)")
        elif len(blocks) == 1:
            take("recipient", blocks[0])
            notes.append("recipient inferred from the only address block (no markers)")
    for b in blocks:
        ranges.append((b[0], b[1]))
    return {**out, "_notes": notes, "_ranges": ranges, "_contacts": contacts, "_blocks": raw_blocks}


# ================================================================ OCR clean-up
_GLUED = r"(?=(?:GROUND|NEXT|2ND|3RD|3DAY|STANDARD|SURE|WORLDWIDE|EXPRESS|PRIORITY|HOME|FIRST|ECONOMY|2DAY|OVERNIGHT|SAVER)\w*)"


def fix_ocr(text: str) -> str:
    """Repairs the mistakes OCR makes most often on labels, found by
    testing on real OCR output: 'Ibs' for 'lbs', a zero inside a state
    code ('C0 80202'), and carrier names glued to the service word
    ('UPSGROUND')."""
    text = re.sub(r"(?<=\d)0(?=CT\d{2})", "O", text)  # '010CT26' -> '01OCT26'
    text = re.sub(r"\b0CT\b", "OCT", text); text = re.sub(r"\bN0V\b", "NOV", text)   # '07 0CT 2026' -> '07 OCT 2026'
    text = text.replace("quot;", '"').replace("&amp;", "&")  # HTML-entity glitch seen in FedEx PDF text layers
    text = re.sub(r"(\d)\s*[Il1|]bs?\b", r"\1 lbs", text)
    text = re.sub(r"\b([A-Z])0(\s+\d{5}(?:-\d{4})?)\b", r"\1O\2", text)
    text = re.sub(r"\b0([A-Z])(\s+\d{5}(?:-\d{4})?)\b", r"O\1\2", text)
    text = re.sub(r"\b(UPS|FEDEX|USPS|DHL)" + _GLUED, r"\1 ", text, flags=re.I)
    # Canadian postal code is letter-digit-letter digit-letter-digit; OCR reads the digit 0 as letter O ("VOJ 2N0")
    def _ca_postal(m):
        a, b, c, sp, d, e, f = m.groups()
        return f"{a}{'0' if b == 'O' else b}{c}{sp}{d}{e}{'0' if f == 'O' else f}"
    text = re.sub(r"\b([A-Z])([O0])([A-Z])(\s?)(\d)([A-Z])([O0\d])\b", _ca_postal, text)
    return text


# ================================================================ main entry
def extract_fields(text: str, barcodes: list[str] | None = None) -> dict:
    barcodes = barcodes or []
    text = fix_ocr(text or "")
    lines = _clean_lines(text)
    result: dict = {k: None for k in FIELDS}
    notes: list[str] = []

    # ---- generic pass
    carrier = find_carrier(text)
    result["carrier"] = carrier
    result["service_type"] = find_service(text)
    result["weight"] = find_weight(text)
    result["dimensions"] = find_dimensions(text)
    result["ship_date"] = find_ship_date(text)
    result["tracking_number"] = tracking_from_barcodes(barcodes, carrier) or find_tracking_text(text, carrier)
    parties = find_parties(lines, header=guess_company_name(lines))
    notes += parties.pop("_notes")
    parties.pop("_ranges", None)
    parties.pop("_contacts", None)
    parties.pop("_blocks", None)
    result.update(parties)

    # ---- carrier refinement (only overwrites when it finds something better)
    if carrier:
        for name, _, rx in CARRIERS:
            if name == carrier and not result["tracking_number"]:
                m = re.search(rx, text.upper())
                if m:
                    result["tracking_number"] = _clean_tracking(m.group(0))

    if not carrier:
        result["detected_name"] = guess_company_name(lines)
        result["carrier"] = result["detected_name"] or "Unknown"
        notes.append("carrier not recognised; name guessed from top of label" if result["detected_name"]
                     else "carrier not recognised")
    else:
        result["detected_name"] = carrier

    if result["weight"] and "unit not printed" in result["weight"]:
        notes.append("weight unit not printed on label")
    if result["ship_date"] and re.fullmatch(r"\d{4}-\d{2}-\d{2}", result["ship_date"]):
        raw = re.search(r"\b\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}\b", text)
        if raw and int(raw.group(0).replace("/", "-").replace(".", "-").split("-")[0]) <= 12 \
                and int(raw.group(0).replace("/", "-").replace(".", "-").split("-")[1]) <= 12:
            notes.append("date is ambiguous (day/month); read as month/day")

    result["notes"] = "; ".join(dict.fromkeys(notes)) or None
    return result
