"""Score the label extractor against answers read off the printed labels. usage: python eval_labels.py <label-service dir>"""
import sys,glob,os,json,re,warnings; warnings.filterwarnings("ignore")
sys.path.insert(0,sys.argv[1])
from app import main as LM, pipeline
T={ # file: (tracking, service-substring, date, weight, sender-any, recipient-any)
"DHL-Label-1.pdf":("9261290339744437610727","parcel select",None,None,["llama naturals","shipping dept"],["dalia montoya"]),
"DHL-Label-2.pdf":("LABELGEN20261002141057",None,None,None,["kevin brown","llama naturals"],["jess cheng"]),
"DHL-Label.pdf":("LABELGEN20261002211034",None,None,None,["justin horval","hells headbangers"],["greg sawatsky"]),
"DHL-International-Label.pdf":("478081220261023101037",None,None,None,["kevin brown","llama naturals"],["paige lafountain"]),
"DHL-International-Label-2.pdf":("LABELGEN20261022201010",None,None,None,["justin horval","hells headbangers"],["ethan lokanan"]),
"UPS-Label.pdf":("1Z01F1E10294301962","2nd day air",None,3,["dhw company"],["jay delguidice"]),
"UPS-Label-1.pdf":("1Z01F1E11297095859","3 day select",None,2,["dhw company"],["jocelynn jimenez"]),
"UPS-Label-2.pdf":("1Z01F1E10190765720","next day air",None,2,["dhw company","dhwcompany"],["will wilson"]),
"UPS-International-Label.pdf":("1ZXJ13846831454998","standard","2026-10-07",1,["shipping dept"],["amy international"]),
"FedEx-Label.pdf":("876907495647","2day","2026-09-08",20,["europarts"],["dougal mckinley"]),
"FedEx-Label-1.pdf":("876246894308","intl economy","2026-08-25",1,["shipping dept"],["marc pominville"]),
"Fedex-Label.png":("878051338138","ground","2026-10-01",0.09,["shipping dept"],["meena valke"]),
"FedEx-International.pdf":("878867407349","intl economy","2026-10-19",17.25,["shipping dept"],["tamer usta","saybo oto"]),
"USPS-Label.pdf":("9234690404058200439413","ground advantage","2026-10-02",1.8125,["llama naturals"],["tanya kosmal"]),
"USPS-Label-1.pdf":("9200190404058200424943","ground advantage","2026-10-02",0.25,["hells headbangers"],["joe musolf"]),
"USPS-Label-2.pdf":("9205590404058200154102","priority mail","2026-10-02",0.3125,["hells headbangers"],["matt speciale"]),
"USPS-Label-3.pdf":("9205590404058200153488","priority mail","2026-09-29",1.875,["dhw company"],["mike maldonado"]),
"USPS-Label-4.pdf":("9205590404058200019388","priority mail","2026-07-13",1,["europarts"],["doug lundy"]),
"USPS-International-Label.pdf":("LS009938090US","first-class","2026-10-21",1.75,["teresa hubbard","impala parts"],["arun vasudevan"]),
"USPS-International-Label-2.pdf":("LS009938055US","first-class","2026-10-02",1.65,["teresa hubbard","impala parts"],["thomas st"]),
}
def nz(s): return re.sub(r"[^a-z0-9]","",str(s or "").lower())
def num(s):
    m=re.search(r"\d+(?:\.\d+)?",str(s or "")); return float(m.group()) if m else None
files={os.path.basename(f):f for f in glob.glob('/home/claude/lab/Labels/Labels/*')+glob.glob('/home/claude/lab/Shipping-Labels/2026-10-23/*International*')}
tot=ok=0; fails=[]
for n,(trk,svc,date,wt,snd,rcp) in T.items():
    f=files[n]; pages=pipeline.process_file(f,'image/png' if f.endswith('.png') else 'application/pdf',n)
    rs=[LM.analyse_page(pg,n) for pg in pages]; rows=[LM.build_row(g) for g in LM.group_pages(rs)]
    r=rows[0]
    chk={"tracking":nz(r.get("tracking_number"))==nz(trk),
         "service":(svc is None) or svc in str(r.get("service_type") or "").lower(),
         "date":(r.get("ship_date") or None)==date,
         "weight":(wt is None and not r.get("weight")) or (wt is not None and num(r.get("weight")) is not None and abs(num(r.get("weight"))-wt)<0.02),
         "sender":any(nz(x) in nz(r.get("sender_name"))+nz(r.get("sender_address")) for x in snd),
         "recipient":any(nz(x) in nz(r.get("recipient_name"))+nz(r.get("recipient_address")) for x in rcp)}
    for k,v in chk.items():
        tot+=1; ok+=v
        if not v: fails.append((n,k,{"tracking":r.get("tracking_number"),"service":r.get("service_type"),"date":r.get("ship_date"),"weight":r.get("weight"),"sender":r.get("sender_name"),"recipient":r.get("recipient_name")}[k]))
print(f"FIELDS CORRECT: {ok}/{tot} = {100*ok/tot:.1f}%  (20 labels x 6 fields)")
for x in fails: print("  WRONG",x)
