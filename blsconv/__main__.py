# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Ogrueb
"""blsconv: convert Blockland .bls saves to LDraw .ldr models and back.

  python -m blsconv bls2ldr <in.bls> <out.ldr> [--keep-hidden] [--solid-cubes] [--direct-colours] [--no-recentre] [--ldd] [--gaps auto|hole|fill] [--no-buildability]
  python -m blsconv ldr2bls <in.ldr|.mpd> <out.bls> [--palette model|v19] [--ldraw <complete.zip or folder>] [--fill-unknown] [--target v19|v20|v21|rebuilt] [--no-snap]

--target writes only bricks that ship with that Blockland version (--vanilla is short for --target v19); otherwise the
20 most-used brick add-ons are assumed.

--ldd needs data/ldd-names.tsv, which is not shipped (see README).

A report of what was approximated, filled or dropped is written next to the output (<out>.report.txt).
"""
import sys
from . import convert


def main(argv):
    if len(argv) < 3 or argv[0] not in ('bls2ldr', 'ldr2bls'):
        print(__doc__); return 2
    cmd, src, dst, opts = argv[0], argv[1], argv[2], argv[3:]

    def opt(name, default=None):
        if name in opts:
            i = opts.index(name)
            return opts[i + 1]
        return default
    if cmd == 'bls2ldr':
        rep, n = convert.bls_to_ldr(src, dst, keep_hidden='--keep-hidden' in opts, cubes='solid' if '--solid-cubes' in opts else 'shell',
                                    direct_colours='--direct-colours' in opts, recentre='--no-recentre' not in opts, ldd='--ldd' in opts,
                                    gaps=opt('--gaps', 'auto'), legal='off' if '--no-buildability' in opts else 'report')
        title = '%s -> %s: %d LDraw parts' % (src, dst, n)
    else:
        lib = None
        if opt('--ldraw'):
            from .ldraw import Library
            lib = Library(opt('--ldraw'))
        rep, n = convert.ldr_to_bls(src, dst, palette=opt('--palette', 'model'), lib=lib, fill_unknown='--fill-unknown' in opts, vanilla='--vanilla' in opts, target=opt('--target'), snap='--no-snap' not in opts)
        title = '%s -> %s: %d Blockland bricks' % (src, dst, n)
    text = rep.text(title)
    open(dst + '.report.txt', 'w', encoding='utf-8').write(text)
    print(text.split('\n\n')[0] if len(text) > 4000 else text)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv[1:]))
    except convert.MissingTable as e:
        sys.exit('blsconv: %s' % e)
