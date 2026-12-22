# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Ogrueb
"""Fill an axis-aligned box (in studs and plates) with cuboid pieces, largest first.

Pieces are given as {(a, b, h): payload} with a <= b; a piece may lie either way round.
Heights are layered greedily from the tallest piece height that fits; each layer's footprint is tiled
greedily: at the first uncovered cell (row-major), the largest piece that fits there is placed.
Returns [(x0, y0, z0, fx, fy, h, payload)] in studs/plates from the box's low corner, where fx, fy are the
piece's extent along x and y."""


def layers(H, heights):
    out = []
    z = 0
    hs = sorted(set(heights), reverse=True)
    while z < H:
        h = next(h for h in hs if h <= H - z)
        out.append((z, h)); z += h
    return out


def tile(mask, foot):
    """mask: list of lists (x-major) of bool 'to fill'. foot: list of (fx, fy, payload) largest first."""
    W, L = len(mask), len(mask[0]) if mask else 0
    todo = [row[:] for row in mask]
    out = []
    for j in range(L):
        for i in range(W):
            if not todo[i][j]:
                continue
            for fx, fy, pay in foot:
                if i + fx > W or j + fy > L:
                    continue
                if all(todo[a][b] for a in range(i, i + fx) for b in range(j, j + fy)):
                    for a in range(i, i + fx):
                        for b in range(j, j + fy):
                            todo[a][b] = False
                    out.append((i, j, fx, fy, pay))
                    break
            else:
                raise ValueError('no piece fits at %d,%d' % (i, j))
    return out


def fill_box(W, L, H, pieces, shell=False):
    """pieces: {(a, b, h): payload}. shell: one-stud walls, one-plate floor and roof, hollow inside."""
    heights = sorted({h for (a, b, h) in pieces if (a, b) == (1, 1)}, reverse=True)   # layer heights that can always be tiled
    out = []
    hollow = shell and W > 2 and L > 2 and H > 2

    def foot_for(h):
        fs = []
        for (a, b, hh), pay in pieces.items():
            if hh != h:
                continue
            fs.append((a, b, pay))
            if a != b:
                fs.append((b, a, pay))
        fs.sort(key=lambda f: (-f[0] * f[1], -max(f[0], f[1])))
        return fs

    def do(z0, H_, mask):
        for z, h in layers(H_, heights):
            for i, j, fx, fy, pay in tile(mask, foot_for(h)):
                out.append((i, j, z0 + z, fx, fy, h, pay))

    full = [[True] * L for _ in range(W)]
    if not hollow:
        do(0, H, full)
        return out
    ring = [[i == 0 or j == 0 or i == W - 1 or j == L - 1 for j in range(L)] for i in range(W)]
    plate_h = min(heights)
    do(0, plate_h, full)
    do(plate_h, H - 2 * plate_h, ring)
    do(H - plate_h, plate_h, full)
    return out
