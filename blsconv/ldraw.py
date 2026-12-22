# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Ogrueb
"""LDraw side: part library access, part geometry, .ldr/.mpd reading (flattened) and writing, LDConfig colours.

Coordinates: LDraw units (LDU), -Y up, right-handed. 1 stud = 20 LDU, 1 plate = 8 LDU, 1 brick = 24 LDU.
"""
import os, re, sys, zipfile
from .mat import mul, apply, IDENT


class Library:
    """An LDraw parts library: a folder holding parts/ and p/, or the official complete.zip."""

    def __init__(self, path):
        self.path = path
        self.zip = None
        self.files = {}           # lower-case relative name -> real name/path
        if path.lower().endswith('.zip'):
            self.zip = zipfile.ZipFile(path)
            for n in self.zip.namelist():
                rel = n[len('ldraw/'):] if n.lower().startswith('ldraw/') else n
                self.files[rel.lower().replace('\\', '/')] = n
        else:
            for root, _, fs in os.walk(path):
                for f in fs:
                    full = os.path.join(root, f)
                    self.files[os.path.relpath(full, path).lower().replace('\\', '/')] = full
        self._cache = {}
        self._studs = {}

    def find(self, name):
        n = name.lower().replace('\\', '/')
        for pre in ('parts/', 'p/', '', 'parts/s/', 'p/48/', 'models/'):
            if pre + n in self.files:
                return self.files[pre + n]
        return None

    def read(self, name):
        real = self.find(name)
        if real is None:
            return None
        data = self.zip.read(real) if self.zip else open(real, 'rb').read()
        return data.decode('utf-8', 'replace')

    def title(self, name):
        t = self.read(name)
        if not t:
            return None
        first = t.split('\n', 1)[0]
        return first[2:].strip() if first.startswith('0') else ''

    def part_names(self):
        return sorted(k[len('parts/'):] for k in self.files if k.startswith('parts/') and k.count('/') == 1 and k.endswith('.dat'))

    def geometry(self, name, skip=re.compile(r'^(stud(-logo\d?)?|stud2(-logo\d?)?|stud2a|studa|stud26|stud10|stud13|stud14|stud15|stud17a?|stud6a?|stud9|studel|studh|studp\d+|studx|stug.*)\.dat$', re.I)):
        """Triangles (list of 3 vertex tuples, part-local LDU) of a part, without stud primitives.
        Quads are split. Cached per name."""
        key = name.lower()
        if key in self._cache:
            return self._cache[key]
        tris = []
        studs = []
        self._walk(name, IDENT, tris, skip, 0, studs)
        self._cache[key] = tris
        self._studs[key] = studs
        return tris

    def stud_points(self, name):
        """Origins (part-local LDU) of the stud primitives left out of geometry(): top studs sit at the body's min Y."""
        self.geometry(name)
        return self._studs[name.lower()]

    def _walk(self, name, m, tris, skip, depth, studs=None):
        if depth > 30:
            return
        t = self.read(name)
        if t is None:
            return
        for line in t.split('\n'):
            f = line.split()
            if not f:
                continue
            if f[0] == '1' and len(f) >= 15:
                sub = ' '.join(f[14:])
                if skip and skip.match(os.path.basename(sub.replace('\\', '/'))):
                    if studs is not None:
                        v = [float(x) for x in f[2:14]]
                        if os.path.basename(sub.replace('\\', '/')).lower().startswith('stug'):
                            # a stud group primitive (stug-2x2 ...): take its studs one by one, not its origin
                            sm = (v[3], v[4], v[5], v[0], v[6], v[7], v[8], v[1], v[9], v[10], v[11], v[2])
                            self._walk(sub, mul(m, sm), [], skip, depth + 1, studs)
                        else:
                            studs.append(apply(m, tuple(v[:3])))
                    continue
                v = [float(x) for x in f[2:14]]
                sm = (v[3], v[4], v[5], v[0], v[6], v[7], v[8], v[1], v[9], v[10], v[11], v[2])
                self._walk(sub, mul(m, sm), tris, skip, depth + 1, studs)
            elif f[0] == '3' and len(f) >= 11:
                p = [apply(m, tuple(float(x) for x in f[i:i + 3])) for i in (2, 5, 8)]
                tris.append(tuple(p))
            elif f[0] == '4' and len(f) >= 14:
                p = [apply(m, tuple(float(x) for x in f[i:i + 3])) for i in (2, 5, 8, 11)]
                tris.append((p[0], p[1], p[2])); tris.append((p[0], p[2], p[3]))


# ---- colours ----

class Colours:
    def __init__(self, ldconfig_text):
        self.by_code = {}
        for line in ldconfig_text.split('\n'):
            if '!COLOUR' not in line:
                continue
            f = line.split()
            d = {}
            i = f.index('!COLOUR')
            name = f[i + 1]
            j = i + 2
            while j < len(f):
                k = f[j]
                if k in ('CODE', 'VALUE', 'EDGE', 'ALPHA', 'LUMINANCE') and j + 1 < len(f):
                    d[k] = f[j + 1]; j += 2
                else:
                    d.setdefault('flags', []).append(k); j += 1
            code = int(d['CODE'])
            rgb = d['VALUE'].lstrip('#')
            self.by_code[code] = dict(name=name, rgb=tuple(int(rgb[i:i + 2], 16) for i in (0, 2, 4)),
                                      alpha=int(d.get('ALPHA', 255)), flags=d.get('flags', []))

    def rgba(self, code):
        """(r,g,b,a) floats for an LDraw colour code, including direct colours 0x2RRGGBB."""
        if code in self.by_code:
            c = self.by_code[code]
            return tuple(v / 255 for v in c['rgb']) + (c['alpha'] / 255,)
        if 0x2000000 <= code <= 0x2FFFFFF:
            return ((code >> 16 & 255) / 255, (code >> 8 & 255) / 255, (code & 255) / 255, 1.0)
        return (0.5, 0.5, 0.5, 1.0)

    def nearest(self, rgba, allowed=None):
        """Nearest standard LDraw colour code to an (r,g,b,a) float colour. Transparent (a<1) only matches
        transparent colours and solid only solid; metallic/chrome/rubber/glitter/speckle/milky are skipped."""
        r, g, b, a = rgba
        want_t = a < 0.95
        best = None
        for code, c in self.by_code.items():
            if allowed is not None and code not in allowed:
                continue
            if code in (16, 24) or code >= 10000:
                continue
            if any(fl in c['flags'] for fl in ('CHROME', 'PEARLESCENT', 'METAL', 'RUBBER', 'MATERIAL')):
                continue
            if c['name'].startswith(('Rubber', 'Glitter', 'Speckle', 'Opal', 'Magnet', 'Electric', 'Glow', 'Milky', 'Main_Colour', 'Edge_Colour')):
                continue
            if (c['alpha'] < 255) != want_t:
                continue
            cr, cg, cb = (v / 255 for v in c['rgb'])
            # weighted RGB distance ("redmean"), cheap and good enough for palette picking
            rm = (r + cr) / 2
            d = (2 + rm) * (r - cr) ** 2 + 4 * (g - cg) ** 2 + (3 - rm) * (b - cb) ** 2
            if best is None or d < best[0]:
                best = (d, code)
        return best[1]


# ---- model files ----

def read_model(text, lib=None, name_hint='main.ldr'):
    """Flatten an .ldr or .mpd into a list of (colour, matrix12, part name). matrix12 is
    (a b c x / d e f y / g h i z) row-major as in mat.py. Submodels (MPD FILE blocks, or .ldr files that
    aren't parts in the library) are expanded; colour 16 inherits. text: a string, or an open file read line by line."""
    files = {}
    cur = None
    order = []
    embedded_parts = set()      # MPD blocks that are parts (unofficial parts shipped inside the model)
    rots = {}

    def ref(s):
        """A type 1 line -> (colour, matrix12, name)"""
        f = s.split()
        if len(f) < 15 or f[0] != '1':
            return None
        c = int(f[1], 0) if not f[1].startswith('#') else 16
        key = ' '.join(f[5:14])              # a model has few different rotations: keep one copy of each
        v = rots.get(key)
        if v is None:
            v = rots[key] = tuple(float(x) for x in f[5:14])
        return c, v[:3] + (float(f[2]),) + v[3:6] + (float(f[3]),) + v[6:] + (float(f[4]),), sys.intern(' '.join(f[14:]).replace('\\', '/'))

    for line in text.split('\n') if isinstance(text, str) else text:
        s = line.strip()
        if s.startswith('0 FILE '):
            cur = s[7:].strip().lower(); files[cur] = []; order.append(cur)
            if cur.endswith('.dat'):
                embedded_parts.add(cur)
            continue
        if cur and s.startswith('0 !LDRAW_ORG') and ('Part' in s or 'Primitive' in s or 'Subpart' in s) and 'Model' not in s:
            embedded_parts.add(cur)
        if s.startswith('0 NOFILE'):
            cur = None; continue
        if cur is None:
            if not order:
                cur = name_hint.lower(); files[cur] = []; order.append(cur)
            else:
                continue
        p = ref(s) if s.startswith('1') else None
        if p:
            files[cur].append(p)
    out = []

    def walk(fname, m, colour, depth):
        for p in files.get(fname, ()):
            c, mm, sub = p
            if c == 16 and colour != 16 or m is not IDENT:
                c = colour if c == 16 else c
                mm = mul(m, mm) if m is not IDENT else mm
                p = (c, mm, sub)
            if sub.lower() in files and sub.lower() not in embedded_parts and depth < 50:
                walk(sub.lower(), mm, c, depth + 1)
            else:
                out.append(p)
    walk(order[0], IDENT, 16, 0)
    return out


def part_line(colour, m, name):
    a, b, c, x, d, e, f, y, g, h, i, z = m
    nums = [x, y, z, a, b, c, d, e, f, g, h, i]
    return '1 %d %s %s' % (colour, ' '.join(_fmt(v) for v in nums), name)


def _fmt(v):
    if abs(v - round(v)) < 1e-6:
        return str(int(round(v)))
    return ('%.4f' % v).rstrip('0').rstrip('.')


def write_parts(path, title, parts, extra_header=()):
    """Write a legal.Parts to an .ldr file, part by part (a big save makes over a million lines)."""
    tail = ['%s %s.dat\r\n' % (' '.join(_fmt(v) for v in a + b + d), name)
            for (a, b, d, _), name in zip(parts._rot, parts.names)]
    with open(path, 'w', encoding='utf-8', newline='') as f:
        f.write(write_model(title, [], extra_header))
        for k, c, x, y, z in parts.origins():
            f.write('1 %d %s %s %s %s' % (c, _fmt(x), _fmt(y), _fmt(z), tail[k]))


def write_model(title, lines, extra_header=()):
    out = ['0 ' + title, '0 Name: ' + title.replace(' ', '_') + '.ldr', '0 Author: blsconv'] + list(extra_header)
    out += lines
    return '\r\n'.join(out) + '\r\n'
