# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Ogrueb
"""Shape comparison for the mapping table: Blockland .blb shapes and LDraw part meshes, both brought to a
common 'brick frame' in LDU (x, y horizontal, z up), compared as top and bottom height maps on a
quarter-stud grid under each quarter-turn yaw."""
import re
from .mat import apply, MI, rz

_NUM = re.compile(r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?')


def blb_tris(text):
    """Triangles of a .blb in brick frame LDU. BRICK type gives its box. Returns (size (sx,sy,sz), tris)."""
    lines = [l.strip() for l in text.replace('\r', '').split('\n')]
    sx, sy, sz = (int(v) for v in lines[0].split()[:3])
    kind = lines[1].strip()
    X, Y, Z = sx * 10, sy * 10, sz * 4
    if kind != 'SPECIAL':
        return (sx, sy, sz), box_tris(-X, -Y, -Z, X, Y, Z)
    tris = []
    i = 0
    while i < len(lines):
        if lines[i] == 'POSITION:':
            p = []
            for k in range(1, 5):
                f = _NUM.findall(lines[i + k])      # tolerant: some add-ons write '0.35-0.35-1.0' without spaces
                if len(f) < 3:
                    break
                p.append((float(f[0]) * 20, float(f[1]) * 20, float(f[2]) * 8))   # blb: 1 unit = 1 stud (x,y), 1 plate (z)
            if len(p) < 4:
                i += 1
                continue
            tris.append((p[0], p[1], p[2])); tris.append((p[0], p[2], p[3]))
            i += 5
        else:
            i += 1
    return (sx, sy, sz), tris


def box_tris(x0, y0, z0, x1, y1, z1):
    v = [(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    t = []
    for a, b, c, d in faces:
        t.append((v[a], v[b], v[c])); t.append((v[a], v[c], v[d]))
    return t


def ld_tris(lib_tris):
    """LDraw part-local triangles -> brick frame (x, y, z-up) LDU, same origin."""
    return [tuple(apply(MI, p) for p in t) for t in lib_tris]


def bbox(tris):
    vs = [p for t in tris for p in t]
    return tuple(min(p[i] for p in vs) for i in range(3)), tuple(max(p[i] for p in vs) for i in range(3))


def raster(tris, lo, hi, step, axes):
    """Project triangles onto the plane of axes (u, v); return grid of max w per cell (None = empty),
    over [lo, hi] in u and v. Cells sample at their centres; a cell is hit if its centre is in the
    projected triangle (with a small tolerance so faces lying exactly on cell edges count)."""
    u, v, w = axes
    nu = max(1, int(round((hi[0] - lo[0]) / step[0]))); nv = max(1, int(round((hi[1] - lo[1]) / step[1])))
    g = [[None] * nv for _ in range(nu)]
    def mark(pu, pv, z):
        i = int((pu - lo[0]) / step[0]); j = int((pv - lo[1]) / step[1])
        if 0 <= i < nu and 0 <= j < nv and (g[i][j] is None or z > g[i][j]):
            g[i][j] = z

    for t in tris:
        a, b, c = ((p[u], p[v], p[w]) for p in t)
        d = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
        if abs(d) < 1e-9:
            continue
        hit = False
        i0 = max(0, int((min(a[0], b[0], c[0]) - lo[0]) / step[0]) - 1); i1 = min(nu - 1, int((max(a[0], b[0], c[0]) - lo[0]) / step[0]) + 1)
        j0 = max(0, int((min(a[1], b[1], c[1]) - lo[1]) / step[1]) - 1); j1 = min(nv - 1, int((max(a[1], b[1], c[1]) - lo[1]) / step[1]) + 1)
        for i in range(i0, i1 + 1):
            pu = lo[0] + (i + 0.5) * step[0]
            for j in range(j0, j1 + 1):
                pv = lo[1] + (j + 0.5) * step[1]
                l1 = ((b[1] - c[1]) * (pu - c[0]) + (c[0] - b[0]) * (pv - c[1])) / d
                l2 = ((c[1] - a[1]) * (pu - c[0]) + (a[0] - c[0]) * (pv - c[1])) / d
                l3 = 1 - l1 - l2
                if min(l1, l2, l3) < -1e-3:
                    continue
                z = l1 * a[2] + l2 * b[2] + l3 * c[2]
                hit = True
                if g[i][j] is None or z > g[i][j]:
                    g[i][j] = z
        if not hit:
            # a face narrower than a cell (the top of a thin panel wall, a fence rail) covers no cell centre:
            # mark the cells along its edges instead, so thin walls still count. Faces seen edge-on (d == 0)
            # are skipped above, so round sides don't square off the outline.
            for p0, p1 in ((a, b), (b, c), (c, a)):
                n = max(1, int(max(abs(p1[0] - p0[0]) / step[0], abs(p1[1] - p0[1]) / step[1]) * 2))
                for k in range(n + 1):
                    f = k / n
                    pu = min(max(p0[0] + (p1[0] - p0[0]) * f, lo[0] + 1e-6), hi[0] - 1e-6)
                    pv = min(max(p0[1] + (p1[1] - p0[1]) * f, lo[1] + 1e-6), hi[1] - 1e-6)
                    mark(pu, pv, p0[2] + (p1[2] - p0[2]) * f)
    return g


SHALLOW = 4.5      # LDU: a recess no deeper than a stud is tall counts as floor (ledges under round parts and plates)


def _close_cavities(d, open_):
    """Close cavities in an underside depth map (0 = at the floor of the box; open_ = no material over the cell).
    A cell drops to the level of the walls around it when it is walled in along both grid axes: on each axis
    the wall level is the higher of the lowest cells to either side, and the cell takes the higher of the two
    axes' levels if that is lower than its own depth. So a LEGO part's hollow underside with its tubes and struts
    reads as the flat bottom a Blockland brick has, round parts included, while an undercut that is open towards
    an edge of the box (an inverted slope, the tunnel of an arch) stays. Looking along the axes instead of
    flooding from the border keeps a wall that the grid samples with small gaps from letting its cavity leak."""
    nu, nv = len(d), len(d[0])
    INF = float('inf')
    ex = [[INF] * nv for _ in range(nu)]
    for i in range(nu):
        row = [INF if d[i][j] is None else d[i][j] for j in range(nv)]
        left = INF; L = []
        for v in row:
            L.append(left); left = min(left, v)
        right = INF
        for j in range(nv - 1, -1, -1):
            ex[i][j] = max(L[j], right); right = min(right, row[j])
    out = [[None] * nv for _ in range(nu)]
    for j in range(nv):
        col = [INF if d[i][j] is None else d[i][j] for i in range(nu)]
        up = INF; U = []
        for v in col:
            U.append(up); up = min(up, v)
        down = INF
        for i in range(nu - 1, -1, -1):
            ey = max(U[i], down); down = min(down, col[i])
            if d[i][j] is not None:
                v = min(d[i][j], max(ex[i][j], ey))
                out[i][j] = 0.0 if v <= SHALLOW else v
    return out


def features(tris, half, step=5.0):
    """Top height map over x,y, side silhouettes over x,z and y,z, and the underside depth map (how far the
    lowest surface over each cell is above the floor of the box, cavities closed; None where the shape has
    nothing over the cell), for a shape centred on its box."""
    hx, hy, hz = half
    top = raster(tris, (-hx, -hy), (hx, hy), (step, step), (0, 1, 2))
    sxz = raster(tris, (-hx, -hz), (hx, hz), (step, 2.0), (0, 2, 1))
    syz = raster(tris, (-hy, -hz), (hy, hz), (step, 2.0), (1, 2, 0))
    # the underside is sampled twice as finely and each cell keeps its lowest sample, so the 4 LDU walls of round
    # parts are not missed between cell centres (a gap in a wall would let its cavity count as an open undercut)
    fine = raster([tuple((p[0], p[1], -p[2]) for p in t) for t in tris], (-hx, -hy), (hx, hy), (step / 2, step / 2), (0, 1, 2))
    nu, nv = len(top), len(top[0])
    low = [[None] * nv for _ in range(nu)]
    for a, row in enumerate(fine):
        for b, v in enumerate(row):
            if v is not None:
                i, j = min(a // 2, nu - 1), min(b // 2, nv - 1)
                dv = min(max(hz - v, 0.0), 2 * hz)
                if low[i][j] is None or dv < low[i][j]:
                    low[i][j] = dv
    under = _close_cavities(low, None)
    return top, sxz, syz, under


def rotate_tris(tris, q, about=(0, 0, 0)):
    m = rz(q)
    return [tuple(tuple(a + b for a, b in zip(apply(m, tuple(p[k] - about[k] for k in range(3))), about)) for p in t) for t in tris]


def centred(tris):
    lo, hi = bbox(tris)
    c = tuple((lo[i] + hi[i]) / 2 for i in range(3))
    return [tuple(tuple(p[k] - c[k] for k in range(3)) for p in t) for t in tris], tuple((hi[i] - lo[i]) / 2 for i in range(3))


UNDER_WEIGHT = 1.0 / 3     # the underside counts as much as each of the other three views


def view_diffs(fa, fb, H):
    """Per-view differences (each 0..1) between two feature sets of the same box: top height map, the two side
    silhouettes (XOR area over union), underside depth map."""
    top_a, xa, ya, ua = fa; top_b, xb, yb, ub = fb
    n = e = 0
    for ra, rb in zip(top_a, top_b):
        for x, y in zip(ra, rb):
            n += 1
            x = -H if x is None else x; y = -H if y is None else y
            e += min(abs(x - y), 2 * H)
    top = e / max(n, 1) / (2 * H) if H > 1e-9 else 0.0       # flat shape: nothing to compare on top
    sil = []
    for A, B in ((xa, xb), (ya, yb)):
        u = xr = 0
        for ra, rb in zip(A, B):
            for x, y in zip(ra, rb):
                if x is not None or y is not None:
                    u += 1
                    if (x is None) != (y is None): xr += 1
        sil.append(xr / max(u, 1))
    # the underside is compared only where both shapes have material: a cell only one of them covers is already
    # charged in the top view, and counting it again would throw out cut plates and round-cornered parts
    n = e = 0
    for ra, rb in zip(ua, ub):
        for x, y in zip(ra, rb):
            n += 1
            if x is not None and y is not None:
                e += abs(x - y)
    under = e / max(n, 1) / (2 * H) if H > 1e-9 else 0.0
    return top, sil[0], sil[1], under


def _diff(fa, fb, H):
    """Mismatch: the mean of the top and two side views, plus the underside at the same weight. A shape that
    agrees underneath scores what it did before the underside was looked at, so the twin and approx cut-offs
    keep their meaning; an undercut the other shape lacks (an inverted ramp against a plain brick) adds to it."""
    top, s0, s1, under = view_diffs(fa, fb, H)
    return (top + s0 + s1) / 3 + under * UNDER_WEIGHT


def compare(a_tris, b_tris, step=5.0):
    """Best quarter-turn yaw q that turns shape b (about its box centre) to match shape a.
    Returns (q, mismatch): mismatch is the mean of the top height-map difference and the two side-silhouette
    XOR areas, plus a third of the underside difference (see _diff), or None if no yaw gives the same box footprint and height."""
    A, ha = centred(a_tris)
    B0, hb = centred(b_tris)
    if abs(ha[2] - hb[2]) > 0.5:
        return None
    fa = features(A, ha, step)
    best = None
    for q in range(4):
        B = rotate_tris(B0, q)
        _, hr = centred(B)
        if abs(hr[0] - ha[0]) > 0.5 or abs(hr[1] - ha[1]) > 0.5:
            continue
        e = _diff(fa, features(B, ha, step), ha[2])
        if best is None or e < best[1] - 1e-9:
            best = (q, e)
    return best


# Orientations: a "tip" (which way the part's own up axis points) then a quarter-turn yaw about z.
TIPS = [
    (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0),      # 0 upright
    (1, 0, 0, 0, 0, 0, -1, 0, 0, 1, 0, 0),     # 1 +90 about x
    (1, 0, 0, 0, 0, 0, 1, 0, 0, -1, 0, 0),     # 2 -90 about x
    (0, 0, 1, 0, 0, 1, 0, 0, -1, 0, 0, 0),     # 3 +90 about y
    (0, 0, -1, 0, 0, 1, 0, 0, 1, 0, 0, 0),     # 4 -90 about y
    (1, 0, 0, 0, 0, -1, 0, 0, 0, 0, -1, 0),    # 5 upside down (180 about x)
]


def orient(m_tris, r):
    m = TIPS[r]
    return [tuple(apply(m, p) for p in t) for t in m_tris]


# Caches for compare_any: the same LDraw part is compared with many Blockland bricks of the same size.
# Keyed by the triangle list's identity, so callers must keep the list alive (the table builder does).
_ORIENTED = {}
_FEATS = {}


def compare_any(a_tris, b_tris, tips=range(6), step=5.0, tip_penalty=0.02):
    """Like compare(), over all 24 axis-aligned orientations of b (tip r, then yaw q).
    Returns (q, r, mismatch) for the best one, or None. Tipped orientations cost tip_penalty."""
    A, ha = centred(a_tris)
    fa = None
    best = None
    B0 = None
    key0 = (id(b_tris), len(b_tris), step)
    for r in tips:
        if (key0, r) in _ORIENTED:
            Bt, hb = _ORIENTED[key0, r]
        else:
            if B0 is None:
                B0, _ = centred(b_tris)
            Bt = orient(B0, r)
            _, hb = centred(Bt)
            if len(_ORIENTED) > 200000:
                _ORIENTED.clear()
            _ORIENTED[key0, r] = (Bt, hb)
        if abs(ha[2] - hb[2]) > 0.5:
            continue
        for q in range(4):
            if q % 2 == 0 and (abs(hb[0] - ha[0]) > 0.5 or abs(hb[1] - ha[1]) > 0.5):
                continue
            if q % 2 == 1 and (abs(hb[1] - ha[0]) > 0.5 or abs(hb[0] - ha[1]) > 0.5):
                continue
            if fa is None:
                fa = features(A, ha, step)
            fk = (key0, r, q, tuple(round(v, 1) for v in ha))
            fb = _FEATS.get(fk)
            if fb is None:
                fb = features(rotate_tris(Bt, q), ha, step)
                if len(_FEATS) > 50000:
                    _FEATS.clear()
                _FEATS[fk] = fb
            e = _diff(fa, fb, ha[2]) + (tip_penalty if r else 0)
            if best is None or e < best[2] - 1e-9:
                best = (q, r, e)
    return best
