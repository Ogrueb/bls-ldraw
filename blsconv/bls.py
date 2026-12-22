# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Ogrueb
"""Blockland .bls save reader and writer (v19 layout; later versions use the same brick lines).

Layout: line 1 banner, line 2 description line count N, N description lines,
64 colour lines "r g b a" (floats 0..1), "Linecount <n>", then one line per brick
    <uiName>" x y z angle isBaseplate colorId print colorFx shapeFx raycasting colliding rendering
with optional "+-KEY ..." property lines (owner, events, lights, emitters, items, ...) after it.
Positions are the centre of the brick's box in world units (1 stud = 0.5, 1 plate = 0.2, +Z up);
angle is the number of quarter turns about +Z (0-3).
"""
import io, sys
from dataclasses import dataclass, field

BANNER = "This is a Blockland save file.  You probably shouldn't modify it cause you'll screw it up."


class Brick:
    """One brick. A plain class with slots: big saves have hundreds of thousands."""
    __slots__ = ('name', 'pos', 'angle', 'baseplate', 'color', 'print', 'color_fx', 'shape_fx', 'raycasting',
                 'colliding', 'rendering', 'props', 'raw')

    def __init__(self, name, pos, angle=0, baseplate=0, color=0, print="", color_fx=0, shape_fx=0, raycasting=1,
                 colliding=1, rendering=1, props=(), raw=None):
        self.name = name                # uiName, as stored in the save
        self.pos = pos                  # (x, y, z) world units, box centre
        self.angle = angle              # quarter turns about +Z
        self.baseplate = baseplate
        self.color = color              # index into Save.colors
        self.print = print
        self.color_fx = color_fx
        self.shape_fx = shape_fx
        self.raycasting = raycasting
        self.colliding = colliding
        self.rendering = rendering
        self.props = props              # raw "+-..." lines, without newline
        self.raw = raw                  # the line as read (kept for exact rewrite), or None


@dataclass
class Save:
    description: list = field(default_factory=list)
    colors: list = field(default_factory=list)     # 64 x (r, g, b, a) floats
    bricks: list = field(default_factory=list)
    banner: str = BANNER
    newline: str = "\r\n"
    trailer: list = field(default_factory=list)    # lines after the bricks that aren't bricks (rare)


def parse_brick(line, keep_raw=True):
    q = line.index('"')
    rest = line[q + 2:] if line[q + 1:q + 2] == ' ' else line[q + 1:]
    # print may be empty, giving two spaces: split on single spaces to keep field positions
    f = rest.split(' ')
    return Brick(sys.intern(line[:q]), (float(f[0]), float(f[1]), float(f[2])), int(f[3]), int(f[4]), int(f[5]),
                 sys.intern(f[6]), int(f[7]), int(f[8]), *(int(v) for v in f[9:12]), raw=line if keep_raw else None)


def read(path_or_bytes, keep_raw=True):
    """keep_raw=False leaves out what only an exact rewrite needs (each line's text and the "+-" property lines)."""
    if isinstance(path_or_bytes, (bytes, bytearray)):
        f = io.BytesIO(path_or_bytes)
    else:
        f = open(path_or_bytes, 'rb')
    with f:
        nl = b'\n'
        while True:
            block = f.read(1 << 20)
            if not block:
                break
            if b'\r\n' in block or (block.endswith(b'\r') and f.read(1) == b'\n'):
                nl = b'\r\n'; break
        f.seek(0)
        return _read(_lines(f, nl), nl.decode(), keep_raw)


def _lines(f, nl):
    """The file's lines without their ends, one by one; only nl ends a line (names may hold the other characters)."""
    rest = b''
    while True:
        block = f.read(1 << 20)
        if not block:
            break
        lines = (rest + block).split(nl)
        rest = lines.pop()
        for l in lines:
            yield l.decode('latin-1')
    if rest:
        yield rest.decode('latin-1')


def _read(lines, nl, keep_raw):
    s = Save(banner=next(lines, ''), newline=nl)
    s.description = [next(lines) for _ in range(int(next(lines)))]
    for _ in range(64):
        s.colors.append(tuple(float(v) for v in next(lines).split()))
    if not next(lines).startswith('Linecount'):
        raise ValueError('expected Linecount at line %d' % (len(s.description) + 67))
    last = None
    for l in lines:
        if l.startswith('+-'):
            if last is not None and keep_raw:
                if not last.props:
                    last.props = []
                last.props.append(l)
        elif not l.strip():
            continue
        elif '"' not in l:
            s.trailer.append(l)
        else:
            last = parse_brick(l, keep_raw)
            s.bricks.append(last)
    return s


def fmt_num(v):
    """Blockland writes positions with %g-style shortest text (e.g. 286.5, -103, 120.1)."""
    if v == int(v) and abs(v) < 1e15:
        return str(int(v))
    t = ('%.6f' % v).rstrip('0').rstrip('.')
    return '0' if t == '-0' else t


def brick_line(b):
    x, y, z = b.pos
    return '%s" %s %s %s %d %d %d %s %d %d %d %d %d' % (
        b.name, fmt_num(x), fmt_num(y), fmt_num(z), b.angle, b.baseplate, b.color, b.print,
        b.color_fx, b.shape_fx, b.raycasting, b.colliding, b.rendering)


def write(save, path=None, keep_raw=True):
    """Write to path, or return the file's bytes if there is none."""
    def lines():
        yield save.banner
        yield str(len(save.description))
        yield from save.description
        for c in (list(save.colors) + [(1.0, 0.0, 1.0, 0.0)] * (64 - len(save.colors)))[:64]:
            yield '%f %f %f %f' % tuple(c)
        yield 'Linecount %d' % len(save.bricks)
        for b in save.bricks:
            yield b.raw if (keep_raw and b.raw is not None) else brick_line(b)
            yield from b.props
        yield from save.trailer
    nl = save.newline
    if path:
        with open(path, 'w', encoding='latin-1', newline='') as f:
            f.writelines(l + nl for l in lines())
        return None
    return ''.join(l + nl for l in lines()).encode('latin-1')
