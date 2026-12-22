# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Ogrueb
"""Build data/ldraw-studs.tsv: where each LDraw part in ldraw-parts.tsv has top studs and where it takes studs
from below, for the buildability check (blsconv/legal.py).

usage: python3 -I tools/build_studs.py <LDraw complete.zip> <data dir>

Columns: part, studs, tubes. Both are space-separated "x,y" points in LDU from the part's body-box centre, in the
brick frame of the other tables (x, y, z up), for the part standing upright.
  studs  origins of the stud primitives that sit on the top face of the body
  tubes  centres of the 1x1 stud cells of the footprint where the underside reaches the floor of the body box
         (cavities walled in on all sides count as floor, so a hollow brick takes a stud in every cell, while an
         inverted slope takes studs only under its low part; a cell counts when the part covers at least 40% of it
         and 70% of what it covers is within a stud's height (4.5 LDU) of the floor, so round parts and parts with a
         shallow recess count). Baseplates take none.
The tube cells are read from the mesh, not from connection data (LDraw has none): a part with a flat solid
underside and no tubes would be listed as taking studs.
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from blsconv import ldraw, shapes
from blsconv.mat import apply, MI

lib_path, data = sys.argv[1:3]
L = ldraw.Library(lib_path)
rows = [l.rstrip('\n').split('\t') for l in open(os.path.join(data, 'ldraw-parts.tsv'), encoding='utf-8')][1:]
fmt = lambda pts: ' '.join('%g,%g' % (round(x, 2), round(y, 2)) for x, y in sorted(pts))
n = 0
with open(os.path.join(data, 'ldraw-studs.tsv'), 'w', encoding='utf-8') as f:
    f.write('part\tstuds\ttubes\n')
    for r in rows:
        part, title = r[0], r[1]
        tris = L.geometry(part + '.dat')
        if not tris:
            continue
        lo, hi = shapes.bbox(tris)                       # LDraw axes: -Y is up, so lo[1] is the top
        c = apply(MI, tuple((lo[k] + hi[k]) / 2 for k in range(3)))
        studs = []
        for sp in L.stud_points(part + '.dat'):
            if abs(sp[1] - lo[1]) < 0.6:
                b = apply(MI, sp)
                studs.append((b[0] - c[0], b[1] - c[1]))
        tubes = []
        if not title.startswith('Baseplate'):
            A, half = shapes.centred(shapes.ld_tris(tris))
            under = shapes.features(A, half)[3]
            nu, nv = len(under), len(under[0])
            cx, cy = max(1, round(2 * half[0] / 20)), max(1, round(2 * half[1] / 20))
            for i in range(cx):
                for j in range(cy):
                    cells = [under[a][b] for a in range(nu) for b in range(nv)
                             if int((a + 0.5) / nu * cx) == i and int((b + 0.5) / nv * cy) == j]
                    solid = [d for d in cells if d is not None]               # sub-cells the part covers at all
                    if len(solid) >= 0.4 * len(cells) and sum(d < 4.5 for d in solid) >= 0.7 * len(solid):
                        tubes.append((-half[0] + (i + 0.5) * 2 * half[0] / cx, -half[1] + (j + 0.5) * 2 * half[1] / cy))
        f.write('%s\t%s\t%s\n' % (part, fmt(studs), fmt(tubes)))
        n += 1
print('parts', n, file=sys.stderr)
