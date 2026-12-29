# Changelog

## 0.1.0 (2026-12-29)

First public release: the NAIP material-detection pilot.

- `avt` package: NAIP 4-band crop via Planetary Computer range reads, OSM (Overpass) and NLCD rasters, a 12-class
  rule-based classifier with a water cue and 3 x 3 majority filter, palette PNG (1 m, 2 m) and color tint WebP
  (4 m, 8 m) outputs, a local preview page, size and OSM-agreement reports.
- Example configs for four boxes in Warren County, Virginia; pilot results in `docs/PILOT.md`, sources in `docs/DATA.md`.
- Offline unit tests (`tests/`).
- Known weak spots: roofs vs pavement from the image alone, small or shaded water, forest shadows.
