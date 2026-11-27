"""Quick regression: python tests/make_samples.py (creates samples/*.pdf), then python tests/run_all.py ."""
import sys, glob, os, warnings; warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from app import geom, engine, checks
R = engine.Reader(engine.load_fields())
for f in sorted(glob.glob("samples/*.pdf")):
    d = R.read(geom.read_pages(f)); checks.run_checks(d)
    print("=====", os.path.basename(f), d["status"], d["confidence"], "| items:", len(d["items"]), "| header:", list(d["header"]))
    print("   failed:", [c["name"] + ": " + str(c["detail"]) for c in d["checks"] if c["ok"] is False])
