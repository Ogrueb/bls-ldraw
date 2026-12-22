# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Ogrueb
"""Target versions, corner bricks and part-number aliases (LDraw -> BLS), no game needed.
usage: python3 -I tests/check_targets.py"""
import itertools, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from blsconv import convert, ldraw, tables

T = tables.Tables()
fails = 0


def expect(label, ok):
    global fails
    fails += not ok
    print('%-60s %s' % (label, 'ok' if ok else 'FAIL'))


def cells(bricks):
    """The studs a list of plain bricks covers, in quarter studs."""
    out = set()
    for ui, p, a, _ in bricks:
        sx, sy, _ = T.bricks[ui]['size']
        if a % 2:
            sx, sy = sy, sx
        out |= {(round((p[0] - sx / 4 + .25 + i * .5) * 4), round((p[1] - sy / 4 + .25 + j * .5) * 4))
                for i, j in itertools.product(range(sx), range(sy))}
    return out


# an L-shaped part covers its corner stud and the two next to it; origin at the corner stud
STUDS = {'2357': [(0, 0), (20, 0), (0, 20)], '2420': [(0, 0), (20, 0), (0, 20)]}
ROT = ['1 0 0 0 1 0 0 0 1', '0 0 1 0 1 0 -1 0 0', '-1 0 0 0 1 0 0 0 -1', '0 0 -1 0 1 0 1 0 0']
for part, r in itertools.product(STUDS, ROT):
    parts = ldraw.read_model('1 4 0 0 0 %s %s.dat' % (r, part))
    m = parts[0][1]
    want = {(round((m[0] * x + m[2] * z) / 10), round((m[8] * x + m[10] * z) / 10)) for x, z in STUDS[part]}
    b = convert.ToBLS(T=T).convert(parts)[0]
    expect('%s split at angle %d covers the same studs' % (part, b[0][2]), cells(convert.split_corner(*b[0])) == want)
    b = convert.ToBLS(target='rebuilt').convert(parts)[0]
    expect('%s for Rebuilt covers the same studs' % part, b[0][0] in tables.L_BRICKS or cells(b) == want)
expect('part number alias: 44237 is 2456', T.resolve('44237.dat') == '2456')
for t in tables.TARGETS:
    X = tables.Tables(target=t)
    conv = convert.ToBLS(T=X)
    bad = [p for p in X.parts for r in ROT[:1] for b in conv.convert([(4, (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0), p + '.dat')])[0]
           if b[0] not in X.bricks]
    expect('%s: every part gives only bricks that ship with it' % t, not bad)
sys.exit(1 if fails else 0)
