# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Ogrueb
"""Build data/ldd-names.tsv: for each LDraw part the converter writes, the LDraw file name that LEGO Digital
Designer's ldraw.xml knows, so that `bls2ldr --ldd` output imports into LDD without missing parts.

usage: python3 -I tools/build_ldd_names.py <ldraw.xml> <LDraw complete.zip> [<data dir>]

LDD imports an LDraw part only if ldraw.xml has a <Transformation> for its file name (the <Brick> lines map file
names to LDD design IDs where they differ). Current LDraw names often differ from the ones in ldraw.xml: parts get
renamed (4073 -> 6141), split into letter variants (3062 -> 3062a/3062b) or gain alias files (30039 = 3070b).
For each part the converter uses that ldraw.xml does not know, this looks for another LDraw file with the same
shape in the same place (an alias, a "~Moved to" stub, a letter variant, or the file ldraw.xml maps to the same
LDD design ID) that ldraw.xml does know. Same shape = same part-local box (0.5 LDU) and a shape mismatch under
0.03 with no turn (studs left out, so solid and hollow stud variants count as the same); letter variants
and parts ldraw.xml gives the same LDD design ID may differ up to 0.1 (underside details).

Columns: part, ldd_name (empty = none found), how (same / alias / moved / variant / design-id / none), title.
"""
import os, re, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from blsconv import ldraw, shapes
from blsconv.tables import Tables, DATA
from blsconv.convert import ToLDraw

xml_path, lib_path = sys.argv[1:3]
data = sys.argv[3] if len(sys.argv) > 3 else DATA
xml = re.sub(r'<!--.*?-->', '', open(xml_path, encoding='latin-1').read(), flags=re.S)
known = {m.lower()[:-4] for m in re.findall(r'<Transformation\s+ldraw="([^"]+)"', xml)}
design = {}
for a, b in re.findall(r'<Brick\s+ldraw="([^"]+)"\s+lego="([^"]+)"', xml):
    design.setdefault(b, []).append(a.lower()[:-4])
L = ldraw.Library(lib_path)
T = Tables(data)

# alias / moved stubs: a file whose title starts with '=' or '~Moved to' and that is one reference to another part
redirect = {}
for p in L.part_names():
    t = L.read(p) or ''
    first = t.split('\n', 1)[0]
    if not re.match(r'^0\s+(=|~Moved to)', first):
        continue
    refs = [l.split() for l in t.split('\n') if l.split()[:1] == ['1']]
    if len(refs) == 1 and len(refs[0]) >= 15:
        tgt = os.path.basename(refs[0][14].lower())[:-4]
        how = 'moved' if 'Moved' in first else 'alias'
        redirect.setdefault(tgt, []).append((p[:-4], how))

used = set()
for row in T.map.values():
    used |= {p for p, *_ in row['parts']}
used |= set(ToLDraw(T).fill_pieces.values())
used |= {p for p, i in T.parts.items() if i['cuboid'] and i['cuboid'][0] in ('brick', 'plate', 'tile')}


def same_shape(a, b, tol=0.03):
    ta, tb = L.geometry(a + '.dat'), L.geometry(b + '.dat')
    if not ta or not tb:
        return False
    la, ha = shapes.bbox(ta)
    lb, hb = shapes.bbox(tb)
    if any(abs(la[k] - lb[k]) > 0.5 or abs(ha[k] - hb[k]) > 0.5 for k in range(3)):
        return False
    r = shapes.compare(shapes.ld_tris(ta), shapes.ld_tris(tb))
    return r is not None and r[0] == 0 and r[1] < tol


rows = []
for p in sorted(used):
    if p in known:
        rows.append((p, p, 'same')); continue
    cands = [(c, how) for c, how in redirect.get(p, [])]
    num = re.match(r'^(\d+)', p)
    if num:
        cands += [(c, 'variant') for c in sorted(known) if re.match(r'^%s[a-z]?$' % num.group(1), c)]
        cands += [(c, 'design-id') for c in design.get(num.group(1), [])]
    hit = next(((c, how) for c, how in cands if c in known and c != p and same_shape(p, c, 0.1 if how in ("variant", "design-id") else 0.03)), None)
    rows.append((p, hit[0], hit[1]) if hit else (p, '', 'none'))

with open(os.path.join(data, 'ldd-names.tsv'), 'w', encoding='utf-8') as f:
    f.write('part\tldd_name\thow\ttitle\n')
    for p, n, how in rows:
        f.write('%s\t%s\t%s\t%s\n' % (p, n, how, T.parts[p]['title'] if p in T.parts else ''))
import collections
print(collections.Counter(r[2] for r in rows), file=sys.stderr)
