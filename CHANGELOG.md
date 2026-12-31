# Changelog

## 0.9.0 (2026-12-31)

A real JS/three.js heightfield and terrain-generation library — this repo's first `src/` code and its first
demo. Previously this repo was data-only tooling (the `avt` Python pipeline below) plus unused field GeoJSON;
this release turns it into a working library, per the 2026-12-31 AvioWeave org audit.

- `src/heightfield.js`: `Heightfield`, a regular elevation grid with world-space origin/spacing, bilinear
  `sampleWorld()`, `minMax()`, `clone()`.
- `src/noise.js`: self-contained deterministic seeded value noise, fBm, and ridge noise (no runtime dependency).
- `src/generator.js`: `generateTerrain()` — procedural hills/valleys from layered fBm, with a ridge-sharpening
  blend.
- `src/rivers.js`: `carveRiver()` — cuts a V-shaped channel into the heightfield along a path, with blended banks
  and a strictly-downhill bed, instead of a flat water plane sitting on top of unmodified terrain (the z-fighting
  bug class this guards against). Returns `waterLevel()`/`bedLevel()` query helpers with a tested freeboard
  margin so a rendered water surface never pokes above the carved bank lip.
- `src/lod.js`: `TerrainLOD` / `decimateHeightfield()` — precomputed distance LOD tiers with shared edge vertices
  (no cracks between tiers).
- `src/corrections.js`: `importCorrections()` — blends GeoJSON Point/LineString field/survey features (an
  `elevation_m` property) into a heightfield with gaussian falloff, plus `lonLatToLocal()` for the WGS84-to-local
  projection.
- `src/mesh.js`: `heightfieldToGeometry()` / `heightfieldToMesh()` — a real displaced `THREE.BufferGeometry`
  (vertex Y at sampled elevation, computed normals); the only module with a `three` dependency.
- `configs/corrections/raw/crooked-run-bridge.geojson`: the first real correction-import test case — the Norfolk
  Southern railroad bridge over Crooked Run, Warren County, VA. Bridge span coordinates are the real
  OpenStreetMap-derived rail bridge nodes from this repo's own `avt.rail` pipeline output; the creek elevation is
  USGS GNIS feature 1465471. **Note:** the task that produced this release described a prior field-trace export
  already sitting at this path from an earlier session — a repo-wide search (including `git log --all`, other
  branches, and sibling worktrees) found no such file, so this GeoJSON was built fresh from the public sources
  above rather than fabricated or assumed.
- `docs/index.html` + `docs/demo.js`: a three.js demo (orbit camera, seed/relief/ridge sliders, river toggle,
  field-correction toggle, LOD-wireframe overlay toggle), full SEO (title/description/OG/Twitter/JSON-LD), and a
  real social-preview image (`docs/social-preview-3d.jpg`) showing actual carved-river terrain relief.
- `test/*.test.mjs`: 42 unit tests (Node's built-in test runner) covering the heightfield, noise, generator,
  river carving (including the no-z-fighting invariants), corrections import against the real Crooked Run
  GeoJSON, LOD tiering, and mesh building.
- `package.json`: `@avioweave/terrain`, MIT, `homepage`/`repository` set, `files`/`exports` scoped to
  `src/`+README+LICENSE. Publish-readiness only — not published.

## 0.8.0 (2026-12-29)

Sharper imagery for roads and markings: Virginia VBMP orthoimagery (CC0).

- `avt/vbmp.py`: find VBMP tiles for an area and year from VGIN's download tile index (`tiles`), download them one at a
  time from VGIN's public Box shares with SHA-256 sums and a size cap (`fetch`), and build a 4-band crop on an existing
  NAIP crop's grid (`crop`, or `--bbox` + `--crs` without one) so the roads step can run on it unchanged.
- Roads and markings on 6 in or sharper imagery: outlines and line runs read a 0.3 m block-averaged copy, paint blobs
  the full resolution; lane-dash width limit by pixel size; uint8 bands and a strip-wise paint background (a 1 km
  box at 0.15 m in about 1.5 GB).
- New rule: ladder and continental crosswalks that come out as one comb-shaped blob are cut across the road and
  counted (4+ bars 0.8-2.2 m apart, much brighter than the box's pavement) as `crosswalk-continental`.
- Rule fixes for all imagery: the most important road covering a blob gives its direction (arterial dashes are no
  longer "stop bars" of a crossing driveway); parking aisles and drive-throughs count as lots; blue squares must be
  about as bright as the pavement around them (shadows and dark blue cars are not). NAIP downtown: stop bars 22 to
  13, two-line crosswalks 4 to 2, stall lines 178 to 190, blue squares 1 to 0.
- Package: `crosswalk-continental` is packaged by default (82 % right on VBMP 2026 1 ft, 96 % on VBMP 2022 3 in);
  `isa-blue-box` only from imagery of 0.2 m or sharper (86 % on 3 in, 0 of 6 on 1 ft). The package credit line names
  the imagery each box was measured on (`naip.source` in `<box>.roads.json`).
- docs/ROADS.md section 6: method and by-eye results per marking class for NAIP 2025, VBMP 2026 1 ft and VBMP 2022 3 in.
- docs/sources: VBMP orthoimagery license (VGIN data-usage page: CC0) with flights, download and web-service details;
  USGS HRO / NAIP Plus evaluated (nothing sharper than NAIP for Warren County); Warren County and Front Royal
  publish no imagery of their own.

## 0.7.0 (2026-12-29)

Rail layer: signals and crossing safety, public facts first, then inference.

- `avt/rail/signals.py` (`python -m avt.rail.run signals ...`, also part of `all`): reads the full FRA Highway-Rail
  Crossing Inventory (current records, data.transportation.gov `m2f8-22s6`, public domain; contacts, narratives and
  private road names dropped) and OSM railway detail nodes, then places crossing device assemblies, home / approach /
  intermediate / dwarf signals, whistle posts, mileposts, derails, switch stands and yard limit signs. Every feature
  carries `status` (confirmed / inferred), `position`, `source`, `rule`, `confidence` (low / medium / high), `inputs`
  and `why`. Lines are `signaled` / `dark` / `unknown` from the FRA "track signaled" field at nearby crossings; no
  signals are drawn where no source says the track is signaled.
- Data-driven rules, one file per railroad or era: `configs/rail-signals/na-freight-generic.json` and
  `na-freight-dark.json` (no wayside block signals). Rule ids and references in `docs/SIGNALS.md`.
- Corrections (same GeoJSON file as the track corrections): new kinds `signal` and `wayside` (add / confirm / move /
  delete), `territory` (signal system per line), and crossing equipment counts plus `quiet_zone` on `crossing`. The
  graph stage ignores the new kinds.
- Output: `rail/signals.json`, `rail/signals.geojson`, `rail/signals.sha256` and the map-package layer `signals`
  (`cells/z11/<x>/<y>/signals.pmtiles`, layers `rail_signals` and `rail_territory`; docs/FORMAT-rail.md).
- Warren County, Virginia: 66 level crossings (63 with FRA records, 14 of them missing from the track graph), 116
  confirmed and 6 inferred crossing assemblies; Hagerstown District and the B-Line east of Front Royal signaled, the
  B-Line west dark (mostly out of service) per FRA, system (CTC/ABS) unknown; 4 confirmed signals (2 OSM, 2 on a
  cantilever seen on VBMP 2022 imagery) and 57 inferred; 34 whistle posts, 42 mileposts, 9 derails, 40 switch stands,
  all inferred.
- Sources: new `docs/sources/federal/fra-crossing-inventory.md` and `organization/mapillary.md` (evaluated: token and
  share-alike, manual follow-up); NTAD, OSM and VBMP pages updated.

## 0.6.0 (2026-12-29)

Whole-region runs and the AvioWeave maps format (docs/FORMAT.md, format 1).

- `avt.region`: classify a whole county (or any boundary) into a Web Mercator z/x/y class pyramid. Streams NAIP per
  z15 work tile (first internal overview, in memory only; nothing raw is stored), one Overpass extract and one NLCD
  grid per region, resumable with a progress log, parallel workers. Newest NAIP year first, older years fill gaps.
- Pyramid: finest level per area (z16 region, z17 named areas), coarser levels by 2x2 class majority down to z7;
  all-one-class tiles are omitted when a parent exists ("missing tile = use parent").
- Packaging: one PMTiles v3 archive per layer per cell, at `cells/z11/<x>/<y>/<layer>.pmtiles` (z11-z17) and overview
  cells `cells/z7/<x>/<y>/<layer>.pmtiles` (z7-z10), with cell bounds, SW corner, sources, licenses, legend and
  generator in the metadata. Adds the `pmtiles` dependency (BSD-3-Clause).
- OSM water multipolygon relations (rivers drawn as areas) now count as water; before, a river was a 15 m line buffer
  and most of the Shenandoah came out as gray pavement.
- Example region config: `configs/us-va-warren-county.region.json`.
- First collection: [avioweave/maps](https://github.com/avioweave/maps) (Warren County, Virginia), read by AvioWeave Sim.
  Its archives were written by this code before the release (commit 2a71f97) and their metadata still says
  `0.5.0`, the pre-release label; the cell writer shipped unchanged here as 0.6.0.

## 0.5.0 (2026-12-29)

Rail layer: manual corrections and track usage.

- `avt/rail/corrections.py`: a GeoJSON corrections input (`python -m avt.rail.run ... --corrections FILE`, or
  `corrections` in the config) with `kind` = track / switch / bumper / crossing / bridge / yard and `action` = auto /
  confirm / add / delete / join / set, plus `tracks`, `usage`, `source`, `observer`, `date`, `evidence`, `note`,
  `confidence`. Applied after detection and before the analysis; every feature's outcome is written to
  `graph.json` `corrections.applied`. `python -m avt.rail.corrections check FILE` validates a file. Schema in
  `docs/FORMAT-rail.md` (what drawing tools such as avioweave/trace export).
- Track graph format 1, additive fields: edge `usage` (active / light / disused / unknown), `observed`,
  `corrections`; node `bumper`, `observed`, `corrections`; edge `source: "observer"` for added track; cell archives
  carry `usage` / `observed` on `rail_edges` and `bumper` on `rail_nodes`.
- Warren County, Virginia: first corrections file (Baugh Drive industrial spur) confirms 10 edges, sets 2 bumpers,
  deletes 3 false detected edges; positions measured on NAIP 2025 (`docs/RAIL.md`).

## 0.4.0 (2026-12-29)

Roads, road colors and painted markings.

- `avt/roads.py`: paved edges measured across every OSM road and taxiway from 0.3 m NAIP profiles (canopy and
  junction stations skipped), re-centered, simplified (Douglas-Peucker 0.3 m) into centripetal Catmull-Rom splines
  with per-control-point half-widths and a reported fit error; pavement color every 5 m as a run-length ramp with
  paint, shadow and car outliers dropped; surface guess relative to the box; parking lots and aprons refined from the
  image-only classes.
- `avt/markings.py`: line runs (center dashed / solid / double yellow, lane and edge white, taxiway centerline and
  edge) as parametric runs along the fitted road; stop bars, crosswalks, parking stall lines and hold lines by rule;
  other paint blobs matched to the avioweave-decals catalog (arrows, STOP/ONLY, accessible-parking blue square,
  tiedown tees); unmatched blobs clustered across boxes into review-only proposals. Only stall lines, tiedowns,
  accessible-parking squares and hold lines go into the package by default; road arrows, stop bars, crosswalks and
  words were right about 1 time in 10 at 0.3 m and stay experimental (`package --all-symbols`).
- `avt/roadtiles.py`: per-cell, per-layer PMTiles archives (`cells/z11/<x>/<y>/roads.pmtiles`, `markings.pmtiles`) of Mapbox Vector Tiles (`roads`: road_surface,
  road_center, road_color, paved_area at z12-z16; `markings`: marking_line, marking_symbol at z16) with stable
  feature ids across tiles and cells, plus an index fragment for the map package.
- `docs/ROADS.md` (method, thresholds, format, pilot accuracy), `docs/SIM-ROADS.md` (proposal for the sim),
  `docs/sources/federal/fhwa-mutcd.md` and source-page updates (NAIP, OSM, FAA, VGIN).
- New dependencies: `mapbox-vector-tile`, `pmtiles`.

## 0.3.0 (2026-12-29)

Rail layer (`avt/rail`, `python -m avt.rail.run`): railroad track detection in NAIP guided by open rail maps.

- Guide maps: OSM railways (Overpass), FRA North American Rail Network lines and nodes, FRA crossing inventory and
  FHWA NBI (BTS NTAD, public domain); search corridors 40 m each side, wider in yards.
- Straightened 0.3 m NAIP strips along each corridor (range reads, cached locally with a size cap, never published).
- Track detector: a cross-section template learned from the region's mapped tracks, along-track averaging at small
  slopes (finds tracks that diverge), NDVI and shadow gates, peak linking into track curves.
- Track graph: mapped graph confirmed by detection, new tracks spliced in at switches (side, diverging angle,
  turnout number estimate), parallel groups, sidings, crossovers, yards, level crossings, bridges (OSM tags, FRA
  "RR Over", river crossings); new tracks flagged for review; unconnected detections kept as candidates only.
- Output: `rail/graph.json`, `rail/tracks.geojson` and one `rail.pmtiles` (MVT) archive per z11 cell with stable
  edge, node and portal ids (`docs/FORMAT-rail.md`); review overlays on material maps (`docs/rail/`).
- Warren County, Virginia results and accuracy: `docs/RAIL.md`.

## 0.1.1 (2026-12-29)

Documentation: data sources and credits.

- `docs/sources/`: one page per publisher, grouped by federal (USDA NAIP, USGS 3DEP, USGS/MRLC NLCD, FAA NASR and
  advisory circulars, US Census, NPS National Register, US DOT NTAD), state (VGIN Virginia Base Mapping Program),
  county and town (Warren County and Front Royal, VA: evaluated, no reuse terms, not used) and organization
  (OpenStreetMap, Overture Maps, Microsoft). Each page gives the license and how it was verified, the credit line,
  download steps, fields used, gaps and privacy notes; the index adds an "Evaluated, not used" list, the privacy rule
  and a checklist for adding a source.
- VGIN statewide vector layers verified as CC0 1.0 (item ids recorded); address points and parcels are documented as
  internal-only.
- `docs/DATA.md` is now a pointer to `docs/sources/`; `docs/sources/check_links.py` checks relative links in the docs.

## 0.1.0 (2026-12-29)

First public release: the NAIP material-detection pilot.

- `avt` package: NAIP 4-band crop via Planetary Computer range reads, OSM (Overpass) and NLCD rasters, a 12-class
  rule-based classifier with a water cue and 3 x 3 majority filter, palette PNG (1 m, 2 m) and color tint WebP
  (4 m, 8 m) outputs, a local preview page, size and OSM-agreement reports.
- Example configs for four boxes in Warren County, Virginia; pilot results in `docs/PILOT.md`, sources in `docs/DATA.md`.
- Offline unit tests (`tests/`).
- Known weak spots: roofs vs pavement from the image alone, small or shaded water, forest shadows.
