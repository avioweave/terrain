# Audit (2027-01-01)

Scope: verify the live Pages demos work with no console errors, verify real test coverage
(both the JS heightfield library and the Python `avt` pipeline), and check whether `surfaces`
and `buildings` actually use this repo correctly. Fresh clone, fresh checkout, nothing taken on
trust from prior session notes or this repo's own README claims.

## What was verified live

- **Live demo, `docs/index.html`** (https://avioweave.github.io/terrain/): CDP console/error
  hook attached before first paint, reloaded clean — zero console errors. Renders a real 3D
  heightfield (180x180 grid, 64,082 triangles, a visibly carved river channel), Seed/Relief/
  Ridges sliders and River/Field-correction/LOD-wireframe checkboxes all present and wired to a
  working "Regenerate" button.
- **Live demo, `docs/materials.html`** (the material-map pipeline gallery, reachable from the
  same Pages root): same clean console check, renders the photo-vs-material-map comparison.
- **JS unit tests**: `npm test` (Node's test runner) — 42/42 pass on a fresh `npm install`
  (heightfield get/set/clone/bounds, deterministic seeded noise, ridge sharpening, river carving
  with the documented no-z-fighting invariants, LOD tier decimation with shared edge vertices,
  GeoJSON correction import against the real Crooked Run field data, geometry/mesh building).
- **Python tests**: `python -m pytest tests -q` — 65/65 pass once `requirements.txt` (scipy,
  shapely, rasterio, etc.) is actually installed. Note for future audits: a bare `pip install
  pytest` without `-r requirements.txt` makes all 6 `tests/test_*.py` modules fail to *collect*
  (`ModuleNotFoundError`), which looks like a broken test suite but is only a missing-deps step —
  always `pip install -r requirements.txt` first.
- No `TODO`/`FIXME`/`HACK`/`XXX` markers in `docs/lib/` (the shipped JS library).

No bugs found in either the JS library or the Python pipeline. Nothing was changed — there was
nothing broken to fix.

## Consumer audit: do `surfaces` and `buildings` actually use this repo correctly?

- **`surfaces` — yes, verified correct.** `surfaces/src/surfaces.js` defines `TERRAIN_CLASSES`,
  a 12-entry array that mirrors `avt/classify.py`'s `MATERIALS` list **exactly** — same 12 names
  (`shadow/unknown`, `grass/lawn`, `forest canopy`, `crop/field`, `bare soil`, `water`,
  `asphalt road`, `asphalt lot`, `concrete`, `dark roof`, `light roof`, `gravel`), same order,
  same indices (0-11). Each class maps to the real ground surface `surfaces` draws for it (e.g.
  `forest canopy` -> `forest-floor`/`pine-needles`). This is a genuine, correctly-wired
  integration between the two repos, not a coincidence of similar names — checked the raw class
  lists in both files side by side.
- **`buildings` — no JS/runtime integration, and that's correct, not a gap.** `buildings` has no
  heightfield/elevation-sampling code at all (`grep` for `elevation`/`getHeight`/`sampleHeight`/
  `terrainHeight` in its `src/` and `docs/src/` returned nothing). This matches how `sim` (the
  actual consumer of both repos in the live product) places terrain: `sim/web/js/terrain.js` is
  a quadtree tile streamer reading pre-baked int16 height grids built from real **USGS 3DEP DEM**
  data (`sim/build/terrain.py`), not this repo's procedural `generateTerrain()`/`carveRiver()`.
  `buildings` doesn't need to call into this repo's heightfield API because sim's own DEM-backed
  terrain is the one ground-truth elevation source buildings are placed against; this repo's JS
  heightfield library is an independent, standalone piece (confirmed by its own README: "the
  piece the material-map pipeline above doesn't cover"), not a shared dependency buildings/sim
  are supposed to route through.
- **`sim` does genuinely consume this repo's Python pipeline output**, beyond what the task asked
  to check, confirming the README's "first consumer is AvioWeave Sim" claim is real and not
  stale: `sim/web/js/material.js` reads this repo's `material.pmtiles` format (same 12-class
  legend) by coordinate-addressed cell archives, and `sim/build/railnet.py` /
  `sim/build/static_site.py` read the `rail/graph.json` this repo's `avt.rail.run write` produces.

**Conclusion:** both named consumer relationships check out. `surfaces` is correctly and
verifiably wired to this repo's material classes; `buildings` correctly has no dependency on
this repo because it doesn't need one (sim's DEM terrain, not this repo's procedural heightfield,
is what buildings sit on). No "unmigrated consumer" gap was found — this repo's own
"first consumer is AvioWeave Sim" README claim was re-verified against `sim`'s actual source,
not just trusted.

## For Lewis's decision

1. **The JS heightfield library (`@avioweave/terrain`, procedural `generateTerrain()`/
   `carveRiver()`/`TerrainLOD`) has no real consumer anywhere in the org today.** It's solid
   (42 tests, a clean live demo) but stands alone: `sim` uses real DEM elevation data instead of
   procedural noise, which is the right call for a sim built on one real county's actual
   topography rather than a fictional landscape. If there's a future plan to use this library
   (a new fictional region, a procedural filler zone outside DEM coverage, LOD-blending with real
   data at the edges), that's worth deciding explicitly rather than leaving the library's role
   ambiguous — flagging it here as an open question, not a problem.
2. **Python deps drift risk**: `requirements.txt` pins `rasterio==1.5.2`, `shapely==2.2.0`,
   `scipy==1.18.1` etc. with no CI currently re-installing and re-running `pytest` on a schedule
   (checked: no `.github/workflows` in this repo). Not touched in this audit since it's out of
   scope, but worth knowing the test suite's real health depends on someone periodically
   reinstalling and re-running it by hand, as this audit just did.
