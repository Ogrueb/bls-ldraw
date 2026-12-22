# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Ogrueb
"""Build the converter's data tables from a Blockland v19 install, a list of its base bricks, optional brick add-on zips and
the LDraw library.

usage: python3 -I tools/build_tables.py <v19 install dir> <base bricks: uiName<TAB>datablock per line, latin-1>
                                         <LDraw complete.zip> <out data dir> [add-on zip ...] [--extra add-on zip ...]

The base brick list is the first two columns of the rows of data/bricks.tsv whose source starts with "base/": the
v19 scripts are compiled, so the names can't be read from the install itself.

Add-on zips are read in the order given and the first definition of a name wins. Zips after --extra are extension
add-ons: see N_BASE_ZIPS below. PyPy runs this about ten times faster than CPython.

Writes (all TSV):
  bricks.tsv         every Blockland brick known: uiName, datablock, size (studs, studs, plates), blb kind,
                     studs on top, source (base game, or the add-on zip)
  map.tsv            Blockland brick -> LDraw: outcome (twin/approx/composite/fill/shell/drop), parts spec,
                     mismatch (0..1 shape difference), note, gap (why no twin; see gap_class)
  ldraw-parts.tsv    LDraw parts the tables use: body-box centre (part-local LDU, studs excluded), body size in
                     the brick frame (x, y, z-up LDU), cuboid class (kind AxBxH-plates) for plain boxes
  ldraw-reverse.tsv  LDraw part -> Blockland brick for each way up the part can be (up / down / side)
  ldraw-reverse-stock.tsv  the same per target version, only where the brick in ldraw-reverse.tsv doesn't ship with
                     that version and a brick that does is close enough (needs data/stock-bricks.tsv in the out dir,
                     made by tools/build_stock.py)
  ldraw-colours.tsv  LDConfig.ldr colours (code, name, rgb, alpha, material flags)

A parts spec is ';'-joined "part@dx,dy,dz,q,r": the part's body-box centre sits at (dx,dy,dz) LDU from the brick's
box centre in the brick frame (x, y as in the .blb, z up); the part is tipped by r (0 upright, 1/2 +-90 about x,
3/4 +-90 about y, 5 upside down) then turned q quarter turns about z, after the LDraw->Blockland axis change.
'fill' and 'shell' outcomes fill the brick's box with standard LDraw bricks and plates.
"""
import os, sys, re, zipfile, collections, pickle
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from blsconv import ldraw, shapes
from blsconv.mat import MI

inst, rows_path, lib_path, out = sys.argv[1:5]
addon_zips = [a for a in sys.argv[5:] if a != '--extra']
# zips after a literal --extra argument are extension add-ons (families beyond the baseline): their bricks get rows,
# but never take a name that differs from an earlier one only in case (Blockland's lookup ignores case, so the
# earlier brick wins in the game), and never replace a baseline brick in the reverse table
N_BASE_ZIPS = sys.argv[5:].index('--extra') if '--extra' in sys.argv[5:] else len(addon_zips)
os.makedirs(out, exist_ok=True)
L = ldraw.Library(lib_path)
TWIN, APPROX = 0.07, 0.25
TIP_STUDS = {1: 0.06, 2: 0.06, 3: 0.06, 4: 0.06, 5: 0.10}   # extra mismatch for a studded part tipped (r) in the forward map

# ------------------------------------------------------------------ Blockland bricks
DB = re.compile(r'datablock\s+fxDTSBrickData\s*\(\s*([^\s:)]+)\s*(?::\s*([^\s)]+))?\s*\)\s*\{(.*?)\}', re.S | re.I)
KV = re.compile(r'(\w+)\s*=\s*"?([^";]*)"?\s*;')


ZIP_BLBS = {}         # .blb files of every add-on zip read so far: bot spawn bricks use another add-on's file


def zip_bricks(path, label):
    """fxDTSBrickData datablocks of a brick add-on zip -> {uiName: (datablock, source, blb text or None, fields)}
    Doors, chests and coffins define their open and closed state under one uiName. Only the state with a category is
    in the brick menu, and it is the one the game's name table (and so a save) refers to: checked in Rebuilt v2.39."""
    Z = zipfile.ZipFile(path)
    names = {os.path.basename(n).lower(): n for n in Z.namelist()}
    for b, n in names.items():
        if b.endswith('.blb'):
            ZIP_BLBS.setdefault(b, Z.read(n).decode('latin-1'))
    defs = {}
    res = {}
    for n in Z.namelist():
        if not n.lower().endswith('.cs'):
            continue
        for m in DB.finditer(Z.read(n).decode('latin-1')):
            kv = {k.lower(): v.strip() for k, v in KV.findall(m.group(3))}
            if m.group(2) and m.group(2) in defs:
                kv = {**defs[m.group(2)], **kv}
            defs[m.group(1)] = kv
            ui = kv.get('uiname')
            if not ui:
                continue
            bf = os.path.basename(kv.get('brickfile', '').replace('\\', '/')).lower()
            text = Z.read(names[bf]).decode('latin-1') if bf in names else ZIP_BLBS.get(bf)
            if ui not in res or (kv.get('category') and not res[ui][3].get('category')):
                res[ui] = (m.group(1), '%s/%s' % (label, bf), text, kv)
    return res


def top_studs(text):
    """A .blb draws studs where a TEX:TOP face's UVs span whole stud cells; tile add-ons map only the flat middle
    of the stud texture (UVs 0.2-0.8), which has no stud."""
    lines = [l.strip() for l in text.replace('\r', '').split('\n')]
    for i, l in enumerate(lines):
        if l.upper() == 'TEX:TOP':
            try:
                j = lines.index('UV COORDS:', i)
                uv = [tuple(float(v) for v in lines[j + k].split()[:2]) for k in range(1, 5)]
            except (ValueError, IndexError):
                return True
            if max(u for u, _ in uv) - min(u for u, _ in uv) > 0.95 or max(v for _, v in uv) - min(v for _, v in uv) > 0.95:
                return True
    return False


bricks = {}
blbs = {}
for r, _, fs in os.walk(os.path.join(inst, 'base/data/bricks')):
    for f in fs:
        if f.lower().endswith('.blb'):
            p = os.path.join(r, f)
            blbs[f[:-4].lower()] = ('base/' + os.path.relpath(p, os.path.join(inst, 'base')).replace('\\', '/'), open(p, encoding='latin-1').read())
v19_addons = {}
for z in sorted(os.listdir(os.path.join(inst, 'Add-Ons'))):
    if z.startswith('Brick_'):
        v19_addons.update(zip_bricks(os.path.join(inst, 'Add-Ons', z), 'v19 Add-Ons/' + z))
for line in open(rows_path, encoding='latin-1'):
    ui, db = line.rstrip('\n').split('\t')[:2]
    if ui in bricks:
        continue
    if ui in v19_addons:
        d, src, text, _ = v19_addons[ui]
    else:
        k = {'music': '1x1music'}.get(db[5:-4].lower(), db[5:-4].lower())
        src, text = blbs[k]; d = db
    bricks[ui] = dict(db=d, src=src, text=text, origin='v19')
for ui, (d, src, text, _) in v19_addons.items():
    bricks.setdefault(ui, dict(db=d, src=src, text=text, origin='v19'))
for n_zip, z in enumerate(addon_zips):
    label = os.path.basename(z)
    ext = n_zip >= N_BASE_ZIPS
    folded = {k.casefold() for k in bricks} if ext else ()
    for ui, (d, src, text, kv) in zip_bricks(z, label).items():
        if ui in bricks or ui.casefold() in folded:
            continue
        if text is None:
            sx, sy, sz = kv.get('bricksizex'), kv.get('bricksizey'), kv.get('bricksizez')
            if not (sx and sy and sz):
                continue
            text = '%s %s %s\nBRICK\n' % (sx, sy, sz)
        bricks[ui] = dict(db=d, src=src, text=text, origin=label, ext=ext)

for ui, B in bricks.items():
    hd = B['text'].replace('\r', '').split('\n')
    B['size'] = tuple(int(float(v)) for v in hd[0].split()[:3])
    B['kind'] = hd[1].strip().upper() or 'BRICK'
    B['studs'] = 1 if (B['kind'] == 'BRICK' or top_studs(B['text'])) else 0
    B['tris'] = shapes.blb_tris(B['text'])[1]
print('bricks', len(bricks), collections.Counter(B['origin'] for B in bricks.values()).most_common(30), file=sys.stderr)

# ------------------------------------------------------------------ LDraw pool
POOL_FAMILIES = ('Slope Brick', 'Arch', 'Brick', 'Plate', 'Tile', 'Cone', 'Dish', 'Fence', 'Panel', 'Window', 'Wedge', 'Wing',
                 'Bar', 'Support', 'Cylinder', 'Plant', 'Baseplate', 'Brick ', 'Hinge', 'Bracket')
titles = {}
for p in L.part_names():
    t = L.title(p) or ''
    if t.startswith(('~', '=', '_')) or re.search(r'Pattern|Sticker|Patt\.|\bw/|Technic|Duplo|Primo|Quatro', t):
        continue
    if re.match(r'^\d+[a-z]?(p|d)[0-9a-z]{2,4}\.dat$', p, re.I):     # printed/decorated variant: the plain part covers it
        continue
    titles[p] = t
cache_path = os.path.join('/tmp', 'blsconv-pool-v2.pickle')
pool = pickle.load(open(cache_path, 'rb')) if os.path.exists(cache_path) else {}


def info(p):
    if p not in pool:
        try:
            tris = L.geometry(p)
        except Exception:
            tris = None
        if not tris:
            pool[p] = None
        else:
            lo, hi = shapes.bbox(tris)
            top = any(abs(sp[1] - lo[1]) < 0.6 for sp in L.stud_points(p))
            pool[p] = dict(centre=tuple((lo[i] + hi[i]) / 2 for i in range(3)), size=(hi[0] - lo[0], hi[2] - lo[2], hi[1] - lo[1]),
                           tris=shapes.ld_tris(tris), studs=int(top))
    return pool[p]


by_dims = collections.defaultdict(list)
for p, t in sorted(titles.items()):
    if not t.startswith(POOL_FAMILIES):
        continue
    i = info(p)
    if i:
        by_dims[tuple(sorted(round(v * 2) / 2 for v in i['size']))].append(p)
pickle.dump(pool, open(cache_path, 'wb'))
print('pool parts', sum(len(v) for v in by_dims.values()), file=sys.stderr)

# cuboid catalogue: plain bricks, plates, tiles, baseplates whose body is exactly their nominal box
CUB = re.compile(r'^(Brick|Plate|Tile|Baseplate) +(\d+) x +(\d+)(?: x +(\d+))?\b(.*)$')


def cuboid_class(p):
    t = titles.get(p) or ''
    m = CUB.match(t)
    if not m:
        return None
    rest = m.group(5).replace('with Square Corners', '').replace('with Rounded Corners', '')
    if re.search(r'Round|Corner|Slope|Curved|Arch|Hinge|Wedge|Cut|Facet|Bow|Octagon|Dome|Cylinder|Hole|Modified|Clip|Bar|Handle|Pin|Axle|Stud on|Studs on|Side|Lamp|Light|Grille|Ribbed|Groove.*Pattern|Door|Rail|Track|Train|Wheel|Tow|Shooter|Sports|Field|Driveway|Road|Racing|Set|Studs \d|Groups of|Raised|Lattice|Log|Masonry|Profile|Train|Cross|Heart|Triangular|Quarter|Shock|Spring|Turret|Bellshaped|Disk|x  0\.667|Recessed|Inverted|Ring|Bowl', rest):
        return None
    kind, a, b, c = m.group(1).lower(), int(m.group(2)), int(m.group(3)), m.group(4)
    h = {'brick': 3 * int(c) if c else 3, 'plate': 1, 'tile': 1, 'baseplate': 0}[kind]
    i = info(p)
    if not i:
        return None
    sx, sy, sz = i['size']
    if sorted((round(sx), round(sy))) != [20 * min(a, b), 20 * max(a, b)] or (kind != 'baseplate' and abs(sz - 8 * h) > 0.5):
        return None
    return (kind, min(a, b), max(a, b), h)


cuboid_part = {}
for p in titles:
    k = cuboid_class(p)
    if k:
        rank = (len(titles[p]), len(p), p)
        if k not in cuboid_part or rank < cuboid_part[k][0]:
            cuboid_part[k] = (rank, p)
cuboid_part = {k: v[1] for k, v in cuboid_part.items()}
print('cuboid parts', len(cuboid_part), file=sys.stderr)

# ------------------------------------------------------------------ Blockland -> LDraw
EXTRA = {'2x2 Disc': ['4150'], 'Pine Tree': ['3471', '2435'], 'Castle Wall': ['4444', '3581']}
PREFER = {
    '1x1 Round': '3062b', '1x1F Round': '6141', '2x2F Round': '4032b', '-45° Ramp 2x': '3660b', '-45° Ramp 2x Print': '3660b',
    '-45° Ramp 1x': '3665b', '-25° Ramp 2x': '3747b', '-25° Ramp 1x': '4287c', '45° Crest End': '3048b', '45° Crest 1x': '3044b',
    '45° Ramp 1x': '3040b', '2x2x2 Cone': '3942c', '1x1 Cone': '4589',
    '2x2 Round': '3941', '2x2 Octo': '3941',      # the common mould; 6143 is the same shape with a smoother underside
}
OVERRIDE = {
    'Spawn Point': ('drop', '', 'game object, no LEGO part'),
    'Vehicle Spawn': ('drop', '', 'game object, no LEGO part'),
    'Music Brick': ('drop', '', 'game object, no LEGO part'),
    'Checkpoint': ('drop', '', 'game object, no LEGO part'),
    '2x2 Disc': ('approx', '4150@0,0,0,0,0', 'round 2x2 tile; the Blockland disc is wider (3x3 box)'),
    '1x4x2 Fence': ('approx', '3185@0,0,0,0,0', 'lattice fence'),
    '1x4x2 Picket': ('approx', '33303@0,0,0,0,0', 'picket fence'),
    'Castle Wall': ('fill', '', 'no LEGO part; filled with bricks'),
    '80° Ramp 1x': ('approx', '3004@0,0,-48,1,0;3004@0,0,-24,1,0;4460b@0,0,24,2,0', 'no 80° slope in LEGO: two 1x2 bricks under a 75° 1x2x3 slope'),
    '80° Ramp 2x': ('approx', '3003@0,0,-48,0,0;3003@0,0,-24,0,0;3684a@0,0,24,2,0', 'no 80° slope in LEGO: two 2x2 bricks under a 75° 2x2x3 slope'),
    '80° Ramp Corner': ('approx', '3003@0,0,-48,0,0;3003@0,0,-24,0,0;3685@0,0,24,1,0', 'no 80° slope in LEGO: two 2x2 bricks under a 75° corner'),
    '-80° Ramp 1x': ('approx', '2449@0,0,-24,2,0;3004@0,0,24,1,0;3004@0,0,48,1,0', 'no 80° slope in LEGO: 75° inverted 1x2x3 under two 1x2 bricks'),
    '-80° Ramp 2x': ('approx', '2449@-10,0,-24,2,0;2449@10,0,-24,2,0;3003@0,0,24,0,0;3003@0,0,48,0,0', 'no 80° slope in LEGO: two 75° inverted 1x2x3 under two 2x2 bricks'),
    '-72° Ramp 2x': ('composite', '2449@-10,0,0,2,0;2449@10,0,0,2,0', 'two 75° inverted 1x2x3 slopes side by side'),
    '64x64 Base': ('composite', '3811@-320,-320,2,0,0;3811@320,-320,2,0,0;3811@-320,320,2,0,0;3811@320,320,2,0,0', 'four 32x32 baseplates, tops aligned'),
}
# Bricks that ship with v20, v21 and Rebuilt
DOOR = 'LEGO 1x4x6 door frame with a door'
OVERRIDE.update({
    'House Door': ('approx', '60596@0,0,2,0,0;60616a@-0.4,0,2,0,0', DOOR),
    'Plain Door': ('approx', '60596@0,0,2,0,0;60616a@-0.4,0,2,0,0', DOOR),
    'Glassiest Door': ('approx', '60596@0,0,2,0,0;60616a@-0.4,0,2,0,0', DOOR),
    'Window Door': ('approx', '60596@0,0,2,0,0;60623@-0.5,0,2,0,0', DOOR + ' with panes'),
    'Jail Door': ('approx', '60596@0,0,2,0,0;60621@0,0,2,0,0', 'LEGO 1x4x6 door frame with a barred door'),
    'Teledoor': ('approx', '60596@0,0,-2,1,0;60616a@0,-0.4,-2,1,0;3710@0,0,72,1,0', DOOR + ', 1x4 plate on top'),
    'Treasure Chest': ('approx', '4738a@0,0,-3,0,0;3020@0,0,16,0,0', 'LEGO treasure chest with a 2x4 plate as its lid (the real lid is too tall)'),
    'Christmas Tree': ('approx', '3471@0,0,-8.5,0,0', 'LEGO large pine tree (4x4, a little shorter)'),
})
for k in ('Blockhead', 'Horse', 'Shark', 'Zombie'):
    OVERRIDE[k + ' Hole'] = ('drop', '', 'bot spawn, no LEGO part')
for k in ('4x', '8x', '16x', '32x', '64x'):
    OVERRIDE[k + ' Cube'] = ('shell', '', 'hollow shell of standard bricks and plates')
ROADS = {'32x32 Road': '44336', '32x32 Road C': '44342', '32x32 Road T': '44341', '32x32 Road X': '44343'}
NOT_SOLID = re.compile(r'Water|River|Rapids|Spawn|Music|Checkpoint|Zone', re.I)


def spec(p, q, r, off):
    return '%s@%g,%g,%g,%d,%d' % (p[:-4], round(off[0], 3), round(off[1], 3), round(off[2], 3), q, r)


def cuboid_lookup(sx, sy, sz, studs):
    a, b = min(sx, sy), max(sx, sy)
    if sz == 1:
        for k in (('plate', 'tile') if studs else ('tile', 'plate')):
            if (k, a, b, 1) in cuboid_part:
                return cuboid_part[(k, a, b, 1)], k
    elif sz % 3 == 0 and ('brick', a, b, sz) in cuboid_part:
        return cuboid_part[('brick', a, b, sz)], 'brick'
    return None, None


def oriented_size(p, r):
    i = info(p)
    lo, hi = shapes.bbox(shapes.orient(shapes.centred(i['tris'])[0], r))
    return tuple(hi[k] - lo[k] for k in range(3))


def match(B, cands, studs_matter=True):
    scored = []
    for p in cands:
        i = info(p)
        if not i:
            continue
        res = shapes.compare_any(B['tris'], i['tris'])
        if res is None:
            continue
        q, r, e = res
        if studs_matter and r == 0 and i['studs'] != B['studs']:
            e += 0.05
        # a studded LEGO part turned over or on its side puts its studs underneath or sideways, where the
        # Blockland brick has none: the shape compare ignores studs, so charge for it here
        if r and i['studs']:
            e += TIP_STUDS[r]
        scored.append((e, p, q, r))
    scored.sort()
    return scored


def round_stack(sz):
    """1x1 round bricks and round plates stacked to sz plates, bottom up (approximation for thin poles)."""
    out, z = [], -sz * 4
    for h, p in [(3, '3062b')] * (sz // 3) + [(1, '6141')] * (sz % 3):
        out.append('%s@0,0,%g,0,0' % (p, z + h * 4)); z += h * 8
    return ';'.join(out)


OVERRIDE['Pine Tree'] = ('approx', '3471@0,0,%g,0,0' % (-88 + info('3471.dat')['size'][2] / 2), 'LEGO large pine tree (4x4, a little shorter)')

def same_outside(a, b):
    """Two LDraw parts look the same from outside (top height map and side silhouettes, studs and the
    underside left out): letter variants and parts that differ only in inner struts, tubes or hole edges."""
    ia, ib = info(a), info(b)
    if not ia or not ib or any(abs(ia['size'][k] - ib['size'][k]) > 0.6 for k in range(3)):
        return False
    r = shapes.compare(ia['tris'], ib['tris'])
    return r is not None and r[0] == 0 and r[1] < 0.02


def distinct(scored, chosen):
    """Candidates with look-alikes of the chosen part or of an earlier candidate dropped."""
    out, seen = [], [chosen]
    for x in scored:
        if not any(same_outside(x[1], s) for s in seen):
            out.append(x)
            seen.append(x[1])
    return out


rows = []
for n_ui, ui in enumerate(sorted(bricks)):
    if n_ui % 100 == 0:
        print('matching', n_ui, len(bricks), file=sys.stderr, flush=True)
    B = bricks[ui]
    sx, sy, sz = B['size']
    if re.search(r'\bPole\b', ui) and (sx, sy) == (1, 1) and ui not in OVERRIDE:
        rows.append((ui, 'approx', round_stack(sz), '', 'thin pole: 1x1 round bricks and plates')); continue
    if ui in OVERRIDE:
        o, sp, note = OVERRIDE[ui]
        rows.append((ui, o, sp, '', note)); continue
    if NOT_SOLID.search(ui) and B['origin'] == 'v19':
        rows.append((ui, 'drop', '', '', 'not a solid brick')); continue
    if ui in ROADS or (ui.endswith(' Base') and B['origin'] == 'v19'):
        p = ROADS.get(ui) or cuboid_part.get(('baseplate', min(sx, sy), max(sx, sy), 0))
        if p:
            p = p if p.endswith('.dat') else p + '.dat'
            i = info(p)
            q = 0 if round(i['size'][0]) == sx * 20 else 1
            rows.append((ui, 'twin' if ui not in ROADS else 'approx', spec(p, q, 0, (0, 0, sz * 4 - i['size'][2] / 2)), '',
                         'LEGO baseplate, top surface aligned' + ('; road markings differ' if ui in ROADS else '')))
        else:
            rows.append((ui, 'fill', '', '', 'no LEGO baseplate of this size'))
        continue
    lo, hi = shapes.bbox(B['tris'])
    gsize = tuple(hi[k] - lo[k] for k in range(3))
    is_box = B['kind'] == 'BRICK' or shapes.compare(B['tris'], shapes.box_tris(*lo, *hi)) is not None and \
        shapes.compare(B['tris'], shapes.box_tris(*lo, *hi))[1] < 0.02
    full_box = all(abs(gsize[k] - (sx * 20, sy * 20, sz * 8)[k]) < 0.6 for k in range(3))
    if is_box and full_box:
        p, k = cuboid_lookup(sx, sy, sz, B['studs'])
        if p:
            q = 0 if abs(info(p)['size'][0] - sx * 20) < 0.5 else 1
            rows.append((ui, 'twin', spec(p, q, 0, (0, 0, 0)), '0', ('print lost; ' if 'Print' in ui else '') + k))
        else:
            rows.append((ui, 'fill', '', '', 'box with no single LEGO part; filled with bricks and plates'))
        continue
    want = sorted(gsize)
    cands = set()
    for k, v in by_dims.items():         # within 1 LDU per side: cheese slopes are 15.6 LDU tall, not 16
        if all(abs(a - b) <= 1.0 for a, b in zip(k, want)):
            cands |= set(v)
    cands |= {c + '.dat' for c in EXTRA.get(ui, []) if L.find(c + '.dat')}
    scored = match(B, sorted(cands))
    if scored:
        rnd = bool(re.search(r'Round|Octo|Disc|Cone|Pole', ui, re.I))       # on ties, round for round
        near = sorted([x for x in scored if x[0] <= scored[0][0] + 0.005],
                      key=lambda x: (rnd != bool(re.search(r'Round|Cylinder|Cone|Dish', titles.get(x[1], ''))), x[1].startswith('u'), len(x[1]), x[1]))
        scored.remove(near[0]); scored.insert(0, near[0])
        pref = [x for x in scored if x[1] == PREFER.get(ui, '-') + '.dat' and x[0] <= scored[0][0] + 0.06]
        if pref:
            scored.remove(pref[0]); scored.insert(0, pref[0])
    if not scored or scored[0][0] >= APPROX:
        if is_box and all(abs(v / u - round(v / u)) < 0.03 for v, u in zip(gsize, (20, 20, 8))):
            rows.append((ui, 'fill', '', '', 'box-shaped; filled with bricks and plates'))
        else:
            rows.append((ui, 'drop', '', '%.3f' % scored[0][0] if scored else '', 'no close LEGO part' + ('; nearest %s' % scored[0][1][:-4] if scored else '')))
        continue
    e, p, q, r = scored[0]
    osz = oriented_size(p, r)
    off = ((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2] + osz[2] / 2)
    outcome = 'twin' if e < TWIN or p == PREFER.get(ui, '-') + '.dat' else 'approx'
    alts = ' '.join('%s:%.3f' % (pp[:-4], ee) for ee, pp, _, _ in distinct(scored[1:], p)[:3])
    rows.append((ui, outcome, spec(p, q, r, off), '%.3f' % e, '%s%s; next: %s' % (titles.get(p, L.title(p)), ' (on its side)' if r else '', alts)))

# ------------------------------------------------------------------ rows reviewed by eye
# Rows checked by eye on rendered review sheets ("owner" in a note is the project's owner). Pinned rows keep the
# exact part and placement that was reviewed; FIT rows place the given parts (several = side by side or stacked, as LDraw-local offsets in LDU, with
# an optional quarter turn about the part's vertical) in the best orientation among the allowed tips (0 upright,
# 5 upside down: a LEGO stand-in for a Blockland inverted brick that has no buildable LEGO version).
REVIEW = {
    '-45° Center Ramp 1x': ('twin', '18759@0,0,0,0,0', 'owner review: match'),
    '-45° Ramp Corner': ('twin', '3676@0,0,0,1,0', 'owner review: match'),
    '-65° Ramp Corner': ('twin', '78886@0,0,0,0,5', 'owner review: match'),
    '1x1 cone Inv': ('twin', '4589@0,0,0,0,5', 'owner review: match'),
    '1x4x2 Picket': ('twin', '33303@0,0,0,0,0', 'owner review: match'),
    '1x6x2 Arch Up': ('twin', '15254@0,0,0,1,5', 'owner review: match'),
    '2x4x3 Tube': ('twin', '4132@0,0,0,0,0', 'owner review: match'),
    '0.5x0.5 Corner': ('approx', '6231@0,0,0,0,0', 'owner review: rough match'),
    '0.5x0.5 Corner No Overlap': ('approx', '6231@0,0,0,0,0', 'owner review: rough match'),
    '1x 1x1F Vertical Corner Print': ('approx', '6231@0,0,0,0,0', 'owner review: rough match'),
    '1x1 Vertical BOTTOM Ramp': ('approx', '7126@0,0,0,0,0', 'owner review: rough match'),
    '1x1F Wedge': ('approx', '25269@0,0,0,1,0', 'owner review: rough match'),
    '1x2 Inverted Ramp': ('approx', '5404@0,0,-0.1,1,5', 'owner review: rough match'),
    '1x2 Small Ramp': ('approx', '5404@0,0,-0.1,3,0', 'owner review: rough match'),
    '1x4x2 Fence': ('approx', '3185@0,0,0,0,0', 'owner review: rough match'),
    '2x1 Vertical BOTTOM Ramp': ('approx', '7134@0,0,0,0,0', 'owner review: rough match'),
    '2x2 half-round 90': ('approx', '30165@0,0,0,0,0', 'owner review: rough match'),
    '2x2x2 Octo Cone': ('approx', '3942a@0,0,0,0,0', 'owner review: rough match'),
    '2x2x2 Octo Cone Inv': ('approx', '49309@0,0,0,0,0', 'owner review: rough match'),
    '2x2x2 cone Inv': ('approx', '49309@0,0,0,0,0', 'owner review: rough match'),
    '32x32 Road': ('approx', '44336@0,0,2,0,0', 'owner review: rough match'),
    '32x32 Road C': ('approx', '44342@0,0,2,0,0', 'owner review: rough match'),
    '32x32 Road T': ('approx', '44341@0,0,2,0,0', 'owner review: rough match'),
    '32x32 Road X': ('approx', '44343@0,0,2,0,0', 'owner review: rough match'),
    'Pine Tree': ('approx', '3471@0,0,-8.5,0,0', 'owner review: rough match'),
    '-80° Ramp 1x': ('composite', '2449@0,0,-24,2,0;3004@0,0,24,1,0;3004@0,0,48,1,0', 'owner review: composite match; no 80° slope in LEGO: 75° inverted 1x2x3 under two 1x2 bricks'),
    '-80° Ramp 2x': ('composite', '2449@-10,0,-24,2,0;2449@10,0,-24,2,0;3003@0,0,24,0,0;3003@0,0,48,0,0', 'owner review: composite match; no 80° slope in LEGO: two 75° inverted 1x2x3 under two 2x2 bricks'),
    '1x1 Round': ('twin', '3062b@0,0,0,0,0', 'owner review: 1x1 round brick (the common mould; u9026 ties)'),
    '1x1 Octo': ('twin', '3062b@0,0,0,0,0', 'owner review: 1x1 round brick (the common mould; u9026 ties)'),
    '0.25x0.25F Corner': ('drop', '', 'owner review: no LEGO part (quarter-stud brick)'),
    '0.25x0.25F Corner No Overlap': ('drop', '', 'owner review: no LEGO part (quarter-stud brick)'),
    # later review pass
    '1h Panel 1x': ('approx', '36840@0,0,0,3,0', 'owner review: straight 1x1 panel; LEGO has none, bracket 1x1 - 1x1 up has the same L profile'),
    '1x1 Small Ramp': ('approx', '54200@0,0,-0.2,3,0', 'owner review: alt2, 1x1 cheese slope'),
    '1x1 half-round': ('drop', '', 'owner review: too small for a LEGO part (half-stud deep)'),
    '1x2F Vertical Print': ('twin', '3069b@0,6,0,1,3', 'owner review: plain 1x2 tile on its side'),
    '2x1F Left Side Ramp': ('approx', '3069b@0,0,0,0,0', 'plain 1x2 tile (grille only adds a pattern)'),
    '2x1F Right Side Ramp': ('approx', '3069b@0,0,0,0,0', 'plain 1x2 tile (grille only adds a pattern)'),
    '2x2x2Undercarriage': ('twin', '19789@0,0,0,0,0', 'owner review: match'),
    '72° Ramp Cone': ('approx', '3942a@0,0,0,0,0', 'owner review: rough match'),
    '45° Crest T': ('approx', '962@0,0,0,2,0', 'LEGO makes no T-junction ridge; nearest slope part (concave/convex corner)'),
    '45° Crest Plus': ('approx', '3046@0,0,0,0,0', 'LEGO makes no cross ridge; nearest slope part (double concave)'),
    # ---- second review pass
    '1x2 Vertical TOP Ramp': ('drop', '', 'review Dec 22: no LEGO part: one stud wide, 1.67 bricks tall wedge (small ramps pack)'),
    '1x2 Vertical BOTTOM Ramp': ('drop', '', 'review Dec 22: no LEGO part: one stud wide, 1.67 bricks tall wedge (small ramps pack)'),
    '2x2 Vertical TOP Ramp': ('drop', '', 'review Dec 22: no LEGO part: 1.67 bricks tall wedge (small ramps pack)'),
    '2x2 Vertical BOTTOM Ramp': ('drop', '', 'review Dec 22: no LEGO part: 1.67 bricks tall wedge (small ramps pack)'),
    '1x1 Topless Ramp x1': ('drop', '', 'review Dec 22: no LEGO part: knife-edge ramp one stud long, too sharp'),
    '1x1 Topless Ramp x1 Inverted': ('drop', '', 'review Dec 22: no LEGO part: knife-edge ramp one stud long, too sharp'),
    '1x1 Topless Ramp x2': ('drop', '', 'review Dec 22: no LEGO part: knife-edge ramp one stud long, too sharp'),
    '1x1 Topless Ramp x2 Inverted': ('drop', '', 'review Dec 22: no LEGO part: knife-edge ramp one stud long, too sharp'),
    '1x2 Wedge 1/4th Female Left': ('drop', '', 'review Dec 22: no LEGO part: one-stud-wide wedge plate, too small'),
    '1x2 Wedge 1/4th Female Right': ('drop', '', 'review Dec 22: no LEGO part: one-stud-wide wedge plate, too small'),
    '1x2 Wedge Left': ('drop', '', 'review Dec 22: no LEGO part: one-stud-wide wedge plate, too small'),
    '1x2 Wedge Right': ('drop', '', 'review Dec 22: no LEGO part: one-stud-wide wedge plate, too small'),
    'Bacon': ('drop', '', 'review Dec 22: miss: no LEGO part of this shape and size'),
    'Baguette': ('drop', '', 'review Dec 22: miss: LEGO French bread (4342) is a stud longer than the brick'),
    'Carrot Bundle': ('drop', '', 'review Dec 22: miss: no LEGO part of this shape and size'),
    'Pear': ('drop', '', 'review Dec 22: miss: no LEGO part of this shape and size'),
    'Steak': ('drop', '', 'review Dec 22: miss: no LEGO part of this shape and size'),
    # ---- answers on open questions
    '2h Panel 1x': ('composite', '73825@0,-2,4,0,0;3024@0,0,-20,0,0', 'owner Dec 22: approved composite; LEGO has no straight 1x1x2 panel: bracket 1x1 - 2x1 up on a 1x1 plate (its wall sits 4 LDU outside the stud cell)'),
    '1x1 Vert Thick Pole': ('approx', '3713@0,0,1,1,0', 'owner Dec 22: rough stand-in turned to lie along the pole: Technic bush on its side (2 LDU taller than the cell)'),
}
FIT = {
    '-25° Ramp 3x': ('approx', [('3747a', (0, 0, 0), 0), ('4287b', (30, 0, 0), 0)], [0], 'owner review: two inverted 33° slopes side by side (3x2 + 3x1)'),
    '-25° Ramp 4x': ('approx', [('3747a', (0, 0, 0), 0), ('3747a', (40, 0, 0), 0)], [0], 'owner review: two inverted 33° 3x2 slopes side by side'),
    '-25° Ramp Corner': ('approx', [('3675', (0, 0, 0), 0)], [5], 'owner review: upside-down 33° corner; LEGO has no inverted 33° corner, so not buildable as is'),
    '-45° -25° Inv Adapter C': ('approx', [('3747a', (0, 0, 0), 0)], [0], 'owner review: inverted 33° 3x2 slope'),
    '-45° -25° Inv Adapter D': ('approx', [('3747a', (0, 0, 0), 0)], [0], 'owner review: inverted 33° 3x2 slope'),
    '-65° Center Ramp 1x': ('composite', [('18759', (0, 0, 0), 0), ('3622', (0, -24, 0), 1)], [0], 'owner review: 1x3 brick on an inverted double 45° slope'),
    '-80° Center Ramp 1x': ('composite', [('18759', (0, 0, 0), 0)] + [('3622', (0, -24 * k, 0), 1) for k in range(1, 5)], [0], 'owner review: four 1x3 bricks on an inverted double 45° slope'),
    '-65° Ramp 1x': ('approx', [('60481a', (0, 0, 0), 0)], [5], 'owner review: upside-down 65° 2x1x2 slope; no inverted 65° 1-wide LEGO slope found, not buildable as is'),
    '-65° Ramp 2x': ('approx', [('3678b', (0, 0, 0), 0)], [5], 'owner review: upside-down 65° 2x2x2 slope; no inverted LEGO version, not buildable as is'),
    '-72° Ramp Corner': ('approx', [('3685', (0, 0, 0), 0)], [0, 1, 2, 3, 4, 5], 'owner review: 75° 2x2x3 double convex corner'),
    '1h Panel 2x': ('twin', [('4865a', (0, 0, 0), 0)], [0], 'owner review: match (turned the right way)'),
    '1h Panel 4x': ('twin', [('15207', (0, 0, 0), 0)], [0], 'owner review: match (turned the right way)'),
    '1h Panel Corner 1x': ('twin', [('6231', (0, 0, 0), 0)], [0], 'owner review: match (turned the right way)'),
    '2h Panel 2x': ('twin', [('4864a', (0, 0, 0), 0)], [0], 'owner review: match (turned the right way)'),
    '2h Panel 4x': ('twin', [('14718', (0, 0, 0), 0)], [0], 'owner review: match (turned the right way)'),
    '1x1 Vertical TOP Ramp': ('twin', [('7126', (0, 0, 0), 0)], [5], 'owner review: match, upside down'),
    '1x3 Arch Up': ('approx', [('4490', (0, 0, 0), 0)], [5], 'owner review: upside-down 1x3 arch (Blockland arch up)'),
    '1x4 Arch Up': ('approx', [('3659', (0, 0, 0), 0)], [5], 'owner review: upside-down 1x4 arch (Blockland arch up)'),
    '1x6x1 Arch Up': ('approx', [('3455', (0, 0, 0), 0)], [5], 'owner review: upside-down 1x6 arch (Blockland arch up)'),
    '2x2 Disc': ('twin', [('4740', (0, 0, 0), 0)], [0], 'owner review: match, 2x2 dish'),
    '2x2 disc Inv': ('twin', [('4740', (0, 0, 0), 0)], [5], 'owner review: match, 2x2 dish upside down'),
    # added with the underside view (Dec 21 2026): the compare used to see these as plain
    # bricks because it never looked from below; LEGO makes the inverted 45° slope only 1 and 2 studs wide
    '-45° Ramp 3x': ('composite', [('3660b', (0, 0, 0), 0), ('3665b', (30, 0, 0), 0)], [0], 'inverted 45° 2x2 and 2x1 slopes side by side'),
    '-45° Ramp 4x': ('composite', [('3660b', (40 * k, 0, 0), 0) for k in range(2)], [0], 'two inverted 45° 2x2 slopes side by side'),
    '-45° Ramp 8x': ('composite', [('3660b', (40 * k, 0, 0), 0) for k in range(4)], [0], 'four inverted 45° 2x2 slopes side by side'),
    '-45° Ramp 16x': ('composite', [('3660b', (40 * k, 0, 0), 0) for k in range(8)], [0], 'eight inverted 45° 2x2 slopes side by side'),
    '-72° Center Ramp 1x': ('composite', [('3005', (0, 0, 0), 0), ('18759', (0, -24, 0), 0), ('3622', (0, -48, 0), 1)], [0],
                            'owner review: composite, 1x1 brick + inverted 45° 3x1 + 1x3 brick'),
    # ---- answers on open questions: approved composites
    '1x5 Arch': ('composite', [('78329', (0, 0, 0), 0), ('24201', (30, 12, 0), 1), ('24201', (-30, 12, 0), 3), ('3005', (-40, 32, 0), 0), ('3005', (40, 32, 0), 0)], [0],
                 'owner Dec 22: approved composite; LEGO has no 1x5x2 arch: 1x5 plate over two inverted curved 2x1 slopes on 1x1 brick legs'),
    '1x5 Arch Up': ('composite', [('78329', (0, 0, 0), 0), ('49307', (-20, -12, 0), 0), ('49307', (20, -12, 0), 2)] + [('3024', (x, -8, 0), 0) for x in (-40, 40)]
                    + [('3024', (x, -16, 0), 0) for x in (-40, 40)] + [('3005', (x, -32, 0), 0) for x in (-40, 40)], [0],
                    'owner Dec 22: approved composite: 1x5 plate, two 1x1 curved-top bricks inside, two 1x1 plates and a 1x1 brick at each end'),
    # ---- second review pass
    '-18° Ramp 1x': ('approx', [('60477', (0, 0, 0), 0)], [5], 'review Dec 22: upside-down 18° 4x1 slope; LEGO has no inverted 18° slope, not buildable as is'),
    '-18° Ramp 2x': ('approx', [('30363', (0, 0, 0), 0)], [5], 'review Dec 22: upside-down 18° 4x2 slope; LEGO has no inverted 18° slope, not buildable as is'),
    '-18° Ramp Corner': ('approx', [('43708', (0, 0, 0), 0)], [5], 'review Dec 22: upside-down 4x4 triple wedge (as 18° Ramp Corner); not buildable as is'),
    '18° Ramp 4x': ('composite', [('30363', (40 * k, 0, 0), 0) for k in range(2)], [0], 'review Dec 22: two 18° 4x2 slopes side by side'),
    '1x1 Inverted Ramp': ('approx', [('54200', (0, 0, 0), 0)], [5], 'review Dec 22: upside-down 1x1 cheese slope (as 1x1 Small Ramp); not buildable as is'),
    '2x1 Inverted Ramp': ('approx', [('85984', (0, 0, 0), 0)], [5], 'review Dec 22: upside-down 1x2 cheese slope (as 2x1 Small Ramp); not buildable as is'),
    '2x1 Vertical TOP Ramp': ('approx', [('7134', (0, 0, 0), 0)], [5], 'review Dec 22: upside-down 1x2 curved-top brick (as 2x1 Vertical BOTTOM Ramp)'),
    '-25° Inv Ramp Corner': ('approx', [('99301', (0, 0, 0), 0)], [5], 'review Dec 22: upside-down 33° 3x3 double concave slope; LEGO has no inverted one, not buildable as is'),
    '2x4x3 Windscreen': ('approx', [('2352', (0, 0, 0), 0)], [0], 'review Dec 22: rough match, LEGO 2x4x3 windscreen'),
    '2x4x3 Windscreen Inv': ('approx', [('2352', (0, 0, 0), 0)], [5], 'review Dec 22: LEGO 2x4x3 windscreen upside down; not buildable as is'),
    '2x2x1 Octo Cone': ('approx', [('98100', (0, 0, 0), 0)], [0], 'review Dec 22: rough match, 2x2 truncated cone'),
    '2x2x1 Octo Cone Inv': ('approx', [('98100', (0, 0, 0), 0)], [5], 'review Dec 22: 2x2 truncated cone upside down; not buildable as is'),
    '1x1 Cup': ('approx', [('3062b', (0, 0, 0), 0)], [0], 'review Dec 22: rough match, 1x1 round brick with open stud'),
    'Apple': ('approx', [('3062b', (0, 0, 0), 0)], [0], 'review Dec 22: rough match, 1x1 round brick'),
    'Cheese Wheel': ('approx', [('3941', (0, 0, 0), 0)], [0], 'review Dec 22: rough match, 2x2 round brick'),
    '1x1 Slanted': ('approx', [('3005', (0, 0, 0), 0)], [0], 'review Dec 22: rough match, plain 1x1 brick (LEGO has no leaning brick)'),
    '1x2 Slanted': ('approx', [('3004', (0, 0, 0), 0)], [0], 'review Dec 22: rough match, plain 1x2 brick (grille only adds a pattern)'),
    '2x3F Wedge L': ('twin', [('43723a', (0, 0, 0), 0)], [0], 'review Dec 22: match, 2x3 wing'),
    '2x3F Wedge R': ('twin', [('43722a', (0, 0, 0), 0)], [0], 'review Dec 22: match, 2x3 wing'),
    '4x4F Arrow': ('twin', [('43719', (0, 0, 0), 0)], [0], 'review Dec 22: match, 4x4 wing with 2x2 cutout'),
    '3x4F Arrow': ('approx', [('90194', (0, 0, 0), 0)], [0], 'review Dec 22: rough match, 3x4 wing with 1x2 cutout'),
    '3x6F Wedge L': ('approx', [('54384', (0, 0, 0), 0)], [0], 'review Dec 22: match, 3x6 wing (LEGO part is 1 LDU narrower)'),
    '3x6F Wedge R': ('approx', [('54383', (0, 0, 0), 0)], [0], 'review Dec 22: match, 3x6 wing (LEGO part is 1 LDU narrower)'),
    '4x8 Wing L': ('approx', [('3933', (0, 0, 0), 0)], [0], 'review Dec 22: match, 4x8 wing (LEGO part is 1.3 LDU narrower)'),
    '4x8 Wing R': ('approx', [('3934', (0, 0, 0), 0)], [0], 'review Dec 22: match, 4x8 wing (LEGO part is 1.3 LDU narrower)'),
    '2x6 Curved Inverted': ('composite', [('42023', (20 * k, 0, 0), 0) for k in range(2)], [0], 'review Dec 22: two inverted curved 6x1 slopes side by side'),
    '2x2 Picture Frame': ('approx', [('3068b', (0, 0, 0), 0)], [1, 2, 3, 4], 'review Dec 22: vertical plate: plain 2x2 tile on its side (one plate shorter)'),
    '4x1 Fence Board': ('approx', [('2431', (0, 0, 0), 0)], [1, 2, 3, 4], 'review Dec 22: vertical plate: plain 1x4 tile on its side (half a plate shorter)'),
    '2x1 Topless Ramp x1': ('approx', [('3040b', (0, 0, 0), 0)], [0], 'review Dec 22: rough match, 45° 2x1 slope (LEGO slopes keep a studded top row)'),
    '2x1 Topless Ramp x1 Inverted': ('approx', [('3665b', (0, 0, 0), 0)], [0], 'review Dec 22: rough match, inverted 45° 2x1 slope'),
    '2x1 Topless Ramp x2': ('approx', [('3039', (0, 0, 0), 0)], [0], 'review Dec 22: rough match, 45° 2x2 slope (LEGO slopes keep a studded top row)'),
    '2x1 Topless Ramp x2 Inverted': ('approx', [('3660b', (0, 0, 0), 0)], [0], 'review Dec 22: rough match, inverted 45° 2x2 slope'),
}
# FIT rows whose LEGO part is a little smaller than the Blockland box (wings with clipped edges, tiles stood on edge):
# compared after stretching the part to the box, placed unstretched (centred, on the box floor)
LOOSE = {'3x6F Wedge L', '3x6F Wedge R', '4x8 Wing L', '4x8 Wing R', '3x4F Arrow', '2x2 Picture Frame', '4x1 Fence Board'}
_KEEP = []


def loose_compare(b_tris, t_tris, r):
    """compare_any for one tip r with the part stretched to the brick's box (each axis by at most a quarter)."""
    _, ha = shapes.centred(b_tris)
    Pt = shapes.orient(shapes.centred(t_tris)[0], r)
    _, hb = shapes.centred(Pt)
    best = None
    for tx, ty in ((ha[0], ha[1]), (ha[1], ha[0])):
        sc = (tx / hb[0], ty / hb[1], ha[2] / hb[2])
        if any(not 0.8 <= x <= 1.26 for x in sc):
            continue
        S = [tuple((v[0] * sc[0], v[1] * sc[1], v[2] * sc[2]) for v in t) for t in Pt]
        _KEEP.append(S)
        res = shapes.compare_any(b_tris, S, tips=[0])
        if res and (best is None or res[2] < best[2]):
            best = (res[0], r, res[2] + (0.02 if r else 0))
    return best



def fit_parts(B, items, tips, loose=False):
    """Best placement of a group of LDraw parts (LDraw-local offsets) for Blockland brick B: (spec, mismatch)."""
    comb = []
    centres = []
    from blsconv.mat import apply as ap, rz as rzq, mul as mm
    for part, off, yq in items:
        g = L.geometry(part + '.dat')
        Ry = {0: (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0), 1: (0, 0, 1, 0, 0, 1, 0, 0, -1, 0, 0, 0),
              2: (-1, 0, 0, 0, 0, 1, 0, 0, 0, 0, -1, 0), 3: (0, 0, -1, 0, 0, 1, 0, 0, 1, 0, 0, 0)}[yq]
        turned = [tuple(ap(Ry, v) for v in t) for t in g]
        lo, hi = shapes.bbox(turned)
        c0 = tuple((lo[k] + hi[k]) / 2 for k in range(3))
        # offsets place each part's body-box centre relative to the first part's body-box centre
        anchor = centres[0] if centres else c0
        shift = tuple(anchor[k] + off[k] - c0[k] for k in range(3))
        moved = [tuple(tuple(a + b for a, b in zip(v, shift)) for v in t) for t in turned]
        comb += moved
        centres.append(tuple(c0[k] + shift[k] for k in range(3)))
    T_ = shapes.ld_tris(comb)
    studs = any(info(p + '.dat') and info(p + '.dat')['studs'] for p, _, _ in items)
    best = None
    for r in tips:
        res = shapes.compare_any(B['tris'], T_, tips=[r])
        if res is None and loose:
            res = loose_compare(B['tris'], T_, r)
        if res is None:
            continue
        e = res[2] + (TIP_STUDS.get(r, 0) if studs else 0)
        if best is None or e < best[2]:
            best = (res[0], r, e, res[2])
    if best is None:
        return None, None
    q, r, _, e = best
    lo, hi = shapes.bbox(B['tris'])
    clo, chi = shapes.bbox(comb)
    cc = tuple((clo[k] + chi[k]) / 2 for k in range(3))
    osz = shapes.bbox(shapes.orient(shapes.centred(T_)[0], r))
    base = ((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2] + (osz[1][2] - osz[0][2]) / 2)
    R = mm(mm(rzq(q), shapes.TIPS[r]), MI)
    out = []
    for (part, off, yq), c in zip(items, centres):
        d = ap(R, tuple(c[k] - cc[k] for k in range(3)))
        out.append(spec(part + '.dat', (q - yq) % 4 if r == 0 else q, r, tuple(base[k] + d[k] for k in range(3))))
    return ';'.join(out), e


by_ui = {r[0]: i for i, r in enumerate(rows)}
for ui, (o, sp, note) in REVIEW.items():
    rows[by_ui[ui]] = (ui, o, sp, '', note)
for ui, (o, items, tips, note) in FIT.items():
    sp, e = fit_parts(bricks[ui], items, tips, ui in LOOSE)
    if sp is None:
        print('WARNING: review fit failed for', ui, file=sys.stderr)
        continue
    rows[by_ui[ui]] = (ui, o, sp, '%.3f' % e, note)
print('review rows', len(REVIEW) + len(FIT), file=sys.stderr)

# fill-box offset: a 'fill' brick whose geometry is smaller than its box is filled by its geometry box (not supported yet)

LEGO_ANGLES = (18, 33, 45, 65, 75)


GAP_CLASS = {'1x1 half-round': 'sub-stud', '72° Ramp Cone': 'facets',
             **{k: 'sub-stud' for k, v in REVIEW.items() if v[0] == 'drop' and ('too sharp' in v[2] or 'too small' in v[2] or 'small ramps pack' in v[2])}}     # set by hand where the name misleads the rules below


def gap_class(ui, outcome):
    """Why a Blockland brick has no exact LEGO twin, for rows that aren't twins:
      sub-stud      smaller than LEGO's grid (quarter/half-stud bricks): no part can stand in; a candidate for
                    reverse composites (several Blockland bricks -> one LEGO part)
      angle-none    a slope angle LEGO doesn't make in any size (under 15 or over 78 degrees): approximated by a
                    stack or a nearby angle at best
      angle-differs a slope angle LEGO makes close to (25 -> 33, 30 -> 33, 72 -> 75): approximate or composite
      facets        octagonal/faceted where LEGO is round, or the other way round: rough substitute
      shape         other shape differences (panels, wedges, adapters, prints)
      game          not a brick (spawns, music, water, zones)"""
    if outcome == 'twin':
        return ''
    if ui in GAP_CLASS:
        return GAP_CLASS[ui]
    B = bricks[ui]
    if NOT_SOLID.search(ui) or ui in ('Spawn Point', 'Vehicle Spawn', 'Music Brick', 'Checkpoint') or 'bot spawn' in OVERRIDE.get(ui, ('', '', ''))[2]:
        return 'game'
    lo, hi = shapes.bbox(B['tris'])
    if 'SmallBricks' in B['origin'] or min(hi[0] - lo[0], hi[1] - lo[1]) < 19 or hi[2] - lo[2] < 7.5:
        return 'sub-stud'
    m = re.search(r'(\d+(?:\.\d+)?)°', ui)
    if m:
        a = float(m.group(1))
        if a < 15 or a > 78:
            return 'angle-none'
        if min(abs(a - x) for x in LEGO_ANGLES) > 2:
            return 'angle-differs'
    if re.search(r'Octo|Round|Cone|Disc|Pole|Dome|Cylinder', ui, re.I):
        return 'facets'
    return 'shape'


with open(os.path.join(out, 'map.tsv'), 'w', encoding='utf-8') as f:
    f.write('uiName\toutcome\tparts\tmismatch\tnote\tgap\n')
    for r in rows:
        f.write('\t'.join(r) + '\t' + gap_class(r[0], r[1]) + '\n')
with open(os.path.join(out, 'bricks.tsv'), 'w', encoding='utf-8') as f:
    f.write('uiName\tdatablock\tsizeX\tsizeY\tsizeZ\tblb\tstuds\tsource\n')
    for ui in sorted(bricks):
        B = bricks[ui]
        f.write('%s\t%s\t%d\t%d\t%d\t%s\t%d\t%s\n' % (ui, B['db'], *B['size'], B['kind'], B['studs'], B['src']))
print(collections.Counter(r[1] for r in rows), file=sys.stderr)

# ------------------------------------------------------------------ LDraw -> Blockland (reverse)
SKIP_REV = re.compile(r'Treasure Chest|Teledoor|(Blockhead|Horse|Shark|Zombie) Hole|Poster 8x|Print|Spawn|Water|River|Rapids|Music|Checkpoint|Road|Cube|Base$|Zone')
bl_by_dims = collections.defaultdict(list)
for ui, B in bricks.items():
    if SKIP_REV.search(ui):
        continue
    lo, hi = shapes.bbox(B['tris'])
    bl_by_dims[tuple(sorted(round((hi[k] - lo[k]) * 2) / 2 for k in range(3)))].append(ui)


ROUND_BL = re.compile(r'Round|Octo|Disc|Cone|Pole|Dome|Cylinder', re.I)
ROUND_LD = re.compile(r'Round|Cylinder|Cone|Dish|Dome')


def up_class(r):
    return 'up' if r == 0 else 'down' if r == 5 else 'side'


# bricks that ship with each target version, for ldraw-reverse-stock.tsv
stock = {}
if os.path.exists(os.path.join(out, 'stock-bricks.tsv')):
    with open(os.path.join(out, 'stock-bricks.tsv'), encoding='utf-8') as f:
        targets = f.readline().rstrip('\n').split('\t')[1:]
        for l in f:
            v = l.rstrip('\n').split('\t')
            stock[v[0]] = {t for t, x in zip(targets, v[1:]) if x == '1'}
reverse_stock = []
reverse = []
for dims, plist in sorted(by_dims.items()):
    uis = bl_by_dims.get(dims)
    if not uis:
        continue
    for p in plist:
        i = info(p)
        best = {}; best_ext = {}; best_stock = {}
        for ui in uis:
            B = bricks[ui]
            res = shapes.compare_any(B['tris'], i['tris'])
            if res is None:
                continue
            q, r, e = res
            if r == 0 and i['studs'] != B['studs']:
                e += 0.05
            e += 0.001 * ('F ' in ui or ' Print' in ui)          # prefer plain names on ties
            # round for round: at a quarter-stud grid a 1x1 cone or round brick is hard to tell from a square one
            e += 0.05 * (bool(ROUND_BL.search(ui)) != bool(ROUND_LD.search(titles.get(p, ''))))
            e += 0.003 * (B['origin'] != 'v19') + 0.01 * ('SmallBricks' in B['origin'])   # then stock bricks
            if PREFER.get(ui) == p[:-4] and r == 0:
                e = max(0.0, e - 0.06)
            c = up_class(r)
            for tgt, k in [(best_ext if B.get('ext') else best, c)] + [(best_stock, (t, c)) for t in stock.get(ui, ())]:
                if k not in tgt or e < tgt[k][0]:
                    lo, hi = shapes.bbox(B['tris'])
                    osz = oriented_size(p, r)
                    tgt[k] = (e, ui, q, r, ((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2] + osz[2] / 2))
        for c, x in best_ext.items():            # an extension brick only where no baseline brick is close enough
            if c not in best or best[c][0] >= APPROX:
                best[c] = x
        for c, (e, ui, q, r, off) in best.items():
            if e < APPROX:
                reverse.append((p[:-4], c, ui, 'twin' if e < TWIN else 'approx', q, r, off, e))
        for (t, c), (e, ui, q, r, off) in sorted(best_stock.items()):
            if e < APPROX and not (c in best and best[c][0] < APPROX and t in stock.get(best[c][1], ())):
                reverse_stock.append((t, p[:-4], c, ui, 'twin' if e < TWIN else 'approx', q, r, off, e))
with open(os.path.join(out, 'ldraw-reverse.tsv'), 'w', encoding='utf-8') as f:
    f.write('part\tway\tbrick\toutcome\tq\tr\tdx\tdy\tdz\tmismatch\n')
    for p, c, ui, o, q, r, off, e in reverse:
        f.write('%s\t%s\t%s\t%s\t%d\t%d\t%g\t%g\t%g\t%.3f\n' % (p, c, ui, o, q, r, round(off[0], 3), round(off[1], 3), round(off[2], 3), e))
if stock:
    with open(os.path.join(out, 'ldraw-reverse-stock.tsv'), 'w', encoding='utf-8') as f:
        f.write('target\tpart\tway\tbrick\toutcome\tq\tr\tdx\tdy\tdz\tmismatch\n')
        for t, p, c, ui, o, q, r, off, e in sorted(reverse_stock, key=lambda x: x[:3]):
            f.write('%s\t%s\t%s\t%s\t%s\t%d\t%d\t%g\t%g\t%g\t%.3f\n' % (t, p, c, ui, o, q, r, round(off[0], 3), round(off[1], 3), round(off[2], 3), e))
print('reverse entries', len(reverse), 'parts', len({x[0] for x in reverse}), file=sys.stderr)

# ------------------------------------------------------------------ parts and colours
used = {x[0] + '.dat' for x in reverse} | {x[1] + '.dat' for x in reverse_stock} | set(cuboid_part.values())
for r in rows:
    for s1 in filter(None, r[2].split(';')):
        used.add(s1.split('@')[0] + '.dat')
for p in titles:
    if cuboid_class(p):
        used.add(p)
# LDraw -> BLS only: parts that have no Blockland twin but are close enough to a box to stand in for one.
# Every flat baseplate (roads, driveways, any printed one via resolve(): 4478p01 -> 4478) becomes one plate of
# its footprint, tops aligned; containers and cupboards become a filled box, so what stands on them doesn't float.
STAND_IN = re.compile(r'^(Baseplate|Container (Bookcase|Drawers?|Cupboard)|Homemaker (Cupboard|Bookcase|Drawer)) ')


def stand_in_class(p):
    t = titles.get(p) or ''
    if not STAND_IN.match(t) or re.search(r'Door|Raised|Ramp|Canyon|Crater|Island|Hill|Mountain|Pit|Moon', t):
        return None
    i = info(p)
    if not i:
        return None
    sx, sy, sz = i['size']
    a, b = sorted((sx / 20, sy / 20))
    if abs(a - round(a)) > 0.03 or abs(b - round(b)) > 0.03 or min(a, b) < 1:
        return None
    if t.startswith('Baseplate'):
        return ('baseplate', round(a), round(b), 0) if sz < 8.5 else None
    h = sz / 8
    return ('box', round(a), round(b), round(h)) if abs(h - round(h)) < 0.05 else None


stand_in = {}
for p in titles:
    if p not in used and not cuboid_class(p):
        k = stand_in_class(p)
        if k:
            stand_in[p] = k
used |= set(stand_in)
print('stand-in parts', len(stand_in), file=sys.stderr)
with open(os.path.join(out, 'ldraw-parts.tsv'), 'w', encoding='utf-8') as f:
    f.write('part\ttitle\tcx\tcy\tcz\tsx\tsy\tsz\tcuboid\n')
    for p in sorted(used):
        i = info(p)
        k = cuboid_class(p) or stand_in.get(p)
        f.write('%s\t%s\t%g\t%g\t%g\t%g\t%g\t%g\t%s\n' % (p[:-4], titles.get(p, L.title(p)), *(round(v, 3) for v in i['centre']),
                                                       *(round(v, 3) for v in i['size']), '%s %dx%dx%d' % k if k else ''))
pickle.dump(pool, open(cache_path, 'wb'))
C = ldraw.Colours(L.read('LDConfig.ldr'))
with open(os.path.join(out, 'ldraw-colours.tsv'), 'w', encoding='utf-8') as f:
    f.write('code\tname\trgb\talpha\tflags\n')
    for code in sorted(C.by_code):
        c = C.by_code[code]
        f.write('%d\t%s\t%02X%02X%02X\t%d\t%s\n' % (code, c['name'], *c['rgb'], c['alpha'], ' '.join(c['flags'])))
