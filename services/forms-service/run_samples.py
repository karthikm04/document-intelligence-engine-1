import sys, glob, json, os, warnings; warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from app import geom, engine, checks
R = engine.Reader(engine.load_fields())
def extract(path):
    d = R.read(geom.read_pages(path)); return checks.run_checks(d)
if __name__ == "__main__":
    for f in sys.argv[1:]:
        d = extract(f); print("=====", os.path.basename(f), d["status"], d["confidence"])
        print(" header:", d["header"]); print(" totals:", d["totals"])
        for k, p in d["parties"].items(): print(f" {k}:", {a: b for a, b in p.items() if a != "lines"})
        for i in d["items"][:20]: print("  ", {k: v for k, v in i.items()})
        for c in d["checks"]: print("   ", "✓" if c["ok"] else ("–" if c["ok"] is None else "✗"), c["name"], "|", c["detail"])
