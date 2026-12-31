<a href="https://avioweave.github.io/"><img src="https://avioweave.github.io/brand/avioweave-icon-rounded.svg" width="32" height="32" alt="AvioWeave" align="left"></a>

# AvioWeave Terrain

<img src="icon.svg" width="72" height="72" alt="icon" align="right">


[![AvioWeave Terrain: from maps to flyable terrain. Three stacked layers of a river valley with an airstrip: an aerial photo, a flat material map and a rendered landscape at sunset.](docs/social-preview-640.jpg)](docs/social-preview.jpg)

Turns free USDA NAIP aerial imagery and open map data into small **material** maps and a low-resolution **color tint**
for browser flight sims, for any US county. Part of the AvioWeave family; the first consumer is
[AvioWeave Sim](https://github.com/avioweave/sim) ([live demo](https://avioweave.github.io/sim/)). All AvioWeave libraries: https://github.com/avioweave and
https://avioweave.github.io/

Instead of shipping aerial photos, each 1 m ground cell is classified into one of 12 materials using NAIP's 4 bands
(red, green, blue and near-infrared), OpenStreetMap roads/buildings/water, and NLCD land cover. The result is a
palette-indexed image (1 byte per pixel) that a terrain shader can draw with small seamless textures, plus a 4-8 m color
tint for real-world variety. That is tens of MB for a whole county instead of hundreds, and it does not show anyone's
house the way an aerial photo does.

![Airport hangars and runway: NAIP photo (left) and the fused material map (right)](docs/pilot/airport_photo_vs_material.png)

## Heightfield & terrain generation (JS, 0.9.0)

[![AvioWeave Terrain 3D demo: rolling hills with a river carved into the mesh, winding through a green valley.](docs/social-preview-3d-640.jpg)](docs/social-preview-3d.jpg)

This repo also ships `@avioweave/terrain`, a zero-dependency-core three.js heightfield/terrain-generation
library — the piece the material-map pipeline above doesn't cover: actual mesh relief, not just a surface texture.
**[Live demo](https://avioweave.github.io/terrain/)**

- **`Heightfield`** — a regular grid of elevation samples with world-space origin/spacing, bilinear sampling,
  min/max, and cloning. The one data structure every other module reads and writes.
- **`generateTerrain()`** — procedural hills and valleys from layered seeded fBm noise, with an optional
  ridge-sharpening blend for mountain-like terrain. Deterministic per seed; tiles sampled in world space so
  adjacent tiles line up without visible seams.
- **`carveRiver()`** — cuts an actual channel *into* the heightfield mesh along a path (V-shaped bed, blended
  banks, a strictly-downhill bed even over bumpy source terrain), instead of floating a flat water plane on top
  of unmodified ground. That flat-plane-over-unmodified-terrain pattern is exactly the z-fighting bug class this
  guards against: wherever the ground noise happens to rise above the water plane's fixed height, the two surfaces
  occupy the same depth-buffer range. Carving guarantees the ground is strictly below the water surface everywhere
  along the channel, by construction, with a tested freeboard margin at the bank edge.
- **`TerrainLOD`** — precomputed decimated tiers (configurable factors) for distance-based LOD, with shared edge
  vertices across tiers so adjacent LOD patches never crack.
- **`importCorrections()`** — blends real-world field/survey GeoJSON (Point/LineString features carrying an
  `elevation_m` property) into a heightfield with a gaussian-falloff radius, so a procedurally-generated tile can
  be corrected toward ground truth at specific locations without regenerating the whole tile. The first real test
  case is [`configs/corrections/raw/crooked-run-bridge.geojson`](configs/corrections/raw/crooked-run-bridge.geojson):
  the Norfolk Southern railroad bridge over Crooked Run, Warren County, VA — bridge span coordinates are the real
  OpenStreetMap-derived rail bridge nodes from this repo's own `avt.rail` pipeline, and the creek elevation is
  [USGS GNIS feature 1465471](https://geo.mytopo.com/feature/virginia/warren/stream/1465471/crooked-run). (No prior
  field-trace export of this data was found in this repo at the time this library was built — see `CHANGELOG.md`.)
  The live demo fetches its own copy at `docs/corrections/crooked-run-bridge.geojson` (GitHub Pages only serves
  `docs/`, so the canonical source copy under `configs/corrections/raw/` isn't reachable from the browser build).
- **`heightfieldToGeometry()` / `heightfieldToMesh()`** — builds a real displaced `THREE.BufferGeometry` (vertex Y
  actually at its sampled elevation, with computed normals), not a flat plane with a height texture.

```js
import { generateTerrain, carveRiver, importCorrections, heightfieldToMesh, TerrainLOD } from '@avioweave/terrain';

const hf = generateTerrain({ cols: 180, rows: 180, spacing: 3, seed: 3, amplitude: 35, ridge: 0.3 });
const river = carveRiver(hf, riverPathPoints, { width: 14, depth: 6, bankWidth: 16 });
const lod = new TerrainLOD(hf, [1, 2, 4, 8]);
const mesh = heightfieldToMesh(hf, myMaterial); // real three.js Mesh, real relief
```

Tests: `npm test` (Node's built-in test runner, 42 cases covering the heightfield, noise, generator, river
carving — including the no-z-fighting bank/water invariants — corrections import against the real Crooked Run
GeoJSON, LOD tiering, and mesh building).

## Status: pilot (v0.1.0, material-map pipeline)

Rule-based classifier, run on single boxes (1-4 km2). No trained model and no tile cutting yet. The example boxes are in
Warren County, Virginia (`configs/*.example.json`); nothing else in the code is specific to a place. The numbers below
come from [docs/PILOT.md](docs/PILOT.md) and are checked against OSM only, not against field ground truth.

| Material | How well it works |
|---|---|
| grass / forest / crop field | Good. NDVI plus texture and an NLCD prior; where NLCD decides, edges follow its 30 m cells. |
| roads, buildings | Only as good as OSM. From the image alone, roofs and pavement can't be told apart: downtown OSM building pixels came out 46% "asphalt lot" and 37% "concrete". |
| water | Weak for small water. Open, unshaded ponds: ~41-48% of OSM water pixels found (airport box). Shaded streams and culverts downtown: ~0-2%. |
| shadows in forest | Dark canopy gaps still show as gray "asphalt lot" blobs (about a dozen per 500 m crop). |

| Material map, downtown (no photo) | Material map, forested rural box (no photo) |
|---|---|
| ![Downtown material map](docs/pilot/downtown_material.png) | ![Forested rural material map](docs/pilot/rural_forest_material.png) |

## Rail layer: tracks, switches, yards and bridges (0.3.0)

`python -m avt.rail.run all configs/warren_rail.example.json <out dir>` searches the NAIP imagery along the open rail
maps (OpenStreetMap, FRA North American Rail Network) for individual tracks, and writes a **track graph**: every
track as a smooth centerline with its type (main, siding, yard, spur, crossover), switches with side and an estimated
turnout number, parallel-track groups, yards, level crossings and bridges, each marked `mapped`, `detected` or
`both`. Newly detected tracks are flagged for review, never silently trusted. Output: one `rail/graph.json` per
region plus one `rail.pmtiles` archive per map cell ([docs/FORMAT-rail.md](docs/FORMAT-rail.md)).

Manual corrections (0.5.0): `--corrections FILE` takes a GeoJSON file of hand-drawn or observed features (add,
confirm or delete track, join gaps, end-of-track bumpers, crossings, bridges, yards, how much a track is used); the
schema is in [docs/FORMAT-rail.md](docs/FORMAT-rail.md#corrections-input-manual--observed-features).

Warren County: 102 km of track, 56 switches, 2 yards, 21 bridges; 59% of mapped track confirmed in the imagery, 4
short new tracks kept for review, 9 manual corrections. Method, numbers and an honest accuracy check: [docs/RAIL.md](docs/RAIL.md).

![Material map of the Virginia Inland Port yard with the track graph drawn on it: eight tracks side by side and the switches of the yard ladder](docs/rail/rail_vip_yard_material_tracks.png)

### Signals and crossing safety (0.7.0)

`python -m avt.rail.run signals configs/warren_rail.example.json <out dir>` adds crossing warning devices from the FRA
crossing inventory, the signal territory of each line (FRA "track signaled"), and rule-based signals, whistle posts,
mileposts, derails and switch stands, each marked **confirmed** or **inferred** with its rule, inputs and confidence.
Rules are a data file per railroad or era; manual corrections can confirm, move, delete or add any of them. Output:
`rail/signals.json` and one `signals.pmtiles` per map cell. Method, Warren County numbers and what to correct:
[docs/SIGNALS.md](docs/SIGNALS.md).

![Schematic of the Front Royal area: tracks colored green where the FRA lists the track as signaled, orange where it does not, brown where it reports no train traffic; filled dots for confirmed crossing devices and signals, rings for inferred signals, whistle posts, mileposts and switch stands](docs/rail/signals_front_royal.png)

## Quick start

Python 3 (tested on 3.14), CPU only.

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m unittest discover -s tests            # offline checks, no network
.venv/bin/python -m avt.pipeline configs/front_royal_airport.example.json
```

The 1 km airport box downloads a ~35 MB NAIP crop (range reads, not whole files) plus OSM and NLCD extracts into
`data/`, and took under a minute on a desktop CPU. Outputs go to `out/`. Both folders are git-ignored.

For your own area, copy an example config and set `name`, `lat`, `lon`, `size_m` (or `"bbox": [west, south, east,
north]`) and `county_km2` (used only for the county size estimate). Open `out/<name>_preview.html` to slide the
material map over the photo. Keep the photo files local; they are inspection aids, not deliverables.

## Outputs and sizes

Per box, in `out/`:

| File | What it is | Downtown, 4.24 km2 | County estimate (560 km2) |
|---|---|---|---|
| `<name>_material_1m.png` | palette PNG, 1 byte/px, 12 classes | 472 KB | 62 MB (busiest box; rural boxes give 18-24 MB) |
| `<name>_material_2m.png` | same at 2 m (majority of 2x2) | 184 KB | 24 MB (rural 7-10 MB) |
| `<name>_tint_4m.webp` | color tint, 4 m, q70 | 74 KB | 9.7 MB (rural 5-7 MB) |
| `<name>_tint_8m.webp` | color tint, 8 m, q70 | 20 KB | 2.7 MB (rural 1.3-1.8 MB) |
| `<name>.report.json`, `<name>_sizes.json` | areas, OSM check, sizes | | |
| `<name>_preview.html`, `_photo_1m.jpg`, `_material_color_1m.png` | local preview only | | |

Likely county-wide range for a mostly rural county: 1 m PNG 20-30 MB, 2 m PNG 8-12 MB, 4 m WebP 7-9 MB, 8 m WebP ~2 MB.

Materials, in palette index order: shadow/unknown, grass/lawn, forest canopy, crop/field, bare soil, water, asphalt
road, asphalt lot, concrete, dark roof, light roof, gravel (`avt/classify.py`).

## Roads, road colors and painted markings (0.4.0)

Roads drawn at a class width in one gray, with idealized paint, look pasted on. `avt.roads_pipeline` measures each
road instead: starting from OSM centerlines (and runways/taxiways), it finds the real paved edges in the 0.3 m NAIP
image, re-centers the road, and stores a curved outline (Douglas-Peucker 0.3 m, then a Catmull-Rom spline through the
remaining points, with left/right widths), the pavement color every 5 m as a short color ramp, refined parking lots
and aprons, painted line runs (center, lane, edge and taxiway lines with their dash pattern) and painted symbols. The
symbols are matched against a shared shape catalog (avioweave-decals, private for now) so a stop bar, an arrow or an
airplane tiedown is stored as a reference to one shared shape, not as a new drawing; blobs nothing matches are
clustered into proposals for a person to review. Output: per-cell `cells/z11/<x>/<y>/roads.pmtiles` and
`markings.pmtiles` vector-tile archives for the map package (same path rule as the rail layer).

How it works, every threshold, the layer format and honest pilot numbers: [docs/ROADS.md](docs/ROADS.md). How the
sim could use it: [docs/SIM-ROADS.md](docs/SIM-ROADS.md).

**Sharper imagery (0.8.0).** In Virginia the roads step can also run on VBMP orthoimagery (VGIN, CC0): leaf-off, 1 ft
statewide and 3 in in some towns. `python -m avt.vbmp` finds, downloads and crops the tiles onto a box's NAIP grid.
Leaf-off 1 ft finds about three times NAIP's painted line length downtown and makes continental crosswalks findable;
3 in is what arrows and accessible-parking squares need. Numbers per marking class:
[docs/ROADS.md, section 6](docs/ROADS.md#6-sharper-imagery-virginia-vbmp-080).

![Detected road outlines, lots and markings drawn on the material map at the airport](docs/roads/airport_roads_material.png)

## Whole regions: cells for a sim

`avt.region` runs a whole county (or any boundary) and writes a tile pyramid split into per-layer
[PMTiles](https://github.com/protomaps/PMTiles) cell archives addressed by coordinates
(`cells/z11/<x>/<y>/material.pmtiles`), ready for an avioweave-maps collection such as [avioweave/maps](https://github.com/avioweave/maps)
([viewer](https://avioweave.github.io/maps/)). Format: [docs/FORMAT.md](docs/FORMAT.md).

```sh
AVT_CACHE=/scratch/avt python -m avt.region all configs/us-va-warren-county.region.json /path/to/avioweave-maps --workers 4
```

Imagery is streamed in small pieces and never written to disk; the cache holds only class rasters (about 0.2 MB per
km2 of z15 work tile) and is safe to delete afterwards. Warren County (564 km2, 741 work tiles) took 1 h 47 min with 6 workers on a shared home connection.

## Data sources and licenses

Every source this project uses or has checked, with its license, how it was verified, the credit line and how to
download it, is in [docs/sources/](docs/sources/README.md), grouped by federal, state, county, town and organization.
Nothing downloaded is committed. The current pipeline reads USDA NAIP (public domain), OpenStreetMap (ODbL) and
NLCD (public domain), so anything built with it must carry:

> Imagery: USDA Farm Service Agency, NAIP (public domain). Map data © OpenStreetMap contributors (ODbL,
> https://www.openstreetmap.org/copyright). Land cover: NLCD 2021, USGS / MRLC. The rail layer also reads US DOT
> FRA / FHWA data (BTS NTAD, public domain); the signals layer adds the FRA Highway-Rail Crossing Inventory (public
> domain). Inferred signals, signs and devices are placed by rule, not surveyed.

Boxes measured on VBMP imagery credit "Imagery: Virginia Geographic Information Network (VGIN), Virginia Base Mapping
Program (VBMP), CC0 1.0" instead of NAIP (see [docs/sources/state/vgin-vbmp.md](docs/sources/state/vgin-vbmp.md#orthoimagery)).

Set `AVT_USER_AGENT` to identify yourself to the Overpass API if you run many boxes.

## Privacy

Public files in this repo show aerial photos only of non-residential ground (forest, fields, the airport). Town and
rural examples are published as material maps only. Please keep to that if you contribute screenshots.
Addresses, parcels, owner names and labeled homes never go in public files either, even from open data; see
[docs/sources/README.md](docs/sources/README.md#privacy-rule).

## Layout

```
avt/fetch.py      NAIP crop via Planetary Computer STAC + COG range reads
avt/vector.py     OSM (Overpass) and NLCD rasters on the NAIP grid
avt/classify.py   12-class rules, water cue, majority filter, mode downsample
avt/render.py     palette PNGs, tint WebPs, preview page, sizes.json
avt/pipeline.py   one box end to end + OSM check
avt/rail/         rail layer: guide maps, straightened strips, track detector, track graph, cell archives, review images
avt/roads.py      road edges from NAIP profiles, spline outlines, color ramps, lots/aprons
avt/vbmp.py       Virginia VBMP orthoimagery: tile lookup, polite download, crop onto a box's NAIP grid
avt/markings.py   painted line runs, blob rules, catalog matching, unmatched candidates
avt/roadtiles.py  per-cell PMTiles (MVT) archives: roads and markings layers
avt/roads_pipeline.py, roads_review*.py   run / proposals / package commands, review overlays
scripts/          stats.py (feature percentiles), view.py (side-by-side crops into out/)
configs/          example boxes (Warren County, VA)
tests/            offline unit tests
```

## License

MIT, see [LICENSE](LICENSE). The data licenses above apply to anything you build from the data.
