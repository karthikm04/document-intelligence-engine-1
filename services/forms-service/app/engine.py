"""Geometry-based commercial-invoice reader. No carrier names anywhere: wording comes from fields.json."""
import re, json, os
from . import geom
try:
    from rapidfuzz import fuzz as _fuzz
except Exception:                                    # fuzzy matching is a bonus, never a requirement
    _fuzz = None

def _plain(p):
    """A regex that is really just a phrase ('invoice date', 'ship to') -> that phrase, else None."""
    q = re.sub(r"\\(.)", r"\1", p)
    return None if re.search(r"[.*+?()\[\]|^$]", q) else q.lower()

HERE = os.path.dirname(os.path.abspath(__file__))
OVERRIDE = os.getenv("FORMS_FIELDS_OVERRIDE", "/data/forms/fields_override.json")

def load_fields():
    f = json.load(open(os.path.join(HERE, "fields.json")))
    if os.path.exists(OVERRIDE):                      # synonyms added from the UI are merged in
        o = json.load(open(OVERRIDE))
        for grp, d in o.items():
            if grp in f and isinstance(f[grp], dict):
                for k, v in d.items(): f[grp][k] = list(dict.fromkeys(f[grp].get(k, []) + v))
    return f

_money = re.compile(r"^\d[\d,]*\.\d{2,}$")
_num = re.compile(r"^\d+(?:\.\d+)?$")
_hs = re.compile(r"^\d{4}[.\d]{2,12}$")
norm = lambda s: re.sub(r"\s+", " ", s.strip().rstrip(":").strip()).lower()
def tofloat(s):
    try: return float(str(s).replace(",", ""))
    except Exception: return None

class Reader:
    def __init__(self, F):
        self.F = F
        self.keyres = {g: {k: [re.compile(rf"^(?:{p})$", re.I) for p in ps] for k, ps in F[g].items()} for g in ("header", "totals")}
        self.sec = {k: [re.compile(rf"^(?:{p})$", re.I) for p in ps] for k, ps in F["sections"].items()}
        self.pk = {k: [re.compile(rf"^(?:{p})$", re.I) for p in ps] for k, ps in F["party_keys"].items()}
        self.stops = [re.compile(rf"^(?:{p})$", re.I) for p in F["block_stops"]]
        self.skip = [re.compile(rf"^(?:{p})$", re.I) for p in F["skip_in_party"]]
        self.fuzzy = {g: [(k, ph) for k, ps in F[g].items() for ph in filter(None, map(_plain, ps)) if len(ph) >= 6] for g in ("header", "totals")}
        self.units = set(u.upper() for u in F["units"])
        self.countries = set(F["countries"])

    # ---- key detection -------------------------------------------------
    def split_key(self, text):
        """'Waybill Number: X1' -> ('waybill number', 'X1'); 'Subtotal:' -> ('subtotal','')"""
        t = text.strip()
        if ":" in t:
            k, v = t.split(":", 1); return norm(k), v.strip()
        return norm(t), ""
    def classify_key(self, key, groups=("header", "totals"), fuzzy=True):
        for g in groups:
            for field, res in self.keyres[g].items():
                if any(r.match(key) for r in res): return g, field
        if fuzzy and _fuzz and 6 <= len(key) <= 40:       # typos / OCR noise: 'invoce number', 'tracking numbar'
            best = (0, None)
            for g in groups:
                for field, ph in self.fuzzy[g]:
                    sc = _fuzz.ratio(key, ph)
                    if sc > best[0]: best = (sc, (g, field))
            if best[0] >= 90: return best[1]
        return None
    def party_key(self, key):
        for field, res in self.pk.items():
            if any(r.match(key) for r in res): return field
        return None
    def section(self, text):
        k = norm(text)
        for name, res in self.sec.items():
            if any(r.match(k) for r in res): return name
        return None
    def is_any_key(self, c):
        if ":" in c["t"]: return True
        k = norm(c["t"])
        return bool(self.classify_key(k) or self.party_key(k) or self.section(c["t"]))

    # ---- value lookup --------------------------------------------------
    def value_for(self, key_cell, cells, below_dy=24, right_dx=260, wrapped=False):
        k, inline = self.split_key(key_cell["t"])
        if inline: return inline
        yc = (key_cell["y0"] + key_cell["y1"]) / 2
        if wrapped:      # key wrapped over two lines: its value sits on the line above, so look there first
            ab = [c for c in cells if -1 < key_cell["y0"] - c["y1"] < 8 and key_cell["x0"] - 30 <= c["x0"] < key_cell["x1"] + 60
                  and not self.is_any_key(c) and len(c["t"]) <= 24]
            if ab:
                v = min(ab, key=lambda c: c["y0"])["t"]
                for pre in self.F.get("above_strip", []): v = re.sub(rf"(?i)^{pre}", "", v).strip()
                if v: return v
        right = [c for c in cells if c is not key_cell and abs((c["y0"]+c["y1"])/2 - yc) < 9 and c["x0"] >= key_cell["x1"] - 1
                 and c["x0"] - key_cell["x1"] < right_dx and not self.is_any_key(c)]
        if right:
            # nearest in height first, then nearest to the key; stop if another key sits between them
            c = min(right, key=lambda c: (round(abs((c["y0"]+c["y1"])/2 - yc)/3), c["x0"]))
            between = [k for k in cells if k is not key_cell and self.is_any_key(k) and abs((k["y0"]+k["y1"])/2 - yc) < 4
                       and key_cell["x1"] <= k["x0"] < c["x0"]]
            if not between: return c["t"]
        below = sorted([c for c in cells if ((c["y0"] > key_cell["y1"] - 1) or ((c["y0"] + c["y1"]) / 2 - yc > 6)) and c["y0"] - key_cell["y1"] < below_dy
                        and abs(c["x0"] - key_cell["x0"]) < 18], key=lambda c: c["y0"])
        if below and not self.is_any_key(below[0]): return below[0]["t"]      # a key right below means this one is empty
        if below: return ""
        above = [c for c in cells if -1 < key_cell["y0"] - c["y1"] < 8 and key_cell["x0"] - 30 <= c["x0"] < key_cell["x1"] + 60
                 and not self.is_any_key(c) and len(c["t"]) <= 24]
        if above and (wrapped or key_cell["t"].strip().lower().startswith(("of ", "for "))):    # key wrapped over two lines, value sits between
            v = min(above, key=lambda c: c["y0"])["t"]
            for pre in self.F.get("above_strip", []): v = re.sub(rf"(?i)^{pre}", "", v).strip()
            return v
        return ""

    def value_below(self, key_cell, cells, dy=22):
        kc = (key_cell["y0"] + key_cell["y1"]) / 2
        b = sorted([c for c in cells if 4 < (c["y0"] + c["y1"]) / 2 - kc < dy and abs(c["x0"] - key_cell["x0"]) < 14], key=lambda c: c["y0"])
        return b[0]["t"] if b and not self.is_any_key(b[0]) and len(b[0]["t"]) <= 60 else None

    # ---- one page ------------------------------------------------------
    def header_and_totals(self, pg):
        hdr, tot = {}, {}
        for c in pg["cells"]:
            k, _ = self.split_key(c["t"])
            hit = self.classify_key(k); wrapped = False
            if not hit and c["t"].strip().endswith(":"):          # key glued to a neighbouring word ("...LBS/KGS) of Sale:")
                ws = k.split()
                for n in (3, 2):
                    if len(ws) > n and self.classify_key(" ".join(ws[-n:])):
                        hit = self.classify_key(" ".join(ws[-n:])); wrapped = True; break
            if hit and ":" not in c["t"] and hit[1] not in ("subtotal",):
                # no colon: accept only a header-type key that has its value directly underneath (small label over value)
                if hit[0] != "header" or not self.value_below(c, pg["cells"]): continue
            elif not hit: continue
            g, field = hit
            if field == "other" and ":" not in c["t"]: continue
            v = self.value_for(c, pg["cells"], wrapped=wrapped)
            if g == "totals":
                m = re.match(r"^([A-Z]{3})\s+(\d[\d,]*\.\d{2})$", v or "")     # 'USD 125.00'
                if m: hdr.setdefault("currency", m.group(1)); v = m.group(2)
            if v and field not in (hdr if g == "header" else tot): (hdr if g == "header" else tot)[field] = v
        return hdr, tot

    def gutter(self, pg):
        right = [c for c in pg["cells"] if self.section(c["t"]) and c["x0"] > 250]
        if right: return min(c["x0"] for c in right) - 3
        keys = [c for c in pg["cells"] if c["x0"] >= 250 and ":" in c["t"] and self.classify_key(self.split_key(c["t"])[0])]
        return min(c["x0"] for c in keys) - 3 if len(keys) >= 3 else pg["w"]

    def table_header(self, pg):
        desc = [c for c in pg["cells"] if re.search(r"\bdescription\b|^item$|^goods$", norm(c["t"])) and len(c["t"]) < 40]
        best = None
        for d in desc:
            near = [c for c in pg["cells"] if -14 <= c["y0"] - d["y0"] <= 3]
            txt = " ".join(norm(c["t"]) for c in near)
            if re.search(r"value|total|price|amount", txt) and re.search(r"unit|qty|quantity|u/m|measure|pcs", txt):
                best = (d, near); break
        if not best: return None
        d, near = best
        near = sorted(near, key=lambda c: c["x0"]); cols = []
        for c in near:                                    # merge stacked header words ("Unit"/"Value", "Total"/"Value")
            for col in cols:
                ov = min(c["x1"], col["x1"]) - max(c["x0"], col["x0"])
                if ov > 0.4 * min(c["x1"]-c["x0"], col["x1"]-col["x0"]):
                    col["t"] += " " + c["t"]; col["x0"] = min(col["x0"], c["x0"]); col["x1"] = max(col["x1"], c["x1"]); break
            else: cols.append(dict(c))
        fields = []; xr = {}
        for col in sorted(cols, key=lambda c: c["x0"]):
            t = norm(col["t"])
            for f, ps in self.F["columns"].items():
                if f in ("qty",) and re.search(r"packages", t): continue
                if any(re.search(p, t) for p in ps):
                    if f in xr: break
                    fields.append((f, col["x0"])); xr[f] = (col["x0"], col["x1"]); break
        # a column is only 'unit_value'/'total' if its text says so
        return {"y": max(c["y1"] for c in near), "fields": [f for f, _ in fields], "x": dict(fields), "xr": xr}

    def parse_row_cols(self, words, hdr):
        """Assign each word to a header column by position (left edge, or right edge for right-aligned numbers)."""
        cols = sorted(hdr["xr"].items(), key=lambda kv: kv[1][0]); r = {}
        if len(cols) < 4 or "description" not in hdr["x"] or "total" not in hdr["x"]: return None
        bucket = {f: [] for f, _ in cols}
        for w in words:
            tgt = None
            if _money.match(w["t"]) or _num.match(w["t"]):          # right-aligned numeric columns
                for f, (x0, x1) in cols:
                    if f not in ("description", "hs", "origin", "unit") and abs(w["x1"] - x1) <= 9: tgt = f; break
            if tgt is None:
                for f, (x0, x1) in cols:
                    if w["x0"] >= x0 - 8: tgt = f
            if tgt is None:
                if _num.match(w["t"]): continue                    # a row number left of the first column
                tgt = cols[0][0]
            bucket[tgt].append(w["t"])
        for f, toks in bucket.items():
            if not toks: continue
            t = " ".join(toks)
            if f in ("qty", "weight", "packages", "unit_value", "total"):
                m = re.search(r"\d[\d,]*(?:\.\d+)?", t); v = tofloat(m.group(0)) if m else None
                if v is not None: r[f] = v
            elif f == "origin": r[f] = t.upper() if re.fullmatch(r"[A-Za-z]{2}", t) else t
            else: r[f] = t
        if r.get("total") is None or not re.search(r"[A-Za-z]{2}", r.get("description") or ""): return None
        return r

    @staticmethod
    def row_score(r):
        """How believable a parsed row is: more fields filled, qty x unit value = total, no numbers left stuck in text."""
        if not r: return -99
        sc = sum(1 for k in ("qty", "unit_value", "total", "hs", "origin", "unit", "packages", "weight") if r.get(k) not in (None, ""))
        if r.get("qty") and r.get("unit_value") and r.get("total") is not None and abs(r["qty"] * r["unit_value"] - r["total"]) < 0.02: sc += 3
        if re.search(r"\d+(?:\.\d+)?$", r.get("description", "")): sc -= 3               # '... 1 0.80' left at the end of the text
        if re.search(r"\d", str(r.get("origin") or "")) or re.search(r"\b\d{6,}\b", r.get("description", "")): sc -= 3   # digits in a country / an HS code inside the text
        return sc

    def best_row(self, words, hdr):
        """Two independent readers (by token pattern, by header column position); keep whichever result is more believable.
        The token reader wins ties, so forms it already reads correctly are never changed."""
        a = self.parse_row(words, hdr["fields"] if hdr else [])
        b = self.parse_row_cols(words, hdr) if hdr and hdr.get("xr") else None
        return b if b and self.row_score(b) > self.row_score(a) else (a or b)

    def parse_row(self, words, hdr_fields):
        toks = [w["t"] for w in words]
        if not toks or not _money.match(toks[-1]): return None
        r = {}; i = len(toks)
        r["total"] = tofloat(toks[i-1]); i -= 1
        if i and _money.match(toks[i-1]) : r["unit_value"] = tofloat(toks[i-1]); i -= 1
        if i and re.fullmatch(r"[A-Z]{2}", toks[i-1]) and toks[i-1] not in self.units: r["origin"] = toks[i-1]; i -= 1
        if i and _hs.match(toks[i-1]) and 6 <= len(re.sub(r"\D", "", toks[i-1])) <= 10: r["hs"] = toks[i-1]; i -= 1
        j = 0; pre = []
        while j < i and _num.match(toks[j]): pre.append(toks[j]); j += 1
        if j < i and toks[j].upper() in self.units: r["unit"] = toks[j].upper(); j += 1
        if "unit" not in r and len(pre) == 0 and not r.get("hs"): return None
        r["description"] = " ".join(toks[j:i]).strip()
        order = [f for f in hdr_fields if f in ("packages", "qty", "weight")]
        if len(pre) != len(order):
            order = {1: ["qty"], 2: ["qty", "weight"], 3: ["packages", "qty", "weight"]}.get(len(pre), order[:len(pre)])
        for f, v in zip(order, pre): r[f] = tofloat(v)
        return r

    def items(self, pg, hdr):
        lines = pg["lines"]
        top = hdr["y"] if hdr else -1
        rows, last_y = [], None
        stop_re = re.compile(r"(?i)^(sub-?total|total|grand|invoice|freight|declaration|these items|special|gross|net|insurance|packages|number of|amount due|incoterm|currency|payment|bank|remarks|notes|signature)")
        for L in lines:
            if L["y0"] <= top: continue
            txt = " ".join(w["t"] for w in L["w"])
            if rows and (stop_re.match(txt) or re.search(r"\b[A-Za-z][A-Za-z /]{2,30}:", txt)): break      # the totals block starts here
            row = self.best_row(L["w"], hdr)
            if row:
                row["_y"] = L["y"]; rows.append(row); last_y = L["y"]; continue
            if rows and last_y is not None:
                if stop_re.match(txt) or L["y"] - last_y > 40: break
                # continuation text: nearest row within 14pt
                cand = min(rows, key=lambda r: abs(r["_y"] - L["y"]))
                if abs(cand["_y"] - L["y"]) <= 14 and not re.search(r"\d+\.\d{2}$", txt):
                    cand["description"] = (cand["description"] + " " + txt).strip()
        return rows

    def party(self, pg, sec_cell, name, gutter):
        left = sec_cell["x0"] - 4
        right = gutter if sec_cell["x0"] < gutter - 20 else pg["w"]
        y_top = sec_cell["y1"]
        blockers = [c["y0"] for c in pg["cells"] if c is not sec_cell and c["y0"] > y_top + 2 and left <= c["x0"] < right
                    and (self.section(c["t"]) or any(r.match(norm(c["t"])) for r in self.stops))]
        th = self.table_header(pg)
        if th: blockers.append(th["y"] - 20)
        y_bot = min(blockers) if blockers else pg["h"]
        cells = sorted([c for c in pg["cells"] if y_top - 1 <= c["y0"] < y_bot - 1 and left <= c["x0"] < right and c is not sec_cell],
                       key=lambda c: (round(c["y0"]/3), c["x0"]))
        p = {"lines": []}
        for c in cells:
            k, inline = self.split_key(c["t"])
            pk = self.party_key(k) if (":" in c["t"] or self.party_key(k)) else None
            if pk and pk != "label_only":
                v = self.value_for(c, [x for x in cells], below_dy=14, right_dx=200)
                if pk == "country" and not v: continue
                if v and pk not in p: p[pk] = v
                continue
            if pk == "label_only" or any(r.match(k) for r in self.skip): continue
            if ":" in c["t"] and not inline and not self.party_key(k): continue   # unknown empty key
            p["lines"].append(c["t"])
        # drop lines that merely repeat a value we already captured (contact, phone...)
        for key in ("contact", "phone", "email", "tax_id", "eori"):
            v = p.get(key)
            if v: p["lines"] = [l for l in p["lines"] if l.strip() != v.strip()]
        if "country" not in p and p["lines"] and (p["lines"][-1].upper() in self.countries or re.fullmatch(r"[A-Z]{2}", p["lines"][-1])):
            p["country"] = p["lines"].pop()
        # lines before the first street/postal line are the company / name
        idx = next((i for i, l in enumerate(p["lines"]) if re.match(r"^\d", l) or re.search(r"\b[A-Z]{2}\s+\d{4,6}\b|\d{4,6}$", l)), len(p["lines"]))
        pre = list(dict.fromkeys(p["lines"][:idx]))                  # repeated company line collapses to one
        if idx == 0 or not pre: p["company"] = None; p["address"] = p["lines"]
        else:
            p["company"] = pre[0]; p["address"] = pre[1:] + p["lines"][idx:]
        if not p["company"] and p.get("contact") and p["address"] is not None and len(p["lines"]) < 5: p["company"] = p["contact"]
        return p

    def read(self, pages):
        out = {"header": {}, "totals": {}, "items": [], "parties": {}}
        seen = set(); hdr_fields = []; th_keep = None
        gut = None
        for pg in pages:
            sig = geom.signature(pg)
            if sig in seen: continue
            seen.add(sig)
            h, t = self.header_and_totals(pg)
            for k, v in h.items(): out["header"].setdefault(k, v)
            for k, v in t.items(): out["totals"].setdefault(k, v)
            g = self.gutter(pg)
            for c in pg["cells"]:
                name = self.section(c["t"]) if len(c["t"]) < 60 else None
                if name and name not in out["parties"] and ":" not in c["t"].replace("(if different from Consignee):", ""):
                    out["parties"][name] = self.party(pg, c, name, g)
                elif name and name not in out["parties"]:
                    out["parties"][name] = self.party(pg, c, name, g)
            th = self.table_header(pg) or th_keep
            if th: th_keep = th
            out["items"] += self.items(pg, self.table_header(pg) or (dict(th_keep, y=-1) if th_keep else None))
            for L in pg["lines"]:
                txt = " ".join(w["t"] for w in L["w"])
                for name, pat in self.F["line_patterns"].items():
                    m = re.match(pat, txt, re.I)
                    if m and name not in out["totals"]: out["totals"][name] = m.groupdict()
        for i, r in enumerate(out["items"], 1):
            r.pop("_y", None); r["line"] = i
        P = out["parties"]
        if "consignee" not in P and "importer" in P:                 # only one buyer-type block printed: it is also who receives
            P["consignee"] = dict(P["importer"], assumed_from="importer")
        out["other_fields"] = self.other_fields(pages, out)
        return out

    def other_fields(self, pages, out):
        """Every 'Label: value' printed on the form that was not mapped to a known field - nothing is silently dropped."""
        known = {str(v) for v in list(out["header"].values()) + list(out["totals"].values())}
        res, seen = [], set()
        for pg in pages:
            for c in pg["cells"]:
                if ":" not in c["t"]: continue
                k, v = c["t"].split(":", 1); k, v = k.strip(), v.strip()
                if not (2 <= len(k) <= 40) or len(v) < 1 or not re.search(r"[A-Za-z]", k): continue
                nk = norm(k)
                if self.classify_key(nk) or self.party_key(nk) or self.section(k) or any(r.match(nk) for r in self.skip): continue
                if (nk, v) in seen: continue
                seen.add((nk, v)); res.append({"key": k, "value": v})
        return res[:40]
