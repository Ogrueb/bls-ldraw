# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Ogrueb
"""List every brick datablock in a folder of Blockland add-on zips (input of build_addon_index.py).

usage: python3 -I tools/addon_inventory.py <folder of zips> <out.tsv>
"""
import sys,zipfile,re,os,io,csv
out=csv.writer(open(sys.argv[2],'w',newline=''),delimiter='\t')
out.writerow(['addon','datablock','uiName','category','subCategory','sizeX','sizeY','sizeZ','type','brickFile','has_cs_dso_only'])
DB=re.compile(r'datablock\s+fxDTSBrickData\s*\(\s*([^\s:)]+)\s*(?::\s*([^\s)]+))?\s*\)\s*\{(.*?)\}',re.S|re.I)
KV=re.compile(r'(\w+)\s*=\s*"?([^";]*)"?\s*;')
bad=0
for fn in sorted(os.listdir(sys.argv[1])):
    p=os.path.join(sys.argv[1],fn)
    try: z=zipfile.ZipFile(p)
    except Exception: bad+=1; continue
    names={n.lower():n for n in z.namelist()}
    cs=[n for n in z.namelist() if n.lower().endswith('.cs')]
    dso=[n for n in z.namelist() if n.lower().endswith('.cs.dso')]
    defs={}
    for n in cs:
        t=z.read(n).decode('latin-1')
        for m in DB.finditer(t):
            kv={k.lower():v.strip() for k,v in KV.findall(m.group(3))}
            parent=m.group(2)
            if parent and parent in defs: kv={**defs[parent],**kv}
            defs[m.group(1)]=kv
    if not defs and dso: out.writerow([fn,'','','','','','','','','', 'dso-only']); continue
    for db,kv in defs.items():
        bf=kv.get('brickfile','')
        sx,sy,sz,typ=kv.get('bricksizex',''),kv.get('bricksizey',''),kv.get('bricksizez',''),''
        if bf:
            b=bf.lstrip('./').split('/')[-1].lower()
            cand=[v for k,v in names.items() if k.endswith('/'+b) or k==b]
            if cand:
                lines=z.read(cand[0]).decode('latin-1').replace('\r\n','\n').replace('\r','\n').split('\n')
                hd=lines[0].split(); 
                if len(hd)>=3: sx,sy,sz=hd[:3]
                typ=lines[1].strip() if len(lines)>1 else ''
            else: typ='blb-missing'
        else: typ='procedural' if sx else ''
        out.writerow([fn,db,kv.get('uiname',''),kv.get('category',''),kv.get('subcategory',''),sx,sy,sz,typ,bf,''])
print('bad zips',bad,file=sys.stderr)
