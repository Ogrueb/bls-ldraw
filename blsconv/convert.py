# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Ogrueb
"""BLS <-> LDraw conversion.

Frames: Blockland world (x, y, z up; 1 unit = 2 studs). LDraw (X, Y down, Z; LDU). LD = M * BL * 40 with
M: (x, y, z) -> (x, -z, y). A mapping row places each LDraw part's body-box centre at an offset from the
Blockland brick's box centre, in the brick's own frame, turned q quarter turns; the brick frame is turned by
its angle ID about +z.
"""
import collections, math, os
from array import array
from . import bls, ldraw, fill, legal
from .mat import mul, apply, rz, M, MI
from .tables import Tables, L_BRICKS
from .shapes import TIPS

STUD, PLATE = 20.0, 8.0          # LDU


class Report:
    def __init__(self):
        self.count = collections.Counter()
        self.items = collections.defaultdict(collections.Counter)
        self.sections = []          # extra blocks of text lines (the buildability check)
        self.summary = {}

    def add(self, outcome, what, n=1):
        self.count[outcome] += n
        self.items[outcome][what] += n

    def text(self, title):
        lines = [title, '']
        extra = lambda k: k.startswith(('note-', 'bricks-from-', 'parts-from-')) or k in ('snapped', 'off-grid')
        total = sum(n for k, n in self.count.items() if not extra(k))
        for k in sorted(self.count, key=lambda k: (extra(k), k)):
            if extra(k):
                lines.append('%-12s %8d' % (k, self.count[k]))
            else:
                lines.append('%-12s %8d  %5.1f%%' % (k, self.count[k], 100 * self.count[k] / max(total, 1)))
        for k in sorted(self.items):
            if k in ('twin',):
                continue
            lines.append('')
            lines.append('[%s]' % k)
            for what, n in self.items[k].most_common():
                lines.append('  %6d  %s' % (n, what))
        for sec in self.sections:
            lines.append('')
            lines += sec
        return '\n'.join(lines) + '\n'


def _lab(c):
    """sRGB (0..1) -> CIE L*a*b* (D65)."""
    def lin(u):
        return u / 12.92 if u <= 0.04045 else ((u + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(v) for v in c[:3])
    x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883

    def f(t):
        return t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116
    fx, fy, fz = f(x), f(y), f(z)
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


_LAB = {}


def _rgb_dist(a, b):
    """CIE94 colour difference (squared). A plain RGB distance lets neutral greys land on tinted colours
    (mid grey 7F7F7F was nearer Sand Green than Dark Bluish Grey); CIE94 weighs hue and chroma like the eye."""
    ka, kb = tuple(a[:3]), tuple(b[:3])
    la = _LAB.get(ka) or _LAB.setdefault(ka, _lab(ka))
    lb = _LAB.get(kb) or _LAB.setdefault(kb, _lab(kb))
    dl = la[0] - lb[0]
    c1 = (la[1] ** 2 + la[2] ** 2) ** 0.5
    c2 = (lb[1] ** 2 + lb[2] ** 2) ** 0.5
    dc = c1 - c2
    dh2 = max(0.0, (la[1] - lb[1]) ** 2 + (la[2] - lb[2]) ** 2 - dc ** 2)
    return dl ** 2 + (dc / (1 + 0.045 * c1)) ** 2 + dh2 / (1 + 0.015 * c1) ** 2


# ------------------------------------------------------------------ BLS -> LDraw

# Everyday LEGO colours (LDraw codes) that BLS -> LDraw picks from; rare ones (Fabuland Red, IR lens, inks)
# are left out so that a Blockland colour lands on a colour a builder can actually get.
COMMON = {0, 1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 17, 18, 19, 20, 22, 25, 26, 27, 28, 29, 30, 31, 68, 69,
          70, 71, 72, 73, 74, 77, 78, 84, 85, 86, 92, 110, 112, 115, 118, 120, 125, 151, 191, 212, 216, 226, 232, 272,
          288, 308, 320, 321, 322, 323, 326, 330, 335, 351, 353, 366, 373, 378, 379, 450, 462, 484, 503,
          33, 34, 35, 36, 37, 38, 40, 41, 42, 43, 44, 45, 46, 47, 52, 54, 57, 182, 231, 234, 285, 293}


class MissingTable(Exception):
    """An optional data table that an option needs is not there."""


class ToLDraw:
    def __init__(self, T=None, keep_hidden=False, cubes='shell', direct_colours=False, ldd=False, gaps='auto', legal='report'):
        """gaps: what a brick with no LEGO part becomes: 'auto' = a plain box stand-in where another brick reaches the
        ground only through it and a hole elsewhere, 'hole' = always a hole, 'fill' = always a box.
        legal: 'report' adds the buildability check to the report, 'off' skips it.
        ldd: write only part names that LDD's ldraw.xml knows (data/ldd-names.tsv): renamed where an identical
        part has a name LDD knows, plain boxes it doesn't know are filled with ones it does."""
        self.T = T or Tables()
        self.keep_hidden = keep_hidden
        self.gaps = gaps
        self.legal = legal
        self.cubes = cubes
        self.direct = direct_colours
        if ldd and not self.T.ldd_names:
            raise MissingTable('--ldd needs data/ldd-names.tsv, which is not shipped: build it from your own copy of '
                               'ldraw.xml with tools/build_ldd_names.py (see README)')
        self.ldd = self.T.ldd_names if ldd else None
        self._col = {}
        pieces = {}
        for (kind, a, b, h), p in sorted(self.T.ld_cuboids_all.items()):
            if kind in ('brick', 'plate') and h in (1, 3):
                for part in p:
                    if self.ldd is None or self.ldd.get(part):
                        pieces.setdefault((a, b, h), part)
                        break
        self.fill_pieces = pieces

    def colour(self, rgba, fx=0):
        key = (tuple(round(v, 4) for v in rgba), fx)
        if key in self._col:
            return self._col[key]
        r, g, b, a = rgba
        if self.direct and a >= 0.95:
            code = 0x2000000 | (round(r * 255) << 16) | (round(g * 255) << 8) | round(b * 255)
        else:
            want_t = a < 0.95
            want = {1: 'PEARLESCENT', 2: 'CHROME'}.get(fx)
            best = None
            for c, i in self.T.colours.items():
                if c in (16, 24) or c >= 10000 or (i['alpha'] < 1) != want_t:
                    continue
                if want:
                    if want not in i['flags']:
                        continue
                elif i['flags'] or c not in COMMON:
                    continue
                d = _rgb_dist((r, g, b), i['rgb'])
                if best is None or d < best[0]:
                    best = (d, c)
            code = best[1] if best else 71
        self._col[key] = code
        return code

    def place(self, part, centre_bl_ldu, q_total, r=0):
        """Matrix for a part whose body-box centre is at centre_bl_ldu (Blockland axes, LDU), tipped r, turned q_total."""
        P = legal.Parts(self.T)
        P.add(0, 0, P.kind_of(part, q_total, r), *centre_bl_ldu)
        return P[0][1]

    def addon_sizes(self, save, rep):
        """Box sizes for names the tables get wrong or don't know, from the brick add-on index (data/addon-bricks.tsv,
        every brick in the 624 archived add-ons). An add-on counts as used by the save when the save has a brick
        name that only that add-on defines. Then:
          * a name the tables know, but that an add-on used by this save defines as a box of another size, while
            the add-on the tables took it from shows no sign of use, takes that add-on's box;
          * a name the tables don't know that is a plain box (.blb type BRICK) in the add-ons that define it (or
            in the used ones among them, when they disagree) is filled as that box.
        Returns {folded name: (size, add-on)}."""
        A = self.T.addon_bricks
        if not A:
            return {}
        names = {b.name.replace('\u00c2\u00b0', '\u00b0').strip().casefold() for b in save.bricks}
        used = set()
        for n in names:
            defs = {a for a, _, _ in A.get(n, ())}
            if len(defs) == 1:
                used |= defs
        res = {}
        for n in names:
            defs = A.get(n)
            if not defs:
                continue
            known = self.T.brick_name(n)
            if known is not None:
                src = self.T.bricks.get(known, {}).get('source', '').split('/')[0]
                if src.startswith(('base', 'v19')) or src in used:
                    continue
                mine = self.T.bricks[known]['size']
                alt = {(tuple(sz), a) for a, sz, kind in defs if a in used and a != src and kind == 'BRICK'
                       and (sorted(sz[:2]), sz[2]) != (sorted(mine[:2]), mine[2])}
                if len({sz for sz, _ in alt}) == 1:
                    sz, a = sorted(alt)[0]
                    res[n] = (sz, a)
                    rep.add('note-addon-size', '%s: %s used by this save makes it %dx%dx%d (tables: %dx%dx%d from %s)'
                            % (known, a, *sz, *mine, src))
                continue
            pick = [d for d in defs if d[0] in used] or defs
            if all(kind == 'BRICK' for _, _, kind in pick) and len({tuple(sz) for _, sz, _ in pick}) == 1:
                res[n] = (tuple(pick[0][1]), pick[0][0])
        return res

    def convert(self, save, report=None):
        """Returns (parts, report); parts is a sequence of (colour, matrix12, part name), see legal.Parts."""
        rep = report or Report()
        extra = self.addon_sizes(save, rep)
        # first pass: what each brick is, its box, and whether the tables drop it. All that depends only on the
        # brick's name is worked out once per name.
        NO_BODY = ('water', 'river', 'rapids', 'zone')
        KEPT, STAND_IN, DROP, HIDDEN, UNKNOWN = legal.KEPT, legal.STAND_IN, legal.DROP, legal.HIDDEN, legal.UNKNOWN
        kinds = {}
        plan = []; states = []; boxes = legal.Boxes()
        n = len(save.bricks)
        for b in save.bricks:
            k = kinds.get(b.name)
            if k is None:
                name = self.T.brick_name(b.name)
                row = self.T.map.get(name)
                folded = b.name.replace('\u00c2\u00b0', '\u00b0').strip().casefold()
                size = self.T.bricks[name]['size'] if row is not None and name in self.T.bricks else None
                addon = None
                if folded in extra:
                    size, addon = extra[folded]
                    row = dict(outcome='fill', parts=[])
                state = UNKNOWN if row is None else DROP if row['outcome'] == 'drop' else KEPT
                k = kinds[b.name] = (name, row, size, addon, state, len(kinds))
            plan.append(k)
            size = k[2]
            states.append(HIDDEN if not b.rendering and not self.keep_hidden else k[4])
            box = None
            if size is not None:
                sx, sy, sz = size
                if b.angle % 2:
                    sx, sy = sy, sx
                x, y, z = b.pos
                x = round(x * 40); y = round(y * 40); z = round(z * 40)
                box = (x - sx * 10, x + sx * 10, y - sy * 10, y + sy * 10, z - sz * 4, z + sz * 4)
            boxes.append(box)
        ground = bytearray(1 if b.baseplate else 0 for b in save.bricks)
        edges = legal.contacts(boxes) if (self.legal != 'off' or self.gaps == 'auto') else ((), ())
        body = {k: not any(w in k.lower() for w in NO_BODY) for k in kinds}
        can_stand = bytearray(1 if s is DROP and h and body[b.name] else 0 for s, h, b in zip(states, boxes.has, save.bricks))
        if self.gaps == 'fill':
            stand = [i for i in range(n) if can_stand[i]]
        elif self.gaps == 'auto':
            kept = bytearray(1 if s is KEPT else 0 for s in states)
            roots = bytearray(1 if g and h else 0 for g, h in zip(ground, boxes.has))
            stand = legal.load_bearing(n, edges, roots, can_stand, kept)
        else:
            stand = ()
        for i in stand:
            states[i] = STAND_IN
        # second pass: write the parts. A recipe (which parts at which offsets) is worked out once per brick name,
        # way round and outcome.
        out = legal.Parts(self.T)
        recipes = {}
        colours = {}
        for bi, b in enumerate(save.bricks):
            state = states[bi]
            if state is HIDDEN:
                rep.add('hidden', b.name); continue
            name, row, size, addon, _, num = plan[bi]
            if addon is not None and name is None:
                rep.add('note-addon-box', '%s (%s, %dx%dx%d)' % (b.name, addon, *size))
            if state is UNKNOWN:
                rep.add('unknown', b.name); continue
            if state is DROP:
                rep.add('drop', b.name); continue
            key = (num, b.angle, state is STAND_IN)
            got = recipes.get(key)
            if got is None:
                got = recipes[key] = self._recipe(name, row, size, b.angle, state is STAND_IN, out)
            o, pieces, note = got
            if note:
                rep.add('note-ldd-fill', note)
            col = colours.get((b.color, b.color_fx))
            if col is None:
                col = colours[b.color, b.color_fx] = self.colour(
                    save.colors[b.color] if b.color < len(save.colors) else (0.5, 0.5, 0.5, 1), b.color_fx)
            x, y, z = b.pos
            x *= 40; y *= 40; z *= 40
            for k, dx, dy, dz in pieces:
                out.add(bi, col, k, x + dx, y + dy, z + dz)
            rep.add(o, b.name)
            if o in ('fill', 'shell', 'stand-in'):
                rep.add('parts-from-' + o, b.name, len(pieces))
        if self.legal != 'off':
            rep.summary, sec = legal.check(self.T, [b.name for b in save.bricks], [b.pos for b in save.bricks], boxes,
                                           states, ground, out, edges)
            rep.sections.append(sec)
        if self.ldd is not None:
            used = collections.Counter(out.kind)
            for k, (part, _, _) in enumerate(out.kinds):
                new = self.ldd.get(part)
                if not new and used[k]:
                    rep.add('note-ldd-unknown', '%s (%s)' % (part, self.T.parts.get(part, {}).get('title', '')), used[k])
                out.names[k] = new or part
        return out, rep

    def _recipe(self, name, row, size, angle, stand_in, out):
        """How a brick is written: (outcome, [(kind in out, dx, dy, dz from the brick's centre in LDU)], note or None)"""
        o = 'stand-in' if stand_in else row['outcome']
        note = None
        if self.ldd is not None and o == 'twin' and len(row['parts']) == 1 and not self.ldd.get(row['parts'][0][0]) \
                and self.T.parts[row['parts'][0][0]]['cuboid'] and self.T.parts[row['parts'][0][0]]['cuboid'][0] != 'baseplate':
            o = 'fill'
            note = '%s: %s not in LDD, filled' % (name, row['parts'][0][0])
        res = []
        if o in ('fill', 'shell', 'stand-in'):
            sx, sy, sz = size
            if angle % 2:
                sx, sy = sy, sx
            for x0, y0, z0, fx, fy, h, part in fill.fill_box(sx, sy, sz, self.fill_pieces, shell=(o == 'shell' and self.cubes == 'shell')):
                q = 0 if abs(self.T.parts[part]['size'][0] - fx * STUD) < 0.5 else 1
                res.append((out.kind_of(part, q, 0), (x0 + fx / 2 - sx / 2) * STUD, (y0 + fy / 2 - sy / 2) * STUD,
                            (z0 + h / 2 - sz / 2) * PLATE))
            return o, res, note
        # Blockland angle IDs turn clockwise seen from above (angle 1 takes +y to +x); rz() is counter-clockwise
        Rb = rz(-angle)
        for part, off, q, r in row['parts']:
            res.append((out.kind_of(part, -angle + q, r),) + apply(Rb, off))
        return o, res, note


def recentre(parts):
    """Shift converted parts so the lowest one sits on Y=0 and the footprint is centred on the stud grid."""
    if not len(parts):
        return parts
    lo = [math.inf] * 3; hi = [-math.inf] * 3
    for _, _, *p in parts.origins():
        for k in range(3):
            if p[k] < lo[k]: lo[k] = p[k]
            if p[k] > hi[k]: hi[k] = p[k]
    parts.shift = (-round((lo[0] + hi[0]) / 2 / STUD) * STUD, -round(hi[1] / PLATE) * PLATE,
                   -round((lo[2] + hi[2]) / 2 / STUD) * STUD)
    return parts


def bls_to_ldr(path_in, path_out, **kw):
    s = bls.read(path_in, keep_raw=False)
    conv = ToLDraw(**{k: v for k, v in kw.items() if k in ('keep_hidden', 'cubes', 'direct_colours', 'ldd', 'gaps', 'legal')})
    parts, rep = conv.convert(s)
    if kw.get('recentre', True):
        recentre(parts)
    title = os.path.splitext(os.path.basename(path_in))[0]
    ldraw.write_parts(path_out, title, parts, ['0 // Converted from Blockland save %s by blsconv' % os.path.basename(path_in)])
    return rep, len(parts)


# ------------------------------------------------------------------ LDraw -> BLS

def _axis_rot(R, tol=1e-3):
    """Return R rounded to an axis-aligned rotation matrix (9-tuple) or None."""
    r = []
    for v in (R[0], R[1], R[2], R[4], R[5], R[6], R[8], R[9], R[10]):
        k = round(v)
        if abs(v - k) > tol or k not in (-1, 0, 1):
            return None
        r.append(k)
    det = (r[0] * (r[4] * r[8] - r[5] * r[7]) - r[1] * (r[3] * r[8] - r[5] * r[6]) + r[2] * (r[3] * r[7] - r[4] * r[6]))
    return tuple(r) if det == 1 else None


class ToBLS:
    def __init__(self, T=None, palette='model', lib=None, fill_unknown=False, vanilla=False, target=None):
        self.T = T or Tables(vanilla=vanilla, target=target)
        self.palette_mode = palette
        self.lib = lib
        self.fill_unknown = fill_unknown
        # fallback reverse index from single-part rows of the forward map (overrides such as fences)
        rank = {'twin': 0, 'approx': 1}
        rev = {}
        for ui, row in self.T.map.items():
            if row['outcome'] not in rank or len(row['parts']) != 1 or ui not in self.T.bricks:
                continue
            part, off, q, r = row['parts'][0]
            key = (rank[row['outcome']], 'Print' in ui, float(row['mismatch'] or 0), len(ui), ui)
            if part not in rev or key < rev[part][0]:
                rev[part] = (key, {'up' if r == 0 else 'down' if r == 5 else 'side': (ui, off, q, r, row['outcome'], 0)})
        self.rev = {p: v[1] for p, v in rev.items()}
        # a LEGO part that is the exact twin of a stock Blockland brick goes back to that brick, whatever look-alike
        # add-on brick the shape search found closer (3062b -> 1x1 Round, not an add-on half-round)
        self.stock_twin = {}
        for ui, row in sorted(self.T.map.items(), key=lambda kv: (len(kv[0]), kv[0])):
            b = self.T.bricks.get(ui)
            if row['outcome'] != 'twin' or len(row['parts']) != 1 or not b or 'Print' in ui:
                continue
            if not b['source'].startswith(('base/', 'v19 ')):
                continue
            part, off, q, r = row['parts'][0]
            way = 'up' if r == 0 else 'down' if r == 5 else None
            if way:
                self.stock_twin.setdefault((part, way), (ui, off, q, r, 'twin', 0))
        self.fill_pieces = {k: v[0] for k, v in self.T.bl_cuboids.items()}

    def _part_box(self, part):
        if part in self.T.parts:
            i = self.T.parts[part]
            return i['centre'], i['size']
        if self.lib is not None:
            from . import shapes
            tris = self.lib.geometry(part + '.dat')
            if tris:
                lo, hi = shapes.bbox(tris)
                return tuple((lo[k] + hi[k]) / 2 for k in range(3)), (hi[0] - lo[0], hi[2] - lo[2], hi[1] - lo[1])
        return None

    @staticmethod
    def straighten(parts, rep=None):
        """If most parts share a yaw that isn't a multiple of 90 degrees (a model built or saved at an angle),
        turn the whole model about the vertical so that they line up with the grid."""
        votes = collections.Counter()
        for (m0, m2, m5), n in collections.Counter((m[0], m[2], m[5]) for _, m, _ in parts).items():
            if abs(m5 - 1) < 1e-3 or abs(m5 + 1) < 1e-3:              # LD Y axis kept vertical
                a = math.degrees(math.atan2(m2, m0)) % 90
                votes[round(a * 2) / 2 % 90] += n
        if not votes:
            return parts
        a, n = votes.most_common(1)[0]
        if a == 0 or n < 0.5 * len(parts):
            return parts
        t = math.radians(-a)
        c, s_ = math.cos(t), math.sin(t)
        Ry = (c, 0, s_, 0, 0, 1, 0, 0, -s_, 0, c, 0)
        if rep is not None:
            rep.add('note-straightened', 'model turned by %g degrees to line up with the stud grid' % -a)
        return [(col, mul(Ry, m), name) for col, m, name in parts]

    def convert(self, parts, report=None):
        """parts: [(colour, matrix12, name)] flattened LDraw. Returns ([(uiName, pos_bl, angle, colourcode)], report)."""
        rep = report or Report()
        out = []
        parts = self.straighten(parts, rep)
        # what a part becomes depends only on its name and rotation: worked out once for each pair
        known = {}
        for col, m, name in parts:
            key = (name, m[0], m[1], m[2], m[4], m[5], m[6], m[8], m[9], m[10])
            got = known.get(key)
            if got is None:
                got = known[key] = self._recipe(name, m[:3] + (0,) + m[4:7] + (0,) + m[8:11] + (0,))
            for what in got[0]:
                rep.add(*what)
            x, y, z = m[3], m[11], -m[7]                       # the part's origin, Blockland axes, LDU
            for ui, dx, dy, dz, a in got[1]:
                out.append((ui, ((x + dx) / 40, (y + dy) / 40, (z + dz) / 40), a, col))
        return out, rep

    def _recipe(self, name, m):
        """What an LDraw part at rotation m becomes: ([report entries], [(uiName, dx, dy, dz, angle)]), the offsets
        from the part's origin in LDU, Blockland axes."""
        raw = name.lower().replace('\\', '/').split('/')[-1]
        part = self.T.resolve(name) or (raw[:-4] if raw.endswith('.dat') else raw)
        R = _axis_rot(m)
        if R is None:
            return [('drop-tilted', part, 1)], ()
        Rm = (R[0], R[1], R[2], 0, R[3], R[4], R[5], 0, R[6], R[7], R[8], 0)
        Q = mul(mul(MI, Rm), M)                        # part rotation in Blockland axes
        yaw = None
        if Q[10] == 1:
            yaw = {(1, 0): 0, (0, 1): 1, (-1, 0): 2, (0, -1): 3}[(round(Q[0]), round(Q[4]))]
        box = self._part_box(part)
        if box is None:
            return [('unknown', part, 1)], ()
        c_loc, size = box
        c = apply(m, c_loc)
        centre = (c[0], c[2], -c[1])                   # body centre from the part's origin, Blockland axes, LDU
        way = 'up' if Q[10] == 1 else 'down' if Q[10] == -1 else 'side'
        pr = self.T.parts.get(part)
        hit = self.stock_twin.get((part, way)) or (pr['rev'] if pr and pr['rev'] else {}).get(way) or self.rev.get(part, {}).get(way)
        if hit and hit[4] != 'twin' and way != 'up' and pr:
            # an upside-down or sideways plain box (tile, plate, brick) is still that box: fill it rather than
            # take a look-alike; an upside-down round brick is still a round brick
            if pr['cuboid'] and pr['cuboid'][0] != 'baseplate':
                hit = None
            elif way == 'down' and 'Round' in pr['title'] and (pr['rev'] or {}).get('up', (0,) * 5)[4] == 'twin':
                ui, off, q, r, outcome, e = pr['rev']['up']
                hit = (ui, (off[0], off[1], -off[2]), q, 5, 'approx', e)
        if hit:
            ui, off, q, r, outcome, _ = hit
            # Q = Rz(a + q) * TIP(r)  ->  Rz(a + q) = Q * TIP(r)^T
            Tr = TIPS[r]
            TrT = (Tr[0], Tr[4], Tr[8], 0, Tr[1], Tr[5], Tr[9], 0, Tr[2], Tr[6], Tr[10], 0)
            Y = mul(Q, TrT)
            if abs(Y[10] - 1) < 1e-6:
                t = {(1, 0): 0, (0, 1): 1, (-1, 0): 2, (0, -1): 3}[(round(Y[0]), round(Y[4]))]
                a = (t - q) % 4
                d = apply(rz(a), off)
                # Blockland angle IDs turn clockwise
                if ui not in self.T.bricks:             # a corner brick the target version doesn't have
                    return ([('composite', '%s -> %s' % (part, ' + '.join(x[0] for x in L_BRICKS[ui])), 1),
                             ('bricks-from-composite', part, 2)],
                            [(n, centre[0] - d[0] + e[0] * 40, centre[1] - d[1] + e[1] * 40, centre[2] - d[2], b)
                             for n, e, b, _ in split_corner(ui, (0, 0, 0), (-a) % 4, 0)])
                return ([(outcome, '%s -> %s' % (part, ui) if outcome != 'twin' else part, 1)],
                        [(ui, centre[0] - d[0], centre[1] - d[1], centre[2] - d[2], (-a) % 4)])
        cub = self.T.parts.get(part, {}).get('cuboid')
        if cub or (self.fill_unknown and box):
            # box in Blockland axes
            sz_bl = (size[0], size[1], size[2])                 # brick-frame size (x, LD z, LD -y)
            ext = [abs(Q[0]) * sz_bl[0] + abs(Q[1]) * sz_bl[1] + abs(Q[2]) * sz_bl[2],
                   abs(Q[4]) * sz_bl[0] + abs(Q[5]) * sz_bl[1] + abs(Q[6]) * sz_bl[2],
                   abs(Q[8]) * sz_bl[0] + abs(Q[9]) * sz_bl[1] + abs(Q[10]) * sz_bl[2]]
            if cub and cub[0] == 'baseplate':      # thin LEGO baseplate -> one plate, tops aligned
                if Q[10] != 1:
                    return [('drop-sideways', part, 1)], ()
                ext[2] = PLATE
                centre = (centre[0], centre[1], centre[2] + sz_bl[2] / 2 - PLATE / 2)
            W, L, H = ext[0] / STUD, ext[1] / STUD, ext[2] / PLATE
            if any(abs(v - round(v)) > 0.05 for v in (W, L, H)) or min(round(W), round(L), round(H)) < 1:
                return [('drop-shape', part, 1)], ()
            W, L, H = round(W), round(L), round(H)
            pcs = fill.fill_box(W, L, H, self.fill_pieces)
            res = []
            for x0, y0, z0, fx, fy, h, ui in pcs:
                sx = self.T.bricks[ui]['size'][0]
                a = 0 if sx == fx else 1
                res.append((ui, centre[0] + (x0 + fx / 2 - W / 2) * STUD, centre[1] + (y0 + fy / 2 - L / 2) * STUD,
                            centre[2] + (z0 + h / 2 - H / 2) * PLATE, (-a) % 4))
            return [('composite', '%s (%dx%dx%d plates) -> %d bricks' % (part, W, L, H, len(pcs)), 1),
                    ('bricks-from-composite', part, len(pcs))], res
        return [('drop-no-match' if yaw is not None else 'drop-sideways', part, 1)], ()

    def palette(self, codes_count):
        """Build the save's 64-colour table from LDraw colour codes used, and map code -> index."""
        T = self.T

        def rgba(code):
            if code in T.colours:
                i = T.colours[code]
                return i['rgb'] + (i['alpha'],)
            if 0x2000000 <= code <= 0x2FFFFFF:
                return ((code >> 16 & 255) / 255, (code >> 8 & 255) / 255, (code & 255) / 255, 1.0)
            return (0.5, 0.5, 0.5, 1.0)

        if self.palette_mode == 'v19':
            pal = list(T.v19_palette)
            idx = {}
            for code in codes_count:
                c = rgba(code)
                cand = [(i, p) for i, p in enumerate(pal) if (p[3] < 0.95) == (c[3] < 0.95) and p[3] > 0] or list(enumerate(pal))
                idx[code] = min(cand, key=lambda ip: _rgb_dist(c, ip[1]))[0]
            return pal, idx
        groups = [[code] for code, _ in codes_count.most_common()]
        cols = {code: rgba(code) for code in codes_count}
        while len(groups) > 64:            # merge the closest pair, keeping the more used colour
            best = None
            for i in range(len(groups)):
                for j in range(i + 1, len(groups)):
                    a, b = cols[groups[i][0]], cols[groups[j][0]]
                    if (a[3] < 0.95) != (b[3] < 0.95):
                        continue
                    d = _rgb_dist(a, b)
                    if best is None or d < best[0]:
                        best = (d, i, j)
            _, i, j = best
            groups[i] += groups.pop(j)
        pal = [cols[g[0]] for g in groups]
        idx = {code: n for n, g in enumerate(groups) for code in g}
        return pal, idx


def split_corner(ui, p, a, c):
    """An L-shaped brick as its two plain bricks: [(uiName, position, angle, colour)]."""
    out = []
    for name, dx, dy, turn in L_BRICKS[ui]:
        d = apply(rz(-a), (dx, dy, 0))
        out.append((name, (round(p[0] + d[0], 4) + 0.0, round(p[1] + d[1], 4) + 0.0, p[2]), (a + turn) % 4, c))
    return out


def snap_to_grid(ui, p, a, size):
    """Nearest on-grid position for a brick: its box corner on the half-unit (stud) grid in x and y and the
    0.2 (plate) grid in z. Returns the snapped position."""
    sx, sy, sz = size
    if a % 2:
        sx, sy = sy, sx
    half = (sx / 4, sy / 4, sz / 10)
    step = (0.5, 0.5, 0.2)
    out = []
    for k in range(3):
        v = (p[k] - half[k]) / step[k]
        # exact ties (half a stud or half a plate off) all go the same way, so a group of bricks that share an
        # offset (a car body on wheels, a jumper-mounted panel) moves together; up in z so it never sinks into
        # what is below it
        n = math.floor(v + 0.5 + 1e-6) if k == 2 else math.ceil(v - 0.5 - 1e-6)
        out.append(round(n * step[k] + half[k], 4) + 0.0)
    return tuple(out)


def _overlaps(bricks, T):
    """Pairs of bricks whose boxes overlap (by more than a hair), sorted."""
    boxes = array('d')
    slabs = collections.defaultdict(lambda: array('i'))      # by height, 10 plates each: one slab is in work at a time
    for i, (ui, p, a, _) in enumerate(bricks):
        sx, sy, sz = T.bricks[ui]['size']
        if a % 2:
            sx, sy = sy, sx
        hx, hy, hz = sx / 4, sy / 4, sz / 10
        boxes.extend((p[0] - hx, p[0] + hx, p[1] - hy, p[1] + hy, p[2] - hz, p[2] + hz))
        for gz in range(math.floor((p[2] - hz) / 2), math.floor((p[2] + hz - 1e-6) / 2) + 1):
            slabs[gz].append(i)
    pairs = set()
    for slab in slabs.values():
        grid = {}
        for i in slab:
            x0, x1, y0, y1, z0, z1 = boxes[i * 6:i * 6 + 6]
            for gx in range(math.floor(x0), math.floor(x1 - 1e-6) + 1):
                for gy in range(math.floor(y0), math.floor(y1 - 1e-6) + 1):
                    cell = grid.setdefault((gx, gy), [])
                    for j, u0, u1, v0, v1, w0, w1 in cell:
                        if min(z1, w1) - max(z0, w0) > 1e-3 and min(x1, u1) - max(x0, u0) > 1e-3 and min(y1, v1) - max(y0, v0) > 1e-3:
                            pairs.add((min(i, j), max(i, j)))
                    cell.append((i, x0, x1, y0, y1, z0, z1))
    return sorted(pairs)


def ldr_to_bls(path_in, path_out, palette='model', lib=None, fill_unknown=False, ground=True, vanilla=False, snap=True, target=None):
    """snap: move bricks that are off the Blockland stud/plate grid (jumper offsets, half-stud wheels, Technic
    spacing) to the nearest grid position. Blockland v19 itself snaps them when it loads the save, but always
    towards +x/+y/+z, so writing them already snapped keeps them where they are closest to the model."""
    with open(path_in, encoding='utf-8', errors='replace') as f:
        parts = ldraw.read_model(f, name_hint=os.path.basename(path_in))
    conv = ToBLS(palette=palette, lib=lib, fill_unknown=fill_unknown, vanilla=vanilla, target=target)
    bricks, rep = conv.convert(parts)
    del parts
    pal, idx = conv.palette(collections.Counter(c for *_, c in bricks))
    T = conv.T
    if bricks and ground:
        def bottom(b):
            return b[1][2] - T.bricks[b[0]]['size'][2] * 0.1
        zmin = min(bottom(b) for b in bricks)
        xs = [b[1][0] for b in bricks]; ys = [b[1][1] for b in bricks]
        dx = -round((min(xs) + max(xs)) / 2 / 0.5) * 0.5
        dy = -round((min(ys) + max(ys)) / 2 / 0.5) * 0.5
        bricks = [(u, (p[0] + dx, p[1] + dy, p[2] - zmin), a, c) for u, p, a, c in bricks]
    moved = []
    for n, (ui, p, a, c) in enumerate(bricks):
        p = tuple(round(v, 4) + 0.0 for v in p)
        g = snap_to_grid(ui, p, a, T.bricks[ui]['size'])
        if any(abs(g[k] - p[k]) > 1e-3 for k in range(3)):
            d = (g[0] - p[0]) * 2, (g[1] - p[1]) * 2, (g[2] - p[2]) * 5
            what = '%s at (%s) %s (%s) [shift %+.2f, %+.2f studs, %+.2f plates]' % (
                ui, ' '.join(bls.fmt_num(v) for v in p), 'snapped to' if snap else 'left off grid; nearest',
                ' '.join(bls.fmt_num(v) for v in g), *d)
            rep.add('snapped' if snap else 'off-grid', what)
            moved.append(n)
            if snap:
                p = g
        bricks[n] = (ui, p, a, c)
    if bricks:
        # Blockland refuses to plant a brick that overlaps another, and drops it on load without a warning
        clash = _overlaps(bricks, T)
        corners = {i for pair in clash for i in pair if bricks[i][0] in L_BRICKS}
        if corners:                     # to the game an L-shaped brick fills its whole square, notch included
            new = []
            for i, b in enumerate(bricks):
                if i in corners:
                    rep.add('note-corner-split', '%s written as %s: another brick sits in its notch'
                            % (b[0], ' + '.join(x[0] for x in L_BRICKS[b[0]])))
                    new += split_corner(*b)
                else:
                    new.append(b)
            bricks = new
            clash = _overlaps(bricks, T)
        for i, j in clash:
            rep.add('note-overlap', '%s and %s overlap at (%s)' % (bricks[i][0], bricks[j][0], ' '.join(bls.fmt_num(v) for v in bricks[i][1])))
    save = bls.Save(description=['Converted from %s by blsconv' % os.path.basename(path_in)], colors=pal)
    n = len(bricks)
    bricks.reverse()
    while bricks:                       # taken off one list as they go onto the other: big models have a million
        ui, p, a, c = bricks.pop()
        sz = T.bricks[ui]['size'][2]
        save.bricks.append(bls.Brick(ui, p, a, 1 if abs(p[2] - sz * 0.1) < 1e-3 else 0, idx[c]))
    bls.write(save, path_out, keep_raw=False)
    return rep, n
