# Proposal: how AvioWeave Sim could draw roads, road colors and markings

Status: proposal only. Nothing in the sim changes with this release; the map-package loader is being built on the
sim's `feature/material-map` branch by another helper, and this page is input for that work.

## What the sim draws today

Road ribbons from OSM (or county) centerlines with a width per class, draped on the drawn terrain, with lane and
one-way arrows drawn procedurally, and only near the camera. From the plane the ground shows no roads, and up close
every road has the same gray and the same idealized paint. That is the "roads don't belong" gripe.

## What the map package now offers (per cell, see docs/ROADS.md)

| Archive / layer | Geometry | Use in the sim |
|---|---|---|
| `roads` / `road_surface` | polygon per road segment, spline-smoothed real edges | the paved shape, instead of class widths |
| `roads` / `road_center` | line, `hw` = half width | lane math, vehicles, the existing ribbon code |
| `roads` / `road_color` | line pieces with `rgb` every few meters | tint the asphalt/concrete texture per stretch |
| `roads` / `paved_area` | parking lots and aprons | fill lots and aprons with pavement (today: grass) |
| `markings` / `marking_line` | line runs with `style`, `dash`/`gap`, `s0`, `phase` | draw only the paint that is really there |
| `markings` / `marking_symbol` | points with `cid`, `rot`, `scale`, `sx`, `sy`, `color` | instanced decals from the avioweave-decals catalog |

## Suggested drawing order (one possible design)

1. **Far (plane at altitude, free view far):** no extra geometry. Bake `road_surface` + `paved_area` into the
   terrain's material texture at load (they are already in the material classes at 1-2 m), and use `road_color` as a
   per-texel tint so roads keep their real shade from the air.
2. **Mid (low flight, z15):** add `road_surface` polygons as one merged, draped mesh per tile with the color ramp in a
   vertex attribute (one draw call per tile); lines as merged ribbons (`createLineRuns` from avioweave-decals, one
   draw call per paint color).
3. **Near (car, taxiing, z16):** add `marking_symbol` instances with `createDecalLayer` (one BatchedMesh per paint
   material, so all white arrows, words and stall lines of a tile are one draw call), plus the wear/wet presets
   following the sim's weather.

Everything stays streamed per tile around the camera (sim rule: no county-wide layer), and every layer gets its own
ring radius and cap.

## Stitching across tiles and cells

Every feature piece carries the same MVT `id` (a stable hash of `fid`) in every tile and cell it touches. The sim
can either draw pieces as they are (they overlap by the 64-unit tile buffer, which hides seams) or group pieces by
`id` to rebuild one line. Dash phase: at a point that is `d` ground meters along a piece, the dash pattern position is
`(s0 + d - phase) mod (dash + gap)`.

## Drape and depth

The sim uses a logarithmic depth buffer, which ignores `polygonOffset`. Pass `lift` (3-5 cm) to the decal and line
builders, and drape on `terrain.drawnHeight()` like the existing road ribbons. Bridges: use the existing deck lookup
(`terrain.height(e, n, hint)`) for points on bridge segments.

## Where the data is weak (decide per layer)

- Roads under tree canopy were not measured (the outline falls back to the OSM width there; `measured = 0` on the
  whole segment if too little was visible).
- Marking detection is incomplete (docs/ROADS.md has the numbers): the sim should keep its procedural lane paint as a
  fallback for roads without `marking_line` features, at least until coverage improves.
- Runway paint is not in these layers on purpose: the sim already draws it from FAA NASR data.
