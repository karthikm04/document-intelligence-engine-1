import pymupdf
def box(p,r): p.draw_rect(r,color=(0,0,0),width=0.7)
def T(p,x,y,t,s=9,b=False): p.insert_text((x,y),t,fontsize=s,fontname="hebo" if b else "helv")

# A: left-key layout, different wording (Invoice Number / Seller / Buyer / Unit Price / Amount)
d=pymupdf.open(); p=d.new_page()
T(p,230,50,"COMMERCIAL INVOICE",14,True)
T(p,40,90,"Invoice Number:",9,True); T(p,130,90,"INV-2026-0457")
T(p,40,104,"Invoice Date:",9,True); T(p,130,104,"12/09/2026")
T(p,40,118,"Tracking Number:",9,True); T(p,130,118,"1Z999AA10123456784")
T(p,330,90,"Currency:",9,True); T(p,390,90,"EUR")
T(p,330,104,"Incoterms:",9,True); T(p,390,104,"DAP")
T(p,330,118,"Reason for Export:",9,True); T(p,420,118,"Sample")
T(p,40,150,"Seller",10,True); T(p,40,164,"Nordic Trading AB"); T(p,40,176,"Storgatan 12"); T(p,40,188,"111 29 Stockholm"); T(p,40,200,"Sweden")
T(p,40,214,"Tel:",9,True); T(p,65,214,"+46 8 123 456")
T(p,330,150,"Buyer",10,True); T(p,330,164,"Maple Imports Ltd"); T(p,330,176,"45 Queen Street"); T(p,330,188,"Toronto ON M5H 2N2"); T(p,330,200,"Canada")
T(p,330,214,"Tax ID:",9,True); T(p,370,214,"CA123456789")
hy=250; 
for x,h in [(40,"Qty"),(80,"Description"),(260,"HS Code"),(330,"Origin"),(380,"Unit Price"),(450,"Amount")]: T(p,x,hy,h,9,True)
p.draw_line((38,hy+4),(560,hy+4),width=0.7)
rows=[("2","Wool scarf, blue","6117.10","SE","45.00","90.00"),("5","Cotton socks","6115.95","PT","8.50","42.50"),("1","Leather wallet","4202.31","IT","60.00","60.00")]
for i,r in enumerate(rows):
    y=hy+20+i*16
    for x,v in zip((40,80,260,330,380,450),r): T(p,x,y,v)
T(p,380,340,"Subtotal:",9,True); T(p,450,340,"192.50")
T(p,380,354,"Freight:",9,True); T(p,450,354,"12.00")
T(p,380,368,"Total:",9,True); T(p,450,368,"204.50")
T(p,40,340,"Total Packages:",9,True); T(p,125,340,"2")
T(p,40,354,"Total Weight:",9,True); T(p,125,354,"3.2 KG")
d.save("samples/A_left_keys.pdf")

# B: key-above-value (small labels over values), Consignee/Shipper wording, packages+gross weight columns
d=pymupdf.open(); p=d.new_page()
T(p,40,50,"INVOICE",16,True)
for (x,y,k,v) in [(40,80,"INVOICE NO","88231"),(200,80,"DATE","2026-10-02"),(360,80,"AIR WAYBILL NO","176-12345678"),(40,115,"INCOTERM","FCA"),(200,115,"CURRENCY","USD"),(360,115,"PURPOSE","Commercial")]:
    T(p,x,y,k,7); T(p,x,y+11,v,10,True)
T(p,40,160,"SHIPPER",8,True); T(p,40,173,"Delhi Textiles Pvt Ltd"); T(p,40,185,"B-12 Okhla Industrial Area"); T(p,40,197,"New Delhi 110020"); T(p,40,209,"India")
T(p,320,160,"CONSIGNEE",8,True); T(p,320,173,"Brightway Fashion LLC"); T(p,320,185,"900 Market Street"); T(p,320,197,"San Francisco CA 94102"); T(p,320,209,"United States")
hy=250
for x,h in [(40,"Pkgs"),(80,"Quantity"),(140,"Description of Goods"),(300,"HS Code"),(370,"Country of Origin"),(450,"Unit Price"),(510,"Total")]: T(p,x,hy,h,8,True)
p.draw_line((38,hy+4),(570,hy+4),width=0.7)
rows=[("1","20","Cotton kurta","6104.43","IN","12.00","240.00"),("1","10","Silk dupatta","6214.10","IN","25.00","250.00")]
for i,r in enumerate(rows):
    y=hy+20+i*16
    for x,v in zip((40,80,140,300,370,450,510),r): T(p,x,y,v)
T(p,420,330,"Total Invoice Value:",9,True); T(p,520,330,"490.00")
T(p,40,330,"Total Number of Packages:",9,True); T(p,170,330,"2")
T(p,40,344,"Gross Weight:",9,True); T(p,110,344,"6.5 KG")
d.save("samples/B_key_above.pdf")

# C: UPS-like grid with boxes, different carrier wording, weight column, HS present
d=pymupdf.open(); p=d.new_page()
T(p,250,40,"Invoice",14,True); box(p,pymupdf.Rect(30,55,580,215)); p.draw_line((300,55),(300,215),width=0.7)
T(p,36,68,"EXPORTER",8,True); T(p,36,82,"Sunrise Gadgets Co"); T(p,36,94,"88 Nanjing Road"); T(p,36,106,"Shanghai 200001"); T(p,36,118,"China")
T(p,36,132,"Contact Name:",8,True); T(p,100,132,"Li Wei"); T(p,36,145,"Phone:",8,True); T(p,70,145,"+86 21 5555 0101")
T(p,306,68,"Waybill Number:",8,True); T(p,380,68,"7712 3456 7890"); T(p,306,82,"Date:",8,True); T(p,335,82,"05/NOV/2026")
T(p,306,96,"Invoice No:",8,True); T(p,360,96,"SG-5521"); T(p,306,110,"Terms of Sale (Incoterm):",8,True); T(p,420,110,"EXW"); T(p,306,124,"Reason for Export:",8,True); T(p,385,124,"SALE")
box(p,pymupdf.Rect(30,215,580,330)); p.draw_line((300,215),(300,330),width=0.7)
T(p,36,228,"SHIP TO",8,True); T(p,36,242,"Hans Becker GmbH"); T(p,36,254,"Hauptstrasse 5"); T(p,36,266,"80331 Munich"); T(p,36,278,"Germany"); T(p,36,292,"Contact Name:",8,True); T(p,100,292,"Hans Becker"); T(p,36,305,"Phone:",8,True); T(p,70,305,"+49 89 1234")
T(p,306,228,"SOLD TO INFORMATION",8,True); T(p,306,242,"Hans Becker GmbH"); T(p,306,254,"Hauptstrasse 5"); T(p,306,266,"80331 Munich"); T(p,306,278,"Germany")
hy=350; box(p,pymupdf.Rect(30,hy-12,580,hy+60))
for x,h in [(36,"Units"),(80,"U/M"),(120,"Description of Goods"),(300,"Harm. Code"),(370,"C/T/O"),(420,"Unit Value"),(500,"Total Value")]: T(p,x,hy,h,8,True)
rows=[("10","EA","USB-C cable 1m","8544.42","CN","3.00","30.00"),("4","EA","Wireless charger","8504.40","CN","11.25","45.00")]
for i,r in enumerate(rows):
    y=hy+18+i*16
    for x,v in zip((36,80,120,300,370,420,500),r): T(p,x,y,v,8)
T(p,380,440,"Invoice Sub-Total:",8,True); T(p,520,440,"75.00"); T(p,380,452,"Total Invoice Amount:",8,True); T(p,520,452,"75.00")
T(p,40,440,"Total Number of Packages:",8,True); T(p,150,440,"1"); T(p,40,452,"Total Weight:",8,True); T(p,100,452,"1.4 KGS")
d.save("samples/C_grid.pdf")

# D: scanned-looking? skip. D: table with continued description line and weight col, 'Bill To' + 'Ship To'
d=pymupdf.open(); p=d.new_page()
T(p,40,50,"PROFORMA / COMMERCIAL INVOICE",13,True)
T(p,40,80,"Invoice #:",9,True); T(p,100,80,"2026/1180"); T(p,40,94,"Date:",9,True); T(p,70,94,"11 Nov 2026"); T(p,40,108,"AWB:",9,True); T(p,70,108,"EE123456789IN")
T(p,40,140,"Ship From",9,True); T(p,40,153,"Karthik Exports"); T(p,40,165,"12 MG Road"); T(p,40,177,"Bengaluru 560001"); T(p,40,189,"India")
T(p,300,140,"Deliver To",9,True); T(p,300,153,"Sarah Miller"); T(p,300,165,"22 Baker Street"); T(p,300,177,"London W1U 3BW"); T(p,300,189,"United Kingdom")
T(p,300,213,"Bill To",9,True); T(p,300,226,"Sarah Miller"); T(p,300,238,"22 Baker Street")
hy=270
for x,h in [(40,"No."),(70,"Item Description"),(280,"Qty"),(320,"Net Wt"),(380,"Price"),(450,"Line Total")]: T(p,x,hy,h,9,True)
rows=[("1","Handloom silk saree","1","0.80","85.00","85.00"),("2","Brass lamp (antique finish)","2","1.50","20.00","40.00")]
for i,r in enumerate(rows):
    y=hy+18+i*16
    for x,v in zip((40,70,280,320,380,450),r): T(p,x,y,v)
T(p,380,330,"Grand Total:",9,True); T(p,450,330,"USD 125.00")
T(p,40,330,"Total Net Weight:",9,True); T(p,130,330,"2.3 kg")
d.save("samples/D_billto.pdf")
print("ok")
