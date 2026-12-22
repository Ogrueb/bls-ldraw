# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Ogrueb
"""BLS -> LDraw -> BLS on every save given: every twin brick must come back with the same name (print bricks
return as their plain twin), position, angle and colour.
usage: python3 check_roundtrip.py <dir with .bls files>..."""
import os, sys, glob, collections
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from blsconv import bls, convert

to_ld = convert.ToLDraw(direct_colours=True)
to_bl = convert.ToBLS()
T = to_ld.T
tot = collections.Counter(); why = collections.Counter(); ex = {}
for d in sys.argv[1:]:
    for path in sorted(glob.glob(os.path.join(d, '**', '*.bls'), recursive=True)):
        s = bls.read(path)
        lines, _ = to_ld.convert(s)
        back, _ = to_bl.convert(lines)
        got = collections.Counter((ui, tuple(round(v, 3) for v in p), a % (2 if T.bricks[ui]['size'][0] == T.bricks[ui]['size'][1] and False else 4), c) for ui, p, a, c in back)
        by_pos = collections.defaultdict(list)
        for k in got:
            by_pos[k[1]].append(k)
        for b in s.bricks:
            row = T.map.get(T.brick_name(b.name))
            if not row or row['outcome'] != 'twin' or not b.rendering:
                continue
            tot['twin bricks'] += 1
            r, g, bb, al = s.colors[b.color]
            code = to_ld.colour(s.colors[b.color], b.color_fx)
            want_ui = T.brick_name(b.name)
            key = (want_ui, tuple(round(v, 3) for v in b.pos), b.angle, code)
            if got[key] <= 0:
                same = [k for k in by_pos.get(key[1], []) if got[k] > 0 and k[2:] == key[2:] and T.map[k[0]]['parts'] == row['parts']]
                if same:
                    key = same[0]
            if got[key] > 0:
                got[key] -= 1; tot['returned exactly'] += 1
                if key[0] != want_ui: tot['returned as another brick with the same LEGO part (e.g. print lost)'] += 1
            else:
                # same brick, other angle? (symmetric shapes)
                alt = [k for k in by_pos.get(key[1], []) if got[k] > 0 and k[0] == want_ui and k[3] == code]
                w = 'same place, angle %d -> %d' % (b.angle, alt[0][2]) if alt else 'missing'
                why[(b.name, w if alt else w)] += 1
                ex.setdefault((b.name, w), (path, bls.brick_line(b)))
print(dict(tot))
for k, n in why.most_common(30):
    print(n, k, ex[k])
