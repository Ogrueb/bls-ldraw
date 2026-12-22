# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Ogrueb
"""Build data/addon-bricks.tsv, the brick add-on index the converter uses to guess boxes for brick names its main
tables don't cover (see ToLDraw.addon_sizes).

usage: python3 -I tools/build_addon_index.py <addon-inventory.tsv> [<data dir>]

addon-inventory.tsv lists every fxDTSBrickData in a folder of brick add-on zips; make it with tools/addon_inventory.py.
The shipped table covers the 624 brick add-ons (Retail/Brick) in Add-ons.zip of the archive.org item BlocklandArchivers.
Columns written: addon, uiName, sizeX, sizeY, sizeZ (studs, studs, plates), blb (BRICK = plain box).
"""
import csv, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from blsconv.tables import DATA

src = sys.argv[1]
data = sys.argv[2] if len(sys.argv) > 2 else DATA
seen = set()
with open(src, encoding='utf-8', errors='replace', newline='') as f, \
        open(os.path.join(data, 'addon-bricks.tsv'), 'w', encoding='utf-8', newline='') as o:
    o.write('addon\tuiName\tsizeX\tsizeY\tsizeZ\tblb\n')
    for r in csv.DictReader(f, delimiter='\t', quoting=csv.QUOTE_NONE):
        try:
            sz = [int(float(r[k])) for k in ('sizeX', 'sizeY', 'sizeZ')]
        except ValueError:
            continue
        addon = r['addon'].replace('%20', ' ').replace('%28', '(').replace('%29', ')')
        key = (addon, r['uiName'].casefold())
        if key in seen or min(sz) < 1 or '\t' in r['uiName']:
            continue
        seen.add(key)
        o.write('%s\t%s\t%d\t%d\t%d\t%s\n' % (addon, r['uiName'], *sz, r['type']))
