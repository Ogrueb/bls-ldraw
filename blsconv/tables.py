# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Ogrueb
"""Loads the converter's data tables (data/*.tsv)."""
import os, csv

DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data')

# L-shaped bricks as two plain ones: (uiName, x, y from the box centre in world units, quarter turns)
L_BRICKS = {
    '2x2 Corner': (('1x2', -0.25, 0, 0), ('1x1', 0.25, -0.25, 0)),
    '1x1F Corner Tile': (('1x2F', -0.25, 0, 0), ('1x1F', 0.25, 0.25, 0)),
}
TARGETS = ('v19', 'v20', 'v21', 'rebuilt')


def _rows(name, data=DATA):
    with open(os.path.join(data, name), encoding='utf-8', newline='') as f:
        return list(csv.DictReader(f, delimiter='\t', quoting=csv.QUOTE_NONE))


def parse_spec(s):
    out = []
    for item in filter(None, s.split(';')):
        p, rest = item.split('@')
        v = rest.split(',')
        out.append((p.lower(), (float(v[0]), float(v[1]), float(v[2])), int(v[3]), int(v[4]) if len(v) > 4 else 0))
    return out


class Tables:
    def __init__(self, data=DATA, mapfiles=('map.tsv',), brickfiles=('bricks.tsv',), vanilla=False, target=None):
        """target: 'v19', 'v20', 'v21' or 'rebuilt': only bricks that ship with that version (data/stock-bricks.tsv,
        no add-ons to download) are used when writing saves. vanilla: the same as target='v19'."""
        target = target or ('v19' if vanilla else None)
        ships = None
        if target:
            if target not in TARGETS:
                raise ValueError('unknown target %r: use one of %s' % (target, ', '.join(TARGETS)))
            ships = {r['uiName'] for r in _rows('stock-bricks.tsv', data) if r[target] == '1'}
        self.bricks = {}
        for bf in brickfiles:
            for r in _rows(bf, data):
                if ships is not None and r['uiName'] not in ships:
                    continue
                self.bricks.setdefault(r['uiName'], dict(size=(int(r['sizeX']), int(r['sizeY']), int(r['sizeZ'])),
                                                         kind=r['blb'], studs=int(r['studs']), source=r.get('source', '')))
        self.map = {}
        for mf in mapfiles:
            for r in _rows(mf, data):
                self.map.setdefault(r['uiName'], dict(outcome=r['outcome'], parts=parse_spec(r['parts']),
                                                      mismatch=r['mismatch'], note=r['note']))
        self.parts = {}
        for r in _rows('ldraw-parts.tsv', data):
            ck = r['cuboid'].split()
            cub = None
            if ck:
                a, b, h = (int(v) for v in ck[1].split('x'))
                cub = (ck[0], a, b, h)
            self.parts[r['part'].lower()] = dict(title=r['title'], centre=(float(r['cx']), float(r['cy']), float(r['cz'])),
                                                 size=(float(r['sx']), float(r['sy']), float(r['sz'])), cuboid=cub, rev={})
        for r in _rows('ldraw-reverse.tsv', data):
            p = self.parts.get(r['part'].lower())
            if p is not None and (r['brick'] in self.bricks or r['brick'] in L_BRICKS):
                p['rev'][r['way']] = (r['brick'], (float(r['dx']), float(r['dy']), float(r['dz'])), int(r['q']), int(r['r']),
                                      r['outcome'], float(r['mismatch']))
        if target:                  # the nearest brick that ships with the target, where the nearest of all doesn't
            for r in _rows('ldraw-reverse-stock.tsv', data):
                p = self.parts.get(r['part'].lower())
                if p is not None and r['target'] == target and r['way'] not in p['rev']:
                    p['rev'][r['way']] = (r['brick'], (float(r['dx']), float(r['dy']), float(r['dz'])), int(r['q']), int(r['r']),
                                          r['outcome'], float(r['mismatch']))
        if os.path.exists(os.path.join(data, 'ldraw-studs.tsv')):
            pts = lambda t: [tuple(float(v) for v in xy.split(',')) for xy in t.split()]
            for r in _rows('ldraw-studs.tsv', data):
                p = self.parts.get(r['part'].lower())
                if p is not None:
                    p['studs'] = pts(r['studs']); p['tubes'] = pts(r['tubes'])
        self.colours = {}
        for r in _rows('ldraw-colours.tsv', data):
            rgb = r['rgb']
            self.colours[int(r['code'])] = dict(name=r['name'], rgb=tuple(int(rgb[i:i + 2], 16) / 255 for i in (0, 2, 4)),
                                                alpha=int(r['alpha']) / 255, flags=r['flags'].split())
        self.aliases = {}           # LDraw numbers that are only another name for a known part (44237 -> 2456)
        if os.path.exists(os.path.join(data, 'ldraw-aliases.tsv')):
            self.aliases = {r['alias']: r['part'].lower() for r in _rows('ldraw-aliases.tsv', data)}
        self.ldd_names = {}
        if os.path.exists(os.path.join(data, 'ldd-names.tsv')):
            for r in _rows('ldd-names.tsv', data):
                self.ldd_names[r['part'].lower()] = r['ldd_name'].lower()
        self.addon_bricks = {}
        if os.path.exists(os.path.join(data, 'addon-bricks.tsv')):
            for r in _rows('addon-bricks.tsv', data):
                self.addon_bricks.setdefault(r['uiName'].casefold(), []).append(
                    (r['addon'], (int(r['sizeX']), int(r['sizeY']), int(r['sizeZ'])), r['blb']))
        self.v19_palette = [tuple(float(r[k]) for k in 'rgba') for r in _rows('v19-colours.tsv', data)]
        self._post()
    def brick_name(self, name):
        """A save's brick name -> the uiName in the tables, or None. Blockland looks names up without regard to
        case; saves written by later versions carry the degree sign as UTF-8 ('Â°'), and some have stray spaces."""
        if name in self.map:
            return name
        if not hasattr(self, '_fold'):
            self._fold = {k.casefold(): k for k in self.map}
        n = name.replace('Â°', '°').replace('\u00c2\u00b0', '°')
        return self._fold.get(n.casefold()) or self._fold.get(n.strip().casefold())

    def resolve(self, name):
        """An LDraw part reference -> the part name in the tables: exact, else the unpatterned base
        (3039p05 -> 3039), else another letter variant of the same mould (3068a -> 3068b). None if unknown."""
        import re
        n = name.lower().replace('\\', '/').split('/')[-1]
        n = re.sub(r'^.* - ', '', n)
        n = n[:-4] if n.endswith('.dat') else n
        n = self.aliases.get(n, n)
        if n in self.parts:
            return n
        m = re.match(r'^(\d+[a-z]?)(?:p[0-9a-z]{2,4}|d[0-9a-z]{2,3}|c\d\d[a-z]?)$', n)
        if m and m.group(1) in self.parts:
            return m.group(1)
        base = self.aliases.get(m.group(1), m.group(1)) if m else n
        if base in self.parts:
            return base
        d = re.match(r'^(\d+)[a-z]?$', base)
        if d:
            for suf in ('', 'b', 'a', 'c', 'd', 'e'):
                if d.group(1) + suf in self.parts:
                    return d.group(1) + suf
        return None

    def _post(self):
        # LDraw cuboids by (kind, a<=b, height in plates)
        self.ld_cuboids = {}
        self.ld_cuboids_all = {}
        for p, i in self.parts.items():
            if i['cuboid']:
                self.ld_cuboids.setdefault(i['cuboid'], p)
                self.ld_cuboids_all.setdefault(i['cuboid'], []).append(p)
        # Blockland cuboid bricks usable for filling: plain bricks and plates, not baseplates, cubes or prints
        self.bl_cuboids = {}
        for ui, b in self.bricks.items():
            if b['kind'] != 'BRICK' or ui.endswith(('Base', 'Cube')) or 'Print' in ui:
                continue
            sx, sy, sz = b['size']
            self.bl_cuboids.setdefault((min(sx, sy), max(sx, sy), sz), (ui, sx, sy))
