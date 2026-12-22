# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Ogrueb
"""Buildability check for Blockland -> LDraw output: which joins of the save exist as LEGO stud-to-tube joins,
and which bricks are left with no chain of such joins to the ground.

Blockland plants a brick on any brick whose box touches it from above or below, studs or not; LEGO needs a stud
under a tube. The check works per Blockland brick (all LEGO parts written for one brick count as one piece):

  contact   two bricks whose boxes touch top to bottom and overlap in plan (what Blockland calls connected)
  join      a contact where a top stud of one brick's parts sits in a tube cell of the other's, both the same
            way up (data/ldraw-studs.tsv: stud points and tube cells per part)
  ground    bricks the save flags as planted on the ground (isBaseplate)
  held      a chain of joins leads to the ground
  loose     no such chain, but the brick stands on a brick that is held or loose (it rests there by its weight)
  unsupported  neither: the brick hangs from a contact that is not a join, or from nothing, and would fall

Nothing is changed by the check; it only reports.

Saves reach 675,000 bricks and over a million LDraw parts, so everything here is kept in flat arrays (one number per
brick or part, no objects) and each touching pair of bricks is tested on its own, never all studs of the model at
once; stud tests repeat a lot and are remembered by part, orientation and offset.
"""
import collections, math
from array import array
from .mat import apply, rz, mul, M, MI
from .shapes import TIPS

KEPT, STAND_IN, DROP, HIDDEN, UNKNOWN = 'kept', 'stand-in', 'drop', 'hidden', 'unknown'


class Boxes:
    """One box per brick, (x0, x1, y0, y1, z0, z1) in whole LDU, in a flat array; None where the size isn't known."""

    def __init__(self):
        self.a = array('q')
        self.has = bytearray()

    def append(self, box):
        self.a.extend(box if box is not None else (0, 0, 0, 0, 0, 0))
        self.has.append(box is not None)

    def __len__(self):
        return len(self.has)

    def __getitem__(self, i):
        return tuple(self.a[i * 6:i * 6 + 6]) if self.has[i] else None


class Parts:
    """The LDraw parts written for a save, in brick order: a sequence of (colour, matrix12, part name).
    Stored as arrays (about 40 bytes a part); the matrix is worked out when a part is read."""

    def __init__(self, T):
        self.T = T
        self.kinds = []                 # (part, q, r)
        self._index = {}
        self._rot = []                  # per kind: rotation 9 numbers, rotated body centre
        self.names = []                 # per kind: name to write (--ldd renames some)
        self.kind, self.colour, self.brick = array('i'), array('i'), array('i')
        self.x, self.y, self.z = array('d'), array('d'), array('d')      # body centre, Blockland axes, LDU
        self.shift = (0, 0, 0)          # LDraw axes, added to every part

    def kind_of(self, part, q, r):
        k = (part, q % 4, r)
        i = self._index.get(k)
        if i is None:
            i = self._index[k] = len(self.kinds)
            self.kinds.append(k)
            self.names.append(part)
            R = mul(mul(mul(M, rz(q)), TIPS[r]), MI)            # part-local LD -> world LD
            self._rot.append((R[:3], R[4:7], R[8:11], apply(R, self.T.parts[part]['centre'])))
        return i

    def add(self, brick, colour, kind, x, y, z):
        self.brick.append(brick); self.colour.append(colour); self.kind.append(kind)
        self.x.append(x); self.y.append(y); self.z.append(z)

    def __len__(self):
        return len(self.kind)

    def origins(self):
        """(kind, colour, X, Y, Z) per part: the part's origin in LDraw units."""
        dx, dy, dz = self.shift
        rot = self._rot
        for k, c, x, y, z in zip(self.kind, self.colour, self.x, self.y, self.z):
            rc = rot[k][3]
            yield k, c, (x - rc[0]) + dx, (-z - rc[1]) + dy, (y - rc[2]) + dz

    def __iter__(self):
        for k, c, x, y, z in self.origins():
            a, b, d, _ = self._rot[k]
            yield c, a + (x,) + b + (y,) + d + (z,), self.names[k]

    def __getitem__(self, i):
        if isinstance(i, slice):
            return list(self)[i]
        a, b, d, rc = self._rot[self.kind[i]]
        return (self.colour[i], a + (self.x[i] - rc[0] + self.shift[0],) + b + (-self.z[i] - rc[1] + self.shift[1],)
                + d + (self.y[i] - rc[2] + self.shift[2],), self.names[self.kind[i]])


class DSU:
    def __init__(self, n):
        self.p = array('i', range(n))

    def find(self, a):
        p = self.p
        while p[a] != a:
            p[a] = p[p[a]]; a = p[a]
        return a

    def union(self, a, b):
        self.p[self.find(a)] = self.find(b)


def contacts(boxes, cell=40):
    """boxes: a Boxes. Pairs of bricks touching top to bottom, as two arrays: the lower and the upper brick."""
    a = boxes.a
    tops = collections.defaultdict(lambda: array('i')); bottoms = collections.defaultdict(lambda: array('i'))
    for i, has in enumerate(boxes.has):
        if has:
            tops[a[i * 6 + 5]].append(i)
            bottoms[a[i * 6 + 4]].append(i)
    lo, hi = array('i'), array('i')
    for z in sorted(bottoms):
        if z not in tops:
            continue
        grid = {}
        for i in tops[z]:
            x0, x1, y0, y1 = a[i * 6:i * 6 + 4]
            for cx in range(x0 // cell, (x1 - 1) // cell + 1):
                for cy in range(y0 // cell, (y1 - 1) // cell + 1):
                    grid.setdefault((cx, cy), []).append((i, x0, x1, y0, y1))
        for j in bottoms[z]:
            x0, x1, y0, y1 = a[j * 6:j * 6 + 4]
            for cx in range(x0 // cell, (x1 - 1) // cell + 1):
                for cy in range(y0 // cell, (y1 - 1) // cell + 1):
                    for i, u0, u1, v0, v1 in grid.get((cx, cy), ()):
                        # a pair that shares several cells is taken in the one that holds the overlap's low corner
                        if u0 < x1 and x0 < u1 and v0 < y1 and y0 < v1 and i != j \
                                and (u0 if u0 > x0 else x0) // cell == cx and (v0 if v0 > y0 else y0) // cell == cy:
                            lo.append(i); hi.append(j)
    return lo, hi


def rooted(n, edges, roots, alive, only=None):
    """bytearray: 1 for bricks in alive that are connected to a root through edges whose both ends are alive.
    alive, roots: bytearrays. only: a flag per edge; edges without it are left out."""
    p = array('i', range(n + 1))                      # n stands for the ground
    def find(a):
        while p[a] != a:
            p[a] = p[p[a]]; a = p[a]
        return a
    for i in range(n):
        if roots[i] and alive[i]:
            p[find(i)] = find(n)
    for e, (i, j) in enumerate(zip(*edges)):
        if alive[i] and alive[j] and (only is None or only[e]):
            i = find(i); j = find(j)
            if i != j:
                p[i] = j
    g = find(n)
    return bytearray(1 if alive[i] and find(i) == g else 0 for i in range(n))


def load_bearing(n, edges, roots, dropped, alive):
    """Dropped bricks to bring back as stand-ins: those through which a kept brick reaches the ground.
    roots, dropped, alive (the kept bricks): bytearrays. Returns the set of dropped indices to restore."""
    if not any(dropped):
        return set()
    # Everything the kept bricks hold up among themselves is one lump; the search runs on lumps and dropped bricks.
    # Node numbers: a dropped brick is itself, a lump is one of its bricks, n is the ground and what stands on it.
    p = array('i', range(n + 1))
    def find(a):
        while p[a] != a:
            p[a] = p[p[a]]; a = p[a]
        return a
    for i in range(n):
        if roots[i] and alive[i]:
            p[find(i)] = n
    for i, j in zip(*edges):
        if alive[i] and alive[j]:
            i = find(i); j = find(j)
            if i != j:
                if i == n:
                    i, j = j, i
                p[i] = j
    nb = collections.defaultdict(set)
    for i in range(n):
        if dropped[i] and roots[i]:
            nb[i].add(n); nb[n].add(i)
    for i, j in zip(*edges):
        if (dropped[i] and (dropped[j] or alive[j])) or (dropped[j] and alive[i]):
            i = i if dropped[i] else find(i); j = j if dropped[j] else find(j)
            nb[i].add(j); nb[j].add(i)
    # what reaches the ground with every dropped brick back
    full = {n}; todo = [n]
    while todo:
        for b in nb[todo.pop()]:
            if b not in full:
                full.add(b); todo.append(b)
    # grow from the lumps that don't reach it, through dropped bricks, until they do
    q = array('i', range(n + 1))
    def qfind(a):
        while q[a] != a:
            q[a] = q[q[a]]; a = q[a]
        return a
    restore = set()
    front = [a for a in nb if a != n and a in full and not dropped[a]]
    while front:
        ground = qfind(n)
        add = {d for a in front if qfind(a) != ground for d in nb[a] if d != n and dropped[d] and d not in restore}
        restore |= add
        for d in add:
            for b in nb[d]:
                if b == n or not dropped[b] or b in restore:
                    q[qfind(d)] = qfind(b)
        front = list(add)
    # keep only those that are needed: a restored brick that holds nothing (a dead end) goes back to a hole
    def reaches(a, without):
        """a's way to the ground through lumps and restored bricks, leaving one brick out"""
        seen = {a, without}; todo = [a]
        while todo:
            v = todo.pop()
            if n in nb[v]:
                return seen, True
            for b in nb[v]:
                if b not in seen and (not dropped[b] or b in restore):
                    seen.add(b); todo.append(b)
        return seen, False
    for d in sorted(restore):
        if not reaches(d, None)[1]:
            restore.discard(d); continue
        checked = {n}; needed = False
        for b in nb[d]:
            if b in checked or (b != n and dropped[b] and b not in restore):
                continue
            seen, ok = reaches(b, d)
            if not ok:
                needed = True; break
            checked |= seen
        if not needed:
            restore.discard(d)
    return restore


def stud_keys(T, part, centre, q, r):
    """World stud and tube keys of one placed part: lists of (x, y, z, flipped) on a 5 x 5 x 2 LDU lattice."""
    info = T.parts.get(part)
    if not info or r not in (0, 5) or 'studs' not in info:
        return (), ()
    hz = info['size'][2] / 2
    R = rz(q)
    res = []
    for pts, z in ((info['studs'], hz), (info['tubes'], -hz)):
        keys = []
        for x, y in pts:
            p = apply(R, apply(TIPS[r], (x, y, z)))
            keys.append((round((centre[0] + p[0]) / 5), round((centre[1] + p[1]) / 5), round((centre[2] + p[2]) / 2), r == 5))
        res.append(keys)
    return res


class _Joins:
    """Stud tests between placed parts. A part's centre is split into a whole multiple of 10 x 10 x 4 LDU and a rest;
    parts with the same kind and rest have the same studs and tubes up to that multiple (a 'shape')."""

    def __init__(self, T, parts, n):
        self.T, self.parts = T, parts
        self.first = array('i', bytes(4 * (n + 1)))           # parts of brick i: first[i] .. first[i + 1]
        for b in parts.brick:
            self.first[b + 1] += 1
        for i in range(n):
            self.first[i + 1] += self.first[i]
        self.shapes = []; self._shape_index = {}
        self.shape = array('i'); self.mx, self.my, self.mz = array('i'), array('i'), array('i')
        for k, x, y, z in zip(parts.kind, parts.x, parts.y, parts.z):
            mx, my, mz = math.floor(x / 10 + 1e-6), math.floor(y / 10 + 1e-6), math.floor(z / 4 + 1e-6)
            key = (k, round(x - mx * 10, 4), round(y - my * 10, 4), round(z - mz * 4, 4))
            s = self._shape_index.get(key)
            if s is None:
                s = self._shape_index[key] = len(self.shapes)
                self.shapes.append(self._keys(*key))
            self.shape.append(s)
            self.mx.append(mx); self.my.append(my); self.mz.append(mz)
        self._pair = {}; self._under = {}

    def _keys(self, k, x, y, z):
        part, q, r = self.parts.kinds[k]
        studs, tubes = stud_keys(self.T, part, (x, y, z), q, r)
        def pack(keys):
            """(set of (x, y), z, x and y range) or None"""
            if not keys:
                return None
            xs = [v[0] for v in keys]; ys = [v[1] for v in keys]
            return frozenset((v[0], v[1]) for v in keys), keys[0][2], min(xs), max(xs), min(ys), max(ys)
        return pack(studs), pack(tubes), r == 5

    def joined(self, i, j):
        """True if a stud of one brick's parts sits in a tube cell of the other's, both the same way up."""
        first, shape, shapes = self.first, self.shape, self.shapes
        for a in range(first[i], first[i + 1]):
            sa = shape[a]; A = shapes[sa]
            for b in range(first[j], first[j + 1]):
                sb = shape[b]; B = shapes[sb]
                if A[2] != B[2]:
                    continue
                dz = (self.mz[b] - self.mz[a]) * 2
                for S, U, sign, one, two in ((A[0], B[1], 1, sa, sb), (B[0], A[1], -1, sb, sa)):
                    if S is None or U is None or S[1] != U[1] + sign * dz:
                        continue
                    dx = (self.mx[b] - self.mx[a]) * 2 * sign; dy = (self.my[b] - self.my[a]) * 2 * sign
                    if S[2] > U[3] + dx or U[2] + dx > S[3] or S[4] > U[5] + dy or U[4] + dy > S[5]:
                        continue
                    key = (one, two, dx, dy)
                    hit = self._pair.get(key)
                    if hit is None:
                        small, big, ex, ey = (S[0], U[0], -dx, -dy) if len(S[0]) < len(U[0]) else (U[0], S[0], dx, dy)
                        hit = self._pair[key] = any((x + ex, y + ey) in big for x, y in small)
                    if hit:
                        return True
        return False

    def stud_under(self, i, box):
        """True if an upright stud of brick i is under the box."""
        x0, x1, y0, y1, z0, _ = box
        for a in range(self.first[i], self.first[i + 1]):
            s = self.shape[a]
            S, _, flipped = self.shapes[s]
            if S is None or flipped:
                continue
            mx, my, mz = self.mx[a] * 10, self.my[a] * 10, self.mz[a] * 4
            if abs(S[1] * 2 + mz - z0) > 2:
                continue
            key = (s, x0 - mx, x1 - mx, y0 - my, y1 - my)
            hit = self._under.get(key)
            if hit is None:
                hit = self._under[key] = any(key[1] < x * 5 < key[2] and key[3] < y * 5 < key[4] for x, y in S[0])
            if hit:
                return True
        return False


def check(T, names, positions, boxes, states, ground, parts, edges):
    """names, positions, boxes (Boxes), states (KEPT ...), ground (bytearray): one entry per brick of the save.
    parts: the Parts written. edges: contacts() over every brick's box. Returns (summary dict, report lines)."""
    n = len(names)
    kept = bytearray(1 if s in (KEPT, STAND_IN) else 0 for s in states)
    present = boxes.has
    roots = bytearray(1 if g and h else 0 for g, h in zip(ground, present))
    J = _Joins(T, parts, n)
    tip = [r != 0 for _, _, r in parts.kinds]
    tipped = bytearray(n)
    for b, k in zip(parts.brick, parts.kind):
        if tip[k]:
            tipped[b] = 1
    cause = collections.Counter(); under = collections.Counter(); pairs = collections.Counter()
    n_contacts = 0
    is_join = bytearray(len(edges[0]))
    for e, (i, j) in enumerate(zip(*edges)):
        if not (kept[i] and kept[j]):
            continue
        n_contacts += 1
        if J.joined(i, j):
            is_join[e] = 1
            continue
        if tipped[i] or tipped[j]:
            c = 'a part turned upside down or on its side'
        elif not J.stud_under(i, boxes[j]):
            c = 'no stud under the upper brick (slope face, smooth or open top)'
        else:
            c = 'no tube over the stud (open or sloped underside)'
        cause[c] += 1
        under[names[i]] += 1
        pairs[(c[:12], names[i], names[j])] += 1
    del J
    in_save = rooted(n, edges, roots, present)                    # what Blockland itself holds up
    after_drop = rooted(n, edges, roots, kept)                    # ... with dropped and hidden bricks gone
    lego = rooted(n, edges, roots, kept, only=is_join)
    # resting: not clipped on, but standing on something that is held or resting itself (a baseplate laid on a
    # baseplate, a brick on a smooth tile). Only a brick that neither joins nor rests on anything would fall.
    first = array('i', bytes(4 * (n + 2)))                        # arcs out of brick i: to[first[i]:first[i + 1]]
    arcs = [e for e, (i, j) in enumerate(zip(*edges)) if kept[i] and kept[j]]
    lo, hi = edges
    for e in arcs:
        first[lo[e] + 2] += 1
        if is_join[e]:
            first[hi[e] + 2] += 1
    for i in range(n):
        first[i + 2] += first[i + 1]
    to = array('i', bytes(4 * first[n + 1]))
    for e in arcs:
        i, j = lo[e], hi[e]
        to[first[i + 1]] = j; first[i + 1] += 1
        if is_join[e]:
            to[first[j + 1]] = i; first[j + 1] += 1
    del arcs
    stands = bytearray(1 if r and k else 0 for r, k in zip(roots, kept))
    todo = [i for i in range(n) if stands[i]]
    while todo:
        i = todo.pop()
        for j in to[first[i]:first[i + 1]]:
            if not stands[j]:
                stands[j] = 1; todo.append(j)
    n_kept, n_lego = sum(kept), sum(lego)
    n_loose = sum(1 for s, l in zip(stands, lego) if s and not l)
    floating = [i for i in range(n) if kept[i] and not stands[i]]
    f_save = sum(1 for i in floating if not in_save[i])
    f_join = bytearray(n)
    for i in floating:
        f_join[i] = after_drop[i]
    n_join = sum(f_join)
    # groups of bricks left hanging by a contact that is not a join, for the report
    d = DSU(n)
    for i, j in zip(*edges):
        if f_join[i] and f_join[j]:
            d.union(i, j)
    groups = collections.defaultdict(list)
    for i in floating:
        if f_join[i]:
            groups[d.find(i)].append(i)
    bad = sum(cause.values())
    summary = dict(contacts=n_contacts, joins=n_contacts - bad, not_buildable=bad,
                   held=n_lego, loose=n_loose, floating=len(floating), floating_in_save=f_save,
                   floating_dropped=len(floating) - f_save - n_join, floating_join=n_join, groups=len(groups), kept=n_kept)
    check.pairs = pairs
    by_count = lambda c: sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))
    L = ['[buildability]  (report only: nothing was changed for it)',
         '  contacts between converted bricks      %8d' % n_contacts,
         '  of those, LEGO stud-to-tube joins      %8d' % summary['joins'],
         '  contacts that are not a LEGO join      %8d' % bad]
    for c, k in by_count(cause):
        L.append('    %8d  %s' % (k, c))
    L += ['  converted bricks                       %8d' % n_kept,
          '    %8d  held: a chain of joins to the ground' % n_lego,
          '    %8d  loose: no such chain, but standing on something that stands' % n_loose,
          '    %8d  unsupported: would fall' % len(floating),
          '      %8d  already unsupported in the save' % f_save,
          '      %8d  their support was dropped or hidden' % summary['floating_dropped'],
          '      %8d  hung from a contact that is not a LEGO join, in %d groups' % (n_join, len(groups))]
    if groups:
        L.append('  largest such groups (bricks, lowest brick, its position in the save):')
        for g in sorted(groups.values(), key=lambda g: (-len(g), g[0]))[:10]:
            low = min(g, key=lambda i: positions[i][2])
            L.append('    %6d  %s at %s' % (len(g), names[low], ' '.join('%g' % v for v in positions[low])))
    if under:
        L.append('  bricks most often under a contact that is not a join:')
        for name, k in by_count(under)[:10]:
            L.append('    %6d  %s' % (k, name))
    return summary, L
