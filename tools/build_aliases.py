# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Ogrueb
"""Build data/ldraw-aliases.tsv: LDraw part numbers that are only another name for a part the tables know.

usage: python3 -I tools/build_aliases.py <LDraw complete.zip> <data dir>     (run it after build_tables.py)

LEGO gives one shape several numbers over the years, and LDraw keeps a file per number that holds nothing but the
real part ("=Brick 2 x 6" 44237 is 2456; "~Moved to 3005"). Models exported from LDD use such numbers. Only files
that place the other part unmoved and unturned are listed; chains are followed to the end.
"""
import csv, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from blsconv import ldraw


def target(L, name):
    refs = [f for f in (l.split() for l in L.read(name).split('\n')) if f and f[0] in '12345']
    if len(refs) != 1 or refs[0][0] != '1' or refs[0][1] != '16':
        return None
    if [float(v) for v in refs[0][2:14]] != [0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1]:
        return None
    return ' '.join(refs[0][14:]).lower().replace('\\', '/')


def main(lib, data):
    L = ldraw.Library(lib)
    with open(os.path.join(data, 'ldraw-parts.tsv'), encoding='utf-8', newline='') as f:
        known = {r['part'].lower() for r in csv.DictReader(f, delimiter='\t', quoting=csv.QUOTE_NONE)}
    rows = []
    for p in L.part_names():
        name = p[:-4]
        if name in known or not (L.title(p) or '').startswith(('=', '~Moved')):
            continue
        t, seen = p, set()
        while t and t not in seen and t[:-4] not in known:
            seen.add(t)
            t = target(L, t) if L.find(t) else None
        if t and t[:-4] in known:
            rows.append((name, t[:-4]))
    with open(os.path.join(data, 'ldraw-aliases.tsv'), 'w', encoding='utf-8') as f:
        f.write('alias\tpart\n')
        for r in rows:
            f.write('%s\t%s\n' % r)
    print(len(rows), 'aliases')


main(*sys.argv[1:])
