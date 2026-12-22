# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Ogrueb
"""3x4 affine matrices as 12-tuples (a b c x, d e f y, g h i z), row-major; vectors are 3-tuples."""
IDENT = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0)


def mul(m, n):
    r = []
    for i in range(3):
        a = m[i * 4:i * 4 + 4]
        for j in range(3):
            r.append(a[0] * n[j] + a[1] * n[4 + j] + a[2] * n[8 + j])
        r.append(a[0] * n[3] + a[1] * n[7] + a[2] * n[11] + a[3])
    return tuple(r)


def apply(m, p):
    x, y, z = p
    return (m[0] * x + m[1] * y + m[2] * z + m[3],
            m[4] * x + m[5] * y + m[6] * z + m[7],
            m[8] * x + m[9] * y + m[10] * z + m[11])


def rot_only(m):
    return m[:3] + (0,) + m[4:7] + (0,) + m[8:11] + (0,)


def translate(m, t):
    return m[:3] + (m[3] + t[0],) + m[4:7] + (m[7] + t[1],) + m[8:11] + (m[11] + t[2],)


# Blockland world (x, y, z up; 1 = 2 studs) <-> LDraw (X, Y down, Z), scale 40.
# LD = (x, -z, y) * 40 ; BL = (X, Z, -Y) / 40. Both frames are right-handed; this is a proper rotation.
BL2LD = (40, 0, 0, 0, 0, 0, -40, 0, 0, 40, 0, 0)
LD2BL = (1 / 40, 0, 0, 0, 0, 0, 1 / 40, 0, 0, -1 / 40, 0, 0)
M = (1, 0, 0, 0, 0, 0, -1, 0, 0, 1, 0, 0)      # BL axes -> LD axes, no scale
MI = (1, 0, 0, 0, 0, 0, 1, 0, 0, -1, 0, 0)     # LD axes -> BL axes


def rz(q):
    """Quarter turns about Blockland +Z (counter-clockwise seen from above)."""
    c, s = [(1, 0), (0, 1), (-1, 0), (0, -1)][q % 4]
    return (c, -s, 0, 0, s, c, 0, 0, 0, 0, 1, 0)
