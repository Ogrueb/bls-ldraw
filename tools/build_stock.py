# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Ogrueb
"""Build data/stock-bricks.tsv: which bricks ship with each Blockland version the converter can target.

usage: python3 -I tools/build_stock.py <data dir> <v19 install dir> <v20 Common dir> <v21 Common dir> <Rebuilt dir>

v20 and v21 are the rNNNN-Common trees of the archived Versions.zip (r1753 and r2033, the last of each). The base
bricks are the same 136 in every version (checked against the plain-text scripts of Rebuilt v2.39 and the .blb files
of r1753 and r2033), so they come from bricks.tsv; the rest is read from the Add-Ons zips each version ships with.
A name that differs from the tables only in case or outer spaces ("16x Cube ") is the same brick to the converter.
"""
import csv, os, re, sys, zipfile

DB = re.compile(r'datablock\s+fxDTSBrickData\s*\([^)]*\)\s*\{(.*?)\}', re.S | re.I)
UI = re.compile(r'uiName\s*=\s*"([^"]*)"', re.I)
TARGETS = ('v19', 'v20', 'v21', 'rebuilt')


def addon_names(folder):
    res = set()
    for z in sorted(os.listdir(folder)):
        if not z.lower().endswith('.zip'):
            continue
        Z = zipfile.ZipFile(os.path.join(folder, z))
        for n in Z.namelist():
            if n.lower().endswith('.cs'):
                for m in DB.finditer(Z.read(n).decode('latin-1')):
                    u = UI.search(m.group(1))
                    if u and u.group(1).strip() and '%' not in u.group(1):
                        res.add(u.group(1).strip())
    return res


def main(data, *dirs):
    with open(os.path.join(data, 'bricks.tsv'), encoding='utf-8', newline='') as f:
        rows = list(csv.DictReader(f, delimiter='\t', quoting=csv.QUOTE_NONE))
    known = {r['uiName'].casefold(): r['uiName'] for r in rows}
    base = {r['uiName'] for r in rows if r['source'].startswith('base/')}
    have = {}
    for t, d in zip(TARGETS, dirs):
        for n in base | addon_names(os.path.join(d, 'Add-Ons')):
            have.setdefault(known.get(n.casefold(), n), set()).add(t)
    with open(os.path.join(data, 'stock-bricks.tsv'), 'w', encoding='utf-8') as f:
        f.write('uiName\t%s\n' % '\t'.join(TARGETS))
        for n in sorted(have):
            f.write('%s\t%s\n' % (n, '\t'.join('1' if t in have[n] else '0' for t in TARGETS)))
    print({t: sum(t in v for v in have.values()) for t in TARGETS}, 'not in bricks.tsv:',
          sorted(n for n in have if n.casefold() not in known))


main(*sys.argv[1:])
