# Changelog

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
