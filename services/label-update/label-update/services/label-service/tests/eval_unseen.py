import sys,os,re,warnings; warnings.filterwarnings("ignore")
sys.path.insert(0,sys.argv[1])
from app import main as LM, pipeline
T={"CanadaPost":("1234567890123456","Canada Post","2026-11-03",1.2,"maple goods","priya sharma"),
   "RoyalMail":("AB123456789GB","Royal Mail","2026-11-04",0.8,"book nook","james carter"),
   "Delhivery":("2345678901234","Delhivery","2026-11-03",0.5,"karthik exports","anita rao"),
   "NoCarrier":("LX556677889900",None,None,2.5,"sunrise gadgets","lucas meyer"),
   "DHLExpress":("1234567890","DHL","2026-11-05",2.5,"orion optics","sofia rossi")}
nz=lambda s: re.sub(r"[^a-z0-9]","",str(s or "").lower())
num=lambda s:(lambda m: float(m.group()) if m else None)(re.search(r"\d+(?:\.\d+)?",str(s or "")))
tot=ok=0
for n,(trk,car,date,wt,snd,rcp) in T.items():
    f=f"/home/claude/lab/unseen/{n}.pdf"; pages=pipeline.process_file(f,'application/pdf',n)
    rs=[LM.analyse_page(pg,n) for pg in pages]; r=[LM.build_row(g) for g in LM.group_pages(rs)][0]
    chk={"tracking":nz(r.get("tracking_number"))==nz(trk),"carrier":(car is None) or nz(car) in nz(r.get("carrier")),
         "date":(r.get("ship_date") or None)==date,"weight":num(r.get("weight")) is not None and abs(num(r.get("weight"))-wt)<0.02,
         "sender":nz(snd) in nz(r.get("sender_name"))+nz(r.get("sender_address")),"recipient":nz(rcp) in nz(r.get("recipient_name"))+nz(r.get("recipient_address"))}
    ok+=sum(chk.values()); tot+=len(chk)
    print(n.ljust(11),"".join("Y" if v else "n" for v in chk.values()),"| trk",r.get("tracking_number"),"| car",r.get("carrier"),"| date",r.get("ship_date"),"| wt",r.get("weight"),"| S:",r.get("sender_name"),"| R:",r.get("recipient_name"),"|",r.get("validation_status"))
print(f"UNSEEN-CARRIER FIELDS CORRECT: {ok}/{tot} = {100*ok/tot:.0f}%   (order: tracking carrier date weight sender recipient)")
