"""Universal sanity checks (not tied to any layout). A failed check never gets saved as 'correct'.
Numbers follow the agreed field list: 29 items add up, 30 weights add up, 31 HS codes, 32 matches the label, 33 review rule."""
import re
from .engine import tofloat

def _num(s):
    m = re.search(r"\d+(?:[.,]\d+)?", str(s or ""))
    return tofloat(m.group(0).replace(",", "")) if m else None

def flatten_totals(d):
    """The 'Total Pkgs / Units / Net / Gross' row is read as one block; spread it into plain totals fields."""
    row = d["totals"].pop("totals_row", None)
    if row:
        for src, dst in (("packages", "packages"), ("units", "units"), ("net_weight", "net_weight"), ("gross_weight", "gross_weight")):
            if row.get(src) not in (None, ""): d["totals"].setdefault(dst, row[src])
    return d

_JUNK = {"other", "to", "shipto", "ship", "from", "recipient", "name", "na", "none", "unknown", "customer", "consignee", "address"}
def _sim(a, b):
    """0-100 similarity of two names/addresses, tolerant of word order, extra address lines, case and punctuation."""
    clean = lambda x: re.sub(r"[^a-z0-9 ]", " ", str(x).lower()).split()
    ca, cb = " ".join(clean(a)), " ".join(clean(b))
    if not ca or not cb: return 0
    try:
        from rapidfuzz import fuzz
        return max(fuzz.token_set_ratio(ca, cb), fuzz.partial_ratio(ca, cb))
    except Exception:
        ta, tb = set(ca.split()), set(cb.split()); return 100 * len(ta & tb) / max(1, min(len(ta), len(tb)))

def _norm_track(s): return re.sub(r"[^A-Z0-9]", "", str(s or "").upper())

def run_checks(d, label_lookup=None):
    flatten_totals(d)
    items, tot, hdr, parties = d["items"], d["totals"], d["header"], d["parties"]
    C = []
    def add(name, ok, detail=""): C.append({"name": name, "ok": ok, "detail": detail})
    add("items_found", len(items) > 0, f"{len(items)} item rows")
    # 29 - item totals add up
    s = round(sum(i.get("total") or 0 for i in items), 2)
    printed = next((tofloat(tot[k]) for k in ("subtotal", "line_total") if k in tot and tofloat(tot[k]) is not None), None)
    if printed is None and "total" in tot: printed = tofloat(tot["total"])
    if printed is not None and items:
        add("items_sum_matches_printed_total", abs(s - printed) < 0.015, f"items add up to {s}, printed {printed}")
    else:
        add("items_sum_matches_printed_total", None, "no printed subtotal to compare")
    bad = [i["line"] for i in items if i.get("qty") and i.get("unit_value") and i.get("total") is not None
           and abs(i["qty"] * i["unit_value"] - i["total"]) > 0.02]
    add("qty_x_unit_value_equals_total", not bad, f"rows off: {bad}" if bad else "all rows consistent")
    # 30 - item weights add up to the printed total weight
    ws = [i["weight"] for i in items if i.get("weight") is not None]
    net = _num(tot.get("net_weight")) or (_num(tot.get("weight")) if ws else None)
    if ws and net is not None:
        sw = round(sum(ws), 3)
        add("item_weights_add_up_to_total_weight", abs(sw - net) <= max(0.011, net * 0.005), f"items add up to {sw}, printed {net}")
    else:
        add("item_weights_add_up_to_total_weight", None, "no item weights or no printed net weight")
    qs = [i["qty"] for i in items if i.get("qty") is not None]; units = _num(tot.get("units"))
    if qs and units is not None:
        add("quantities_add_up_to_total_units", abs(sum(qs) - units) < 0.011, f"quantities add up to {round(sum(qs), 3)}, printed {units}")
    # 31 - HS codes
    badhs = [i["line"] for i in items if i.get("hs") and not 6 <= len(re.sub(r"\D", "", i["hs"])) <= 10]
    nohs = [i["line"] for i in items if not i.get("hs")]
    add("hs_codes_valid", (not badhs) if (not nohs or badhs) else None,
        f"bad rows {badhs}" if badhs else ("no HS code on rows " + str(nohs) if nohs else "all valid"))
    add("tracking_or_waybill_present", bool(hdr.get("waybill") or hdr.get("shipment_id")), hdr.get("waybill", ""))
    add("exporter_and_consignee_present", bool(parties.get("exporter", {}).get("lines") and parties.get("consignee", {}).get("lines")),
        ", ".join(k for k in ("exporter", "consignee") if not parties.get(k, {}).get("lines")) or "both found")
    # 32 - matches the shipping label for the same shipment (best effort: needs the label to be uploaded too)
    trk = _norm_track(hdr.get("waybill") or hdr.get("shipment_id"))
    lab = None
    if label_lookup and trk:
        try: lab = label_lookup(trk)
        except Exception: lab = None
    if not lab:
        add("matches_shipping_label", None, "no uploaded label with this tracking number" if trk else "no tracking number to look up")
    else:
        notes, ok = [], True
        lw, fw = _num(lab.get("weight")), _num(tot.get("gross_weight")) or _num(tot.get("weight")) or _num(tot.get("net_weight"))
        if lw is not None and fw is not None:
            good = abs(lw - fw) <= max(0.15, 0.1 * max(lw, fw)); ok &= good
            notes.append(f"weight label {lw} / form {fw} {'ok' if good else 'DIFFERS'}")
        lr = str(lab.get("recipient_name") or "").strip()
        cons_p, imp_p = parties.get("consignee", {}), parties.get("importer", {})
        cands = [" ".join(filter(None, [p.get("company"), p.get("contact")] + list(p.get("address") or []))) for p in (cons_p, imp_p)]
        cands += [p.get("company") or "" for p in (cons_p, imp_p)] + [p.get("contact") or "" for p in (cons_p, imp_p)]
        cands = [c for c in cands if c.strip()]
        if lr and (len(re.findall(r"[a-z]", lr.lower())) < 3 or re.sub(r"[^a-z]", "", lr.lower()) in _JUNK):
            notes.append(f"recipient not compared: the label reading gave '{lr}', which is not a usable name (label-side reading problem)")
        elif lr and cands:
            sc = max(_sim(lr, c) for c in cands); good = sc >= 78; ok &= good
            notes.append(f"recipient {'matches' if good else 'DIFFERS'} (label '{lr}', {int(sc)}% similar)")
        add("matches_shipping_label", ok if notes else None, "; ".join(notes) or "label found, nothing comparable")
    # 33 - anything failing means review
    applicable = [c for c in C if c["ok"] is not None]
    passed = sum(1 for c in applicable if c["ok"])
    d["checks"] = C
    d["confidence"] = round(passed / len(applicable), 2) if applicable else 0.0
    d["status"] = "ok" if applicable and passed == len(applicable) else "review"
    return d
