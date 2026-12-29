# Roads, road colors and painted markings (0.4.0)

Lewis's gripe: flying over the terrain, the roads look like they don't belong. Class-width ribbons in one gray, with
idealized paint, sit on top of a ground that has real shapes and real colors. This step measures each road's real
paved edges, its color every few meters and the paint that is actually on it, and stores them as small vector layers
next to the material map.

```sh
# after avt.pipeline has fetched a box (NAIP crop, OSM, NLCD, image-only classes in data/)
python -m avt.roads_pipeline run front_royal_airport --data data --out out/roads --decals ../avioweave-decals
python -m avt.roads_pipeline proposals front_royal_airport front_royal_downtown --data data --out out/roads --decals ../avioweave-decals
python -m avt.roads_pipeline package front_royal_airport front_royal_downtown --data data --out out/roads --package out/package
python -m avt.roads_review_run front_royal_airport --data data --out out/roads --dest out/review          # material-map overlay
```

`--decals` points at a checkout of **avioweave-decals**, the shared shape catalog (currently private; without it the
symbol matching step is skipped and every symbol blob is reported as unmatched).

## 1. Road outlines

Code: `avt/roads.py`.

- **Start:** every drivable OSM `highway` way (driveways and private service roads skipped) and every OSM runway,
  taxiway and taxilane, clipped to the box. Nominal widths per class (`NOMINAL_WIDTH_M`; OSM `width` or `lanes` win)
  only size the search window and serve as the fallback.
- **Profiles:** stations every 1 m along the centerline; at each, NAIP is sampled every 0.15 m (half a pixel) on a
  line perpendicular to the road, out to +-(1.1 x nominal + 4 m).
- **Edges:** from the center, walk outward while the surface stays "the same pavement" as the road center: NDVI below
  max(0.12, center + 0.08), not more than 45 brighter (a concrete sidewalk is), not more than 25 more colorful (soil,
  gravel shoulders); yellow paint always counts as pavement. Gaps up to 0.6 m (paint, a manhole cover, part of a car)
  are bridged. A station is **not measured** when the road center is under tree canopy (center NDVI > 0.25) or when
  another road's centerline is within reach (a junction).
- **Smoothing:** half-widths per side get a rolling 70th percentile over 15 m (parked cars only ever make a road look
  narrower), the center is moved to the middle of the measured edges (rolling median over 25 m, at most 3 m), and gaps
  are interpolated. A segment with fewer than 15 % measured stations keeps the OSM line and nominal width and is
  flagged `measured: false`.
- **Simplify and curve:** Douglas-Peucker on the re-centered line with **0.3 m** tolerance (one NAIP pixel); if the
  centripetal Catmull-Rom spline through the remaining points strays more than 0.6 m from the measured center, refit
  at 0.15 m. Stored per segment: control points (`ctrl`), left/right half-width at each control point (`hw`), and the
  fit error against the measured center (`fit_rms_m`, `fit_max_m`). Edges are the spline offset by the interpolated
  half-width.
- **Lots and aprons:** OSM `amenity=parking` and `aeroway=apron` polygons, refined with the image-only pavement
  classes (1 m) inside a 6 m buffer, Douglas-Peucker 0.5 m and two rounds of Chaikin smoothing. If the refined area is
  below 0.5x or above 1.6x the OSM area, the OSM polygon is kept (`refined: false`). Lots missing from OSM are not
  found.

## 2. Road color profile

Every **5 m** along a segment: the median RGB of interior pavement pixels (inside the measured edges minus 0.5 m, low
NDVI, not under canopy) after dropping outliers: paint (brighter than the segment median + max(25, 3 MAD) or
yellower than usual), shadow (darker than 0.6 x the segment median) and cars (more colorful than the median + 20).
Bins with fewer than 15 good pixels take their neighbor's color. The bins get a 3-bin (15 m) running median, then are stored as a run-length
ramp: a new change point only when the color moves by 10 or more (RGB distance). Also stored: the segment median and a
surface guess (`asphalt-fresh`, `asphalt`, `asphalt-faded`, `concrete`) from its luminance *relative to the median road
of the box* (< 0.8 fresh, < 1.12 asphalt, < 1.3 faded, above that concrete unless colorful). Absolute thresholds failed:
the downtown image strip is about 50 % brighter than the airport strip, and an absolute rule called 468 of 498
downtown segments concrete. The values are NAIP's, not calibrated color: NAIP is
balanced per image strip, so compare roads within a region, not against a paint chart.

## 3. Painted markings

Code: `avt/markings.py`; shape catalog and matcher: avioweave-decals.

**Resolution, honestly.** NAIP here is 0.3 m per pixel. A 4-6 in (10-15 cm) line covers a third to half of a pixel;
it still shows because paint is much brighter (or yellower) than asphalt, but its width cannot be measured. A double
yellow center line (two 4 in lines and a 4 in gap, 12 in in all) is one or two pixels: it is called double only when
the paint profile is at least 0.4 m wide, and flagged low confidence. Symbols of about 1.5 m are about 5 px: the blue
square of an accessible space can be found, the wheelchair inside it cannot; yield triangles (2 x 3 px), bicycle
symbols (3 x 6 px) and painted tiedown anchor rings are not attempted.

**Line runs** (parametric, along the fitted road, never pixel shapes). On the same 1 m profiles: paint = brighter than
the road center by 25 (and not colorful) or yellower by 12 with green above blue (red cars fail that). Only the road interior is
searched (0.1 m inside the measured edges, so a bright curb is not a line). Offsets where paint appears in at least
15 % of usable stations become candidate lines. A candidate is dropped when its paint is wider than 0.9 m (cars,
patches). The hits along the road decide the pattern: fill >= 50 % (or >= 30 % with runs of 6 m or more, a solid line
hidden by cars) is solid; dashes 1.8-5 m long that repeat 12.2 m later at least 35 % of the time are a broken line
(10 ft / 30 ft, MUTCD 3A.06); shorter repeating dashes are dotted (3 ft / 9 ft). Yellow away from the center of a
two-way road is dropped (curb paint, soil), except as the left edge line of a one-way road. Double yellow needs a paint
width of at least 0.55 m. Color comes from the median yellowness of the hits (>= 5 = yellow; taxiways are always yellow).
Styles map to the catalog's `line_styles`: center dashed / solid / double yellow, lane solid / dashed / dotted white,
edge white, taxiway centerline and edge. Each run stores its offset from the fitted center, start/end along the
segment, pattern, dash phase, presence, fill and a confidence. Runway paint is skipped: AvioWeave Sim already draws it
from FAA data.

**Blobs.** A 2-D paint mask over all road outlines, lots and aprons (background = 3 m block median of the pavement)
is split into connected blobs. Dropped: tiny (< 0.25 m2), inside a runway, larger than 40 m2 or 30 m, solid compact
blobs >= 3 m2 (cars, roofs), solid blobs > 5 m2 on aprons (parked airplanes), and pieces lying on an already detected
line run. Rules then handle the parametric markings:

- 3+ bars parallel to the road, side by side across it 0.8-2.2 m apart and at the same place along it:
  `crosswalk-continental` (stretched to the spread);
- transverse bars: a pair 1.8-4.5 m apart = `crosswalk-standard`; on a taxiway (>= 4 m) = `hold-short-pattern-a`;
  otherwise `stop-bar` only if white, 2.7 m or longer, 0.3-0.9 m wide, solid, off the curb and within 35 m of a
  segment end (stop lines sit at intersections);
- thin bars 3.5-7.5 m long inside a parking lot: `parking-stall-line`; a row of stall lines joined by a painted row
  line (one comb-shaped blob) is rotated level, the row line removed and the teeth kept as stall lines.

**Catalog match.** Everything else (0.3-14 m2) is matched against catalog items: roads and lots try the white arrows
and STOP/ONLY/word block (only for white paint), blue blobs try `isa-blue-box`, aprons try `tiedown-tee`, taxiways try
nothing. The matcher renders each candidate the way the detector sees it, at the road bearing and its reverse
(+-10 degrees) or at all bearings in lots, at scales 0.67-1.5, and compares by soft IoU. Before matching, a road blob must
look like a lane-use arrow: on the road, off the curb, within 60 m of an intersection, 2.4-8 m long, aligned with
traffic within 20 degrees, at least 0.8 m2, at least 0.75 m wide and made of strokes (fill <= 0.55). A match needs
score >= 0.75 on roads, 0.8 in lots and 0.45 on aprons (where only one shape is possible), and a lead of 0.06 over the
next shape. Output:
`{catalog_id, x, y, bearing, scale, stretch_x, stretch_y, color, confidence}`.

**Dedupe: few shapes, reused.** Nothing new is added on the fly. Unmatched blobs keep a rotation-normalized 24 x 24
descriptor; `proposals` clusters them across all boxes (same shape within 15 % size, similarity >= 0.85, mirror and
180-degree flips allowed) and writes clusters with 3 or more members to `new-shape-proposals.json` for a person to
review. A proposal becomes a catalog entry only when someone draws it from a published specification in
avioweave-decals.

## 4. Map package layers

Code: `avt/roadtiles.py`. Following the map-package format (docs/FORMAT.md on the map-package branch: one
region-neutral cell = one z11 Web Mercator tile, one archive per layer per cell at `cells/z<cell zoom>/<x>/<y>/<layer>.pmtiles`,
the same rule the rail layer uses), each touched cell gets two PMTiles archives of Mapbox Vector Tiles (extent 4096,
gzip, 64-unit buffer), in the same z/x/y pyramid as the raster layers. The archive metadata carries the map-package
keys (`format_version`, `layer`, `layer_version`, `encoding` `mvt-gzip`, `cell` with bounds, SW corner and name,
`zoom_range`, `zooms`, `missing_tile`, `license`, `attribution`, `generator`); `format` stays `pbf` as in the rail
layer and the package id is in `map_format`.

`cells/z11/<x>/<y>/roads.pmtiles` (z12-z16; coarser zooms keep fewer classes and simplify by 1.5 tile units)

| layer | geometry | properties |
|---|---|---|
| `road_surface` | polygon | `fid`, `class`, `surf`, `measured` (0/1), `w` (median width m) |
| `road_center` | line | `fid`, `class`, `hw` (median half-width m) |
| `road_color` | line pieces (z15+) | `fid`, `class`, `rgb` (0xRRGGBB), `hex`, `s` (start, m along the segment) |
| `paved_area` | polygon (z14+) | `fid`, `kind` (`parking` / `apron`), `refined` |

`cells/z11/<x>/<y>/markings.pmtiles` (z16). By default only the symbol types that held up by eye (section 5) are written:
`parking-stall-line`, `tiedown-tee`, `tiedown-anchor`, `isa-blue-box`, `hold-short-pattern-a`. Road arrows, stop bars,
crosswalks and words stay in `<box>.roads.json` for review; `package --all-symbols` writes them too.

| layer | geometry | properties |
|---|---|---|
| `marking_line` | line | `fid`, `segment`, `style` (catalog line style), `color`, `dash`, `gap`, `phase`, `s0` (ground meters from the run start to this piece), `conf` |
| `marking_symbol` | point | `fid`, `cid` (catalog id), `rot` (compass bearing of the item's forward axis), `scale`, `sx`, `sy` (stretch), `color`, `conf`, `src` (`catalog` / `rule`) |

Class ids: `fid` is `w<OSM way id>` for roads, `a<id>` for aeroways, `p<id>` / `r<id>` for lots and aprons, `L…` / `M…`
for markings. Every piece of a feature carries the same MVT `id` (first 53 bits of SHA-1 of `fid`) in every tile and
cell, so pieces stitch across edges. The archive metadata holds `vector_layers`, the attribution
("© OpenStreetMap contributors (ODbL); USDA NAIP (public domain)"), the cell id, the layer name and
`layer_format_version` 1. `package` also writes `roads-layers.json`, an index fragment (`layers.roads`,
`layers.markings`, per-cell files, bytes) for the map-package `index.json`. The human-readable cell name (`cell.name`) comes
from the map-package writer when its cell module is present; otherwise `n<lat>_w<lon>_z11-<x>-<y>` from the cell's
south-west corner.

## 5. Results on the pilot boxes

Run of 2026-12-29 (catalog avioweave-decals 0.1.0). "By eye" means a person checked random samples on private photo
overlays (non-residential areas only); those counts are small and rough.

| | downtown (Front Royal) | rural (Warren County) | airport (Front Royal, FRR) |
|---|---|---|---|
| road segments / length | 498 / 73.3 km | 10 / 5.9 km | 19 / 5.3 km |
| length with measured edges | 26.0 km (35 %) | 1.9 km (32 %) | 2.7 km (51 %) |
| spline fit to measured center (median RMS / 90th pct max) | 0.13 m / 0.61 m | 0.13 m / 0.46 m | 0.19 m / 0.79 m |
| spline control points per km | 78 | 86 | 58 |
| color ramp change points per km | 34 | 29 | 22 |
| surface guess (segments) | asphalt 371, faded 79, fresh 48 | concrete 4, fresh 4, asphalt 2 | asphalt 15, faded 3, fresh 1 |
| lots / aprons refined | 36 of 63 lots | none | 1 of 1 apron |
| line runs | 119 runs, 4.6 km | 13 runs, 0.6 km (center dashed yellow) | 32 runs, 2.4 km (taxiway centerline 17, edge 5; road double yellow 10) |
| symbols written to the package | 178 stall lines, 1 blue square | none | 12 tiedown tees |
| experimental road symbols (not packaged) | 22 stop bars, 4 crosswalks, 15 arrows, 1 STOP | none | none |
| unmatched blobs kept as candidates | 11,664 | 340 | 199 |
| run time (one CPU core) | 109 s | 49 s | 11 s |

What held up by eye:

- **Edges and outlines.** Where a road is measured, the outline follows the pavement within about 1 m on the airport
  taxiways, the downtown arterials and the rural road. Most unmeasured length is under tree canopy (residential
  streets) or in junctions; there the OSM line and nominal width are kept, so those roads look as they did before.
- **Lots and aprons.** The refined apron outline matches the pavement closely; refined lots follow the paved area,
  27 downtown lots kept their OSM shape.
- **Line runs.** Airport taxiway centerlines and taxilane lines are drawn on the painted lines. On roads, center and
  lane lines are found only on part of the length: about 4.6 of 26 measured downtown km get a line. The dash checks
  (paint width, 40 ft repetition) were added because a first version drew a yellow "center line" on most residential
  streets (curbs, soil, cars); recall was traded for precision on purpose.
- **Parking stall lines:** about 19 of 24 random samples sit on a real stall line (~80 %); misses are cars and bare
  pavement. Recall is low: the lots visibly hold several times more stall lines than were found.
- **Airplane tiedowns:** the 12 tees sit in the three tiedown rows of the apron. A single painted tee is 2-4 px, so
  each one cannot be confirmed separately; spots under parked airplanes are not found.
- **Road symbols (arrows, stop bars, crosswalks, words): not good enough.** In 24 random downtown samples only about
  2-3 sat on the marking they were labeled as; the rest were lane-line dashes, cars, curbs or bare pavement, while
  real crosswalks and arrows nearby were missed. At 0.3 m an arrow is a few pixels wide and looks like a dash or a
  car's windshield. These are kept out of the package (above). Better imagery (VBMP orthoimagery, 0.15 m) or a trained
  detector would be the next step.
- **Unmatched candidates and proposals.** Clustering 3,086 symbol-like unmatched blobs from the three boxes gives 528
  clusters; the 40 largest are in `new-shape-proposals.json`. At 0.3 m most are car and roof fragments, so none was
  added to the catalog.

Map package size for the three pilot boxes (two cells): roads 747 KB, markings 32 KB (PMTiles, gzip MVT). Downtown is
most of it (669 KB of roads in its cell), so a town-heavy cell is around 0.7 MB and a rural cell well under 0.1 MB.

Images (material map, no photo):

![Airport: road and taxiway outlines, taxiway lines, apron outline and tiedowns on the material map](roads/airport_roads_material.png)

![Downtown: measured road outlines, line runs and lots on the material map](roads/downtown_roads_material.png)

![A downtown lot: stall lines on the material map](roads/downtown_lot_roads_material.png)

![Rural road: measured outline and center line on the material map](roads/rural_roads_material.png)

## Privacy

Public images of this step are drawn on the material map, never on the photo. Photo overlays are made only for
non-residential crops (the airport, the commercial downtown core) and stay in a private review folder. The layers
carry no names, addresses or photos; driveways and private service roads are skipped.
