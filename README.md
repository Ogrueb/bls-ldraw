# bls-ldraw: Blockland saves to LDraw and back

`blsconv`, the Python package in this repository, converts Blockland saves (`.bls`) to LDraw models (`.ldr`) and LDraw models (`.ldr`, `.mpd`) to Blockland saves.
LEGO Digital Designer and BrickLink Studio models get to Blockland through LDraw: export them to `.ldr` first (Studio's
export, or lxf2ldr for LDD files).

Needs Python 3.8 or later and nothing else. The tables in `data/` hold everything a conversion uses; neither the game
nor the LDraw parts library has to be installed.

## Use

Run it from this folder:

    python -m blsconv bls2ldr "My Save.bls" out.ldr
    python -m blsconv ldr2bls model.mpd out.bls

Each run also writes `<output>.report.txt`, which lists what was approximated, filled, moved or left out.
`samples/hut.bls` and `samples/hut.ldr` are a small example.

| Option | Direction | Effect |
| --- | --- | --- |
| `--keep-hidden` | bls2ldr | also convert bricks with rendering off (skipped by default) |
| `--solid-cubes` | bls2ldr | fill cube bricks solid instead of a hollow shell |
| `--direct-colours` | bls2ldr | write exact RGB values instead of the nearest LDraw colour |
| `--no-recentre` | bls2ldr | keep Blockland world coordinates instead of centring the model |
| `--gaps auto\|hole\|fill` | bls2ldr | a brick with no LEGO part becomes a plain box where another brick depends on it and a hole elsewhere (`auto`, the default), always a hole, or always a box |
| `--no-buildability` | bls2ldr | leave the buildability check out of the report |
| `--ldd` | bls2ldr | write the part names LEGO Digital Designer knows; needs a table you build yourself, see below |
| `--target v19\|v20\|v21\|rebuilt` | ldr2bls | write only bricks that ship with that Blockland version; `--vanilla` is short for `--target v19` |
| `--palette v19` | ldr2bls | use the stock v19 colours instead of the model's own |
| `--no-snap` | ldr2bls | leave bricks that are off the stud/plate grid where they are |
| `--ldraw <complete.zip>` | ldr2bls | LDraw parts library, used to measure parts the tables don't know |
| `--fill-unknown` | ldr2bls | with `--ldraw`, fill the box of an unknown part with bricks instead of leaving it out |

Without `--target`, `ldr2bls` may use bricks from the 20 most-used brick add-ons, so the save needs those add-ons. The
ModTer packs, Christmas Tree and Halloween bricks are off by default in Rebuilt; turn them on before loading a
`--target rebuilt` save that uses them.

**Colours when loading a save:** `ldr2bls` writes the model's own colours. Blockland keeps them only if the save is loaded
with colour method 1 (add the save's colours) or 3 (nearest). With `--palette v19` the stock colours are used and this
doesn't matter.

## What to expect

* **Twin:** one LEGO part of the same shape. Shapes were compared as a top view, two side views and an underside view.
* **Approx / composite:** the nearest LEGO part, or several parts that together make the shape. Some are upside-down
  slopes that keep the look but can't be built.
* **Fill / shell:** a plain box in a size LEGO doesn't make becomes standard bricks and plates; big cubes become a
  hollow shell.
* **Drop:** spawns, music bricks, water, and bricks smaller than LEGO parts can be.
* **Buildability:** Blockland joins any two bricks that touch top to bottom, LEGO needs a stud under a tube. The
  `[buildability]` block of the report counts joins that LEGO can't make and bricks that would fall. The output isn't
  changed for it.
* **LDraw to Blockland:** tilted parts, most Technic, wheels, minifigs, and windows and doors with no Blockland brick
  are left out and listed. Parts half a stud or half a plate off the grid are moved to the nearest grid position.
  Overlapping bricks are listed, because Blockland leaves them out when it loads the save.

The tables cover the bricks that ship with v19, v20, v21 and Rebuilt v2.39 and the 50 most-used families of brick
add-ons. A plain box from any other known add-on is filled by its size.

## LEGO Digital Designer names (`--ldd`)

`--ldd` needs `data/ldd-names.tsv`. It is not shipped because it is worked out from the community-made `ldraw.xml`,
whose terms are unclear. To build it from your own copy of that file (a few seconds):

    python tools/build_ldd_names.py <ldraw.xml> <LDraw complete.zip>

The `--ldd` output has not been tested in LEGO Digital Designer itself.

## Files

* `blsconv/`: the converter. `bls.py` reads and writes saves, `ldraw.py` reads LDraw files, `convert.py` does the
  conversion, `fill.py` fills boxes, `legal.py` is the buildability check, `shapes.py` compares shapes.
* `data/`: tab-separated tables, editable by hand.

  | Table | Contents |
  | --- | --- |
  | `map.tsv` | Blockland brick to LEGO part or parts, with the outcome and a note |
  | `ldraw-reverse.tsv`, `ldraw-reverse-stock.tsv` | LEGO part to Blockland brick, for each way up; the second for `--target` |
  | `bricks.tsv`, `stock-bricks.tsv` | Blockland bricks with sizes; which version ships which |
  | `addon-bricks.tsv` | names and sizes of the bricks in 624 archived add-ons |
  | `v19-colours.tsv` | the stock v19 colour set |
  | `ldraw-parts.tsv`, `ldraw-studs.tsv` | sizes, stud points and tube cells of the LDraw parts used |
  | `ldraw-colours.tsv`, `ldraw-aliases.tsv` | LDraw colours; part numbers that are another name for a known part |
  | `ldraw-credits.tsv` | author and licence of each LDraw part behind the tables |

  Notes in `map.tsv` that say "owner" or "review" mark rows that were checked by eye. The parts format
  (`part@dx,dy,dz,q,r`) is described at the top of `tools/build_tables.py`.
* `tools/`: scripts that rebuild the tables. They need a Blockland install, the add-on zips and the LDraw library, none
  of which are included. Each script's header gives its usage.
* `tests/`: `check_targets.py` and `check_buildability.py` run as they are; `check_roundtrip.py` takes folders of saves.

## Licence

The code is free software under the GNU General Public License, version 3 (`LICENSE`). It comes with no warranty.

Data taken from the LDraw Parts Library stays under its Creative Commons Attribution licences. `CREDITS.md` has the
credit, says what was changed, and covers the other sources.

This is an unofficial fan project. It is not made or endorsed by the makers of Blockland, the LEGO Group or LDraw.org.
LEGO is a trademark of the LEGO Group.
