# AvioWeave maps format (format 1)

How ground data for browser flight sims is packaged: a world-wide grid of small **cell archives**, one per layer,
addressed by coordinates alone. `avt.region` (this repo) writes cells; the
[avioweave-maps](https://github.com/avioweave/maps) collection stores them; AvioWeave Sim reads
them. Anything that can read PMTiles, PNG and JSON can use them.

Status: format 1, introduced with avioweave-terrain 0.6.0. Readers check `map_format` (the package id,
`avioweave-map-package`) and `format_version` in archive metadata and in `index.json`, and refuse a major version
they do not know. New optional keys may be added within
format 1; readers ignore keys they do not know.

## Tiles and the pyramid

- Web Mercator (EPSG:3857) **XYZ** tiles: `x` grows east from 180 W, `y` grows south from the north edge, the same
  z/x/y keys as OpenStreetMap tiles and AvioWeave Sim PTiles. Every tile is 256 x 256 px; pixel (0, 0) is the
  north-west corner.
- Data ships **only as tile pyramids**, never as whole-region or per-box images (preview pictures belong in a repo's
  `docs/`).
- **Pyramid.** The finest level is built per area from the source data (for Warren County: z16, ~1.9 m, everywhere;
  z17, ~0.93 m, at the airport and downtown). Every coarser level, down to z7, is derived from the level below:
  raster class layers by 2x2 **class majority** (never an average of class ids). Far views load a few small tiles;
  near views refine.
- **Missing tile = use the parent.** A tile that would be all one class is not written when its parent exists (this
  is lossless: a uniform child makes the matching quarter of its majority-built parent uniform). A reader drawing
  z/x/y walks up `(z - 1, x >> 1, y >> 1)` until it finds a tile. No tile at any level = no data there.

## Cells (archives)

The pyramid is split into **cells**. A cell is one Web Mercator tile at a fixed cell zoom; its archive holds every
tile under it (the cell tile and its descendants) over a fixed zoom range. Cells follow the global tile grid, not
county or state lines, so a cell on a border is one shared file, not two.

| cell zoom | cell size at 39 N | tile zooms inside | role |
|---|---|---|---|
| z11 | ~15 x 15 km | 11-17 | detail cells |
| z7 | ~240 x 240 km | 7-10 | overview cells (far views) |

**One archive per layer per cell**, at a path computed from the tile id alone (no lookup table needed):

```
cells/z<cell zoom>/<x>/<y>/<layer>.pmtiles        e.g. cells/z11/579/783/material.pmtiles
```

To find the material tile for any z/x/y (z >= 7): cell zoom `c = 11 if z >= 11 else 7`, cell `(x >> (z - c),
y >> (z - c))`, then read tile z/x/y from that archive (or its parent, see above). A missing archive simply means no
data there yet: fall back to the overview cell, then to your own ground shading.

Each layer can be rebuilt and republished without touching the others, and a client can fetch only the layers it
needs (for example, skip `markings` when flying high).

### Layers

| layer | tile type (`format`) | what | status |
|---|---|---|---|
| `material` | PNG, 8-bit indexed (`png`) | ground class per pixel (below) | this page, avt.region (0.6.0) |
| `rail` | MVT, gzip (`pbf`) | track graph | released 0.3.0, docs/FORMAT-rail.md |
| `roads` | MVT, gzip (`pbf`) | road surface outlines, centerlines, pavement color, paved areas | released 0.4.0, docs/ROADS.md section 4 |
| `markings` | MVT, gzip (`pbf`) | painted lines and symbols | released 0.4.0, docs/ROADS.md section 4 |
| `signals` | MVT, gzip (`pbf`) | railroad signals, crossing devices, whistle posts, mileposts, derails, signal territory (each confirmed or inferred) | released 0.7.0, docs/FORMAT-rail.md "Signals layer" |

Vector layers use the same cells, the same z/x/y pyramid (coarser zooms carry thinned or simplified features) and
the same missing-tile rule. A new layer is proposed by adding a row here with its encoding and metadata keys. Photo
or aerial imagery layers are not accepted (privacy).

### Archive format

- [PMTiles v3](https://github.com/protomaps/PMTiles/blob/main/spec/v3/spec.md): one file, readable with HTTP range
  requests or downloaded whole and cached. PNG tiles are stored as they are (tile compression none); the vector
  layers store gzip-compressed MVT (tile compression gzip); internal directories and metadata are gzip-compressed. The header bounds are the cell bounds.
- **Metadata** (JSON, required keys):

```jsonc
{
  "format": "png",                       // tile format, TileJSON/MBTiles style: "png" for material, "pbf" for MVT layers
  "map_format": "avioweave-map-package", "format_version": 1,
  "layer": "material", "layer_version": 1, "encoding": "png-indexed-8bit",
  "cell": {"z": 11, "x": 579, "y": 783, "kind": "cell" | "overview",
           "bounds_wgs84": [west, south, east, north], "sw_corner": [lat, lon],
           "name": "n38.823_w078.223__z11_579_783"},          // human-readable: SW corner + tile id
  "zoom_range": [11, 17], "tile_px": 256,
  "zooms": {"16": {"tiles": 512, "bytes": 2100000}, ...},
  "missing_tile": "use the nearest ancestor tile ...",
  "region": {"id": "us-va-warren-county", "name": "Warren County, Virginia"},   // who built it (informational)
  "license": "ODbL-1.0", "attribution": "© OpenStreetMap contributors; USDA FSA NAIP; MRLC NLCD 2021",
  "sources": [{"name": "...", "role": "...", "license": "...", ...}],
  "generator": {"name": "avioweave-terrain", "version": "0.6.0", "commit": "...", "config": "...", "command": "..."},
  "built_utc": "2026-12-29T19:30:00Z",
  "legend": [...], "nodata": 255                                // material layer only
}
```

## Material tiles

- PNG, color type 3 (indexed), bit depth 8, no interlace. The **palette index is the class id**. Palette colors are
  only for people looking at the files; never classify by color.
- Index `255` = no data (transparent via `tRNS`), for example outside the area that was built. Ids not in the
  legend are treated as no data.

| id | key | name | default render color (sRGB) | shader hint |
|---|---|---|---|---|
| 0 | `shadow` | shadow/unknown | 52, 62, 44 | dark forest floor (mostly canopy gaps and tree shadow) |
| 1 | `grass` | grass/lawn | 104, 128, 66 | fine grass noise, 2 m |
| 2 | `forest` | forest canopy | 46, 70, 38 | blotchy canopy, 7 m crowns |
| 3 | `crop` | crop/field | 124, 130, 72 | rows, 1.5 m |
| 4 | `soil` | bare soil | 128, 102, 76 | soil noise |
| 5 | `water` | water | 46, 72, 84 | calm |
| 6 | `asphalt_road` | asphalt road | 62, 62, 64 | fine asphalt grain |
| 7 | `asphalt_lot` | asphalt lot | 78, 78, 80 | fine asphalt grain |
| 8 | `concrete` | concrete | 150, 148, 140 | faint concrete |
| 9 | `roof_dark` | dark roof | 90, 84, 80 | under buildings: draw as pavement |
| 10 | `roof_light` | light roof | 140, 138, 132 | under buildings: draw as pavement |
| 11 | `gravel` | gravel | 132, 122, 104 | coarse grain |
| 255 | `nodata` | no data | transparent | draw the renderer's own ground |

The archive `legend` carries this table as data: `palette_rgb`, `render_rgb` (suggested base color) and `shader`
(`detail` recipe name, `scale_m`, `contrast`). Ids and keys are stable within format 1.

## index.json (collection level, generated)

A collection (avioweave-maps) has an `index.json` **generated** from the archives present (`tools/build_index.py`;
never edited by hand, so pull requests that touch different cells do not conflict). It lists every archive (path,
layer, cell id, bounds, SW corner, zoom range, tiles, bytes, sha256, generator, build date, region), the material
legend, and per-region and per-layer totals. Clients may use it to avoid requesting cells that do not exist; they
must work without it.

## Licensing

Material cells are derived from OpenStreetMap (roads, buildings, parking, water) as well as public-domain USDA NAIP
and NLCD, so they are an ODbL **derivative database**: publish them under the ODbL with the credit
"© OpenStreetMap contributors". Code that reads them has no such restriction.

## Privacy

Cells hold material classes only: no photos, no color tint, no addresses, no names. Building outlines appear as roof
classes only where OpenStreetMap already maps the building. (`avt.region` can compute a ~7 m color tint for local
experiments; it is never packaged.)

## Format changelog

- **format 1, label fix (before 0.6.0).** The first draft of this page put the package id in the
  metadata key `format`. The rail layer (released in avioweave-terrain 0.3.0) already used `format` for the tile format
  (`"pbf"`, the TileJSON/MBTiles convention), and the roads and markings layers (0.4.0) followed it and carry the
  package id in a separate `map_format` key. This page now matches what is released: `format` = tile format
  (`png` / `pbf`), `map_format` = `avioweave-map-package`, `format_version` = 1. `index.json` uses `map_format` too.
  Rail archives written by 0.3.0 have `format: "pbf"` and no `map_format`; readers and the avioweave-maps validator
  accept that combination for the `rail` layer only.

## Writing cells

```sh
AVT_CACHE=<scratch dir> python -m avt.region all configs/<region>.region.json <avioweave-maps checkout> --workers 4
```

`prepare` fetches the boundary, the NAIP item list, one Overpass extract and one NLCD grid; `work` classifies each
z15 work tile (resumable; streams NAIP and never stores it); `cut` builds the pyramid; `package` writes the per-layer
cell archives into the checkout (replacing archives at the same paths). Then run the collection's
`tools/build_index.py` and `tools/validate.py`.

A cell that already holds another area's data (a border cell) must be rebuilt from a region that covers both areas,
or the new archive will replace the old one with no data for the other side. Reviewers see this in the pull request:
the archive's `region` in metadata (and index.json) changes.
