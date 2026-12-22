# Credits and sources

## LDraw Parts Library

* **Work:** LDraw.org Parts Library, https://www.ldraw.org (library: https://library.ldraw.org)
* **Creators:** the LDraw part authors. `data/ldraw-credits.tsv` names the author and licence of each part file the
  tables draw on.
* **Licence:** Creative Commons Attribution 4.0 International, https://creativecommons.org/licenses/by/4.0/
  (`LICENSES/CC-BY-4.0.txt`). 88 of the 1,054 part files are marked "CC BY 2.0 and CC BY 4.0": contributions made before
  2023-03-05 are under CC BY 2.0, https://creativecommons.org/licenses/by/2.0/ (`LICENSES/CC-BY-2.0.txt`), and later ones
  under CC BY 4.0. `LICENSES/LDraw-CAreadme.txt` is LDraw.org's own explanation.
* **Changed:** yes. No part file is included. Part numbers, titles, colour names and colour values were copied into
  tables; sizes, stud positions and tube cells were measured from the part files; and the parts were matched to
  Blockland bricks by shape.
* **Where:** `data/ldraw-parts.tsv`, `ldraw-studs.tsv`, `ldraw-colours.tsv` (from `LDConfig.ldr`), `ldraw-aliases.tsv`, and the
  part numbers in `map.tsv`, `ldraw-reverse.tsv` and `ldraw-reverse-stock.tsv`.

This LDraw data stays under the licences above. The GPL that covers the code doesn't replace them.

## Blockland and its add-ons

`data/bricks.tsv`, `stock-bricks.tsv`, `addon-bricks.tsv` and `v19-colours.tsv` list brick names, datablock names, sizes, file
names and the 64 stock colours, read from Blockland (by Eric "Badspot" Hartman), Blockland Rebuilt, and community brick
add-ons kept in the archive.org item BlocklandArchivers (https://archive.org/details/BlocklandArchivers). Each add-on belongs
to its author; the zip it came from is named beside each brick. No game file, script, mesh or texture is included. These
sources came with no licence that covers this use, so none is claimed for them here.

## Tools it works with but does not include

lxf2ldr, LEGO Digital Designer, BrickLink Studio, and the community `ldraw.xml` for LEGO Digital Designer (started by Mike
Gallagher), which `tools/build_ldd_names.py` can read if you have a copy.
