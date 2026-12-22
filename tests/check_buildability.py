# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Ogrueb
"""Buildability check and gap rule on a hand-made save (no game needed).
usage: python3 -I tests/check_buildability.py"""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from blsconv import bls, convert

def save(bricks):
    s = bls.Save(description=['buildability test'], colors=[(1.0, 1.0, 1.0, 1.0)] * 64)
    for name, x, y, z, ground in bricks:
        s.bricks.append(bls.Brick(name, (x, y, z), baseplate=ground))
    return s

B = [
    ('2x4', 0, 0, 0.3, 1), ('2x4', 0, 0, 0.9, 0),                         # held, held
    ('16x16 Base', 20, 0, 0.1, 1), ('16x16 Base', 20, 0, 0.3, 0),        # held (ground), loose (base on base)
    ('1x1', 20.25, 0.25, 0.7, 0),                                        # loose (joined to a loose base)
    ('1x1x5', 40.25, 0.25, 1.5, 1), ('16x16 Base', 40, 0, 3.1, 0),       # held, loose (base resting on a column)
    ('1x1', 42.25, 0.25, 2.7, 0),                                        # unsupported: hung under a baseplate
    ('Music Brick', 60.25, 0.25, 0.3, 1), ('1x1', 60.25, 0.25, 0.9, 0),  # dropped game brick under a brick
    ('Music Brick', 70.25, 0.25, 0.3, 1),                                # dropped game brick holding nothing
]
fails = 0
def expect(label, got, want):
    global fails
    ok = got == want
    fails += not ok
    print('%-52s %s (got %s, want %s)' % (label, 'ok' if ok else 'FAIL', got, want))

for gaps, want in (('auto', dict(standin=1, drop=1, held=6, loose=3, floating=1)),
                   ('hole', dict(standin=0, drop=2, held=4, loose=3, floating=2)),
                   ('fill', dict(standin=2, drop=0, held=7, loose=3, floating=1))):
    rep = convert.ToLDraw(gaps=gaps).convert(save(B))[1]
    s = rep.summary
    expect('gaps=%s stand-ins' % gaps, rep.count['stand-in'], want['standin'])
    expect('gaps=%s holes' % gaps, rep.count['drop'], want['drop'])
    expect('gaps=%s held' % gaps, s['held'], want['held'])
    expect('gaps=%s loose' % gaps, s['loose'], want['loose'])
    expect('gaps=%s unsupported' % gaps, s['floating'], want['floating'])
rep = convert.ToLDraw(legal='off', gaps='hole').convert(save(B))[1]
expect('buildability off: no section', len(rep.sections), 0)
sys.exit(1 if fails else 0)
