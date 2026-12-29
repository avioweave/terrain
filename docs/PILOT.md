# Pilot step 1: NAIP material detection (offline, no sim changes)

Run: `python -m avt.pipeline configs/front_royal.example.json` (any bbox or lat/lon + size_m works; the Warren County
numbers appear only in `configs/*.example.json`). Setup: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`.

Pipeline: NAIP crop (0.3 m) -> average to 1 m grid -> rules (NDVI, brightness, chroma, local texture, NLCD prior) ->
OSM overrides for non-vegetated pixels (roads, buildings, parking, water). Canopy over a road stays "forest".
12 classes: shadow/unknown, grass/lawn, forest canopy, crop/field, bare soil, water, asphalt road, asphalt lot, concrete,
dark roof, light roof, gravel. Rules only; no trained model, no cloud services.

## Sizes (outputs in `out/`, not committed)
Warren County extrapolation = bytes x 560 km2 / box area. Real county totals will differ (more forest compresses better,
towns worse), so treat these as rough.

| Output | Downtown 4.24 km2 | County estimate |
|---|---|---|
| material index PNG 1 m | 596 KB | ~79 MB |
| material index PNG 2 m | 203 KB | ~27 MB |
| color tint WebP 4 m (q70) | 74 KB | ~9.7 MB |
| color tint WebP 8 m (q70) | 20 KB | ~2.7 MB |

Airport box (1.06 km2, mostly forest and field): 57 KB / 21 KB / 9 KB / 2 KB, i.e. 30 / 11 / 4.9 / 1.3 MB county-wide.
Note the downtown box is the busiest part of the county, so the county-wide PNG figures are likely overestimates.
The box is 4.24 km2 rather than 4.00 because the WGS84 box maps to a slightly larger UTM envelope.

## Check against OSM (image-only classifier, no OSM priors, so the check is not circular)
Percent of pixels inside the OSM mask assigned to each class, downtown (the fused map uses OSM for these classes, so its
own agreement is not reported):

| OSM class | pixels | main outcomes |
|---|---|---|
| road (buffered centerline) | 458k | asphalt 70.8, concrete 12.4, gravel 5.9, forest 8.8 (canopy overhang), grass 1.5 |
| building | 238k | asphalt-lot 45.9 (dark roofs read as pavement), concrete 37.2, gravel 11.7 |
| water | 7.9k | forest 61.1, grass 18.3, lot 13.9, **water only 2.1** |

Airport box: road asphalt 58.9 / forest 25.1 / water 9.6; building concrete 44.5 / lot 27.2 / water 9.5;
water: water 45.2, forest 31.8.

## Honest problems
- The 2025 NAIP is bright and low-contrast; asphalt reads as mid-light gray (median brightness 0.7), so asphalt versus
  concrete versus roof is not separable by color alone. Image-only, roofs are indistinguishable from pavement; the fused map
  gets roofs only from OSM footprints (missing or misaligned footprints become pavement or concrete).
- Water is weak: small, shaded or tree-covered ponds and streams are missed, and a few dark tree shadows turn into blue
  specks. Image-only recall for OSM water is 2% downtown. Only open, unshaded water is reliable (airport pond: ~45%).
- OSM road masks use a width-by-class buffer, so they include sidewalks and verges (that is why 'road' agreement stops near
  70%); lanes are not modelled.
- NLCD is 30 m, so the airport's forest/crop boundaries show as 30 m blocks (visible in the full airport crop, where
  grass at the south edge was painted forest or crop).
- Speckle: parking lots mix asphalt, concrete and gravel because of cars and painted lines; tree and lawn pixels mix at the
  1 m scale. A 3 x 3 majority filter is the obvious next step.
- Visual check was done on the two screenshots below only (downtown 450 m crop, airport 600 m crop); not a full audit.
- No ground truth beyond OSM; no crop/field accuracy figure.

## Screenshots
Public images show aerial photo halves only for non-residential ground (the airport crop below is forest, hangars,
apron and runway). Town and rural crops are published as material maps only, with no photo half, so no one's home
appears in an aerial photo.
- `docs/pilot/airport_photo_vs_material.png`: airport hangars and runway, photo (left) vs fused material map (right)
- `docs/pilot/downtown_material.png`: downtown 450 m crop, fused material map only

## Step 2: majority filter, stricter water cue, county-size check
- `classify()` now ends with a 3 x 3 majority filter (center wins ties; `majority=0` disables). Downtown 1 m PNG 596 -> 472 KB,
  2 m 203 -> 184 KB, airport 1 m 57 -> 45 KB.
- `water_cue()`: smoothed NIR < 0.15, brightness < 0.30, NDVI < 0.05, texture < 0.02, blobs of at least 300 px. A looser
  version (NIR < 0.25) gave airport recall 48% but painted ~37 forest-shadow blobs blue in a forested 4 km2 box (checked by
  eye on a 500 m crop, not ground truth); this one gives airport pond recall ~41-48% (OSM water mask, image-only) and ~5 blobs
  in the forested box. Precision was preferred; recall is still low. Downtown OSM water is mostly culverts and shaded streams
  that no 1 m optical cue sees (recall ~0).
- Image-only road pixels are now mostly "asphalt lot" (the road class only comes from OSM), so the road confusion row is not
  a measure of road detection.

### County-wide size check (two rural 4.2 km2 boxes, one forest-dominated, plus town and airport)
Both rural boxes turned out 80-89% forest, which is plausible for Warren County but means none is "mixed farmland";
no box has a large crop share (2-9%).

| Box | 1 m PNG | 2 m PNG | 4 m WebP | 8 m WebP | county est. (1 m / 2 m / 4 m / 8 m MB) |
|---|---|---|---|---|---|
| downtown (4.24 km2) | 472 KB | 184 KB | 74 KB | 20 KB | 62 / 24 / 9.7 / 2.7 |
| airport (1.06 km2) | 45 KB | 18 KB | 9 KB | 2 KB | 24 / 9.8 / 4.9 / 1.3 |
| rural forest/field (38.86, -78.23) | 152 KB | 60 KB | 54 KB | 14 KB | 20 / 7.9 / 7.1 / 1.8 |
| rural forest (38.93, -78.10) | 140 KB | 55 KB | 53 KB | 13 KB | 18 / 7.2 / 7.0 / 1.7 |

Reasonable county-wide range: 1 m PNG 20-30 MB (towns are a small share of 560 km2), 2 m PNG ~8-12 MB, 4 m WebP ~7-9 MB,
8 m WebP ~2 MB. Palette PNG with forest-dominated rows compresses well; the tint WebP cost is nearly flat per km2.
Tiles at z13/z15/z17 are not cut yet.

Remaining visible error in the forested crop (`docs/pilot/rural_forest_material.png`, material map only): dark canopy gaps and tree shadows
without NDVI signal come out as gray "asphalt lot" blobs (about a dozen in a 500 m crop), and the one remaining blue blob
(top center) is a dark patch that may or may not be a pond. A shadow class gated on NIR/surroundings is the next fix.
