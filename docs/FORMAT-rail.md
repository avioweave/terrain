# Map package layer `rail` (track graph), format 1

Optional layer for the AvioWeave map package (docs/FORMAT.md, written with the map-package writer). Written by
`python -m avt.rail.run write`.

```jsonc
// manifest.layers
"rail": {"kind": "track-graph", "required": false, "format_version": 1,
         "url": "rail/graph.json",                    // whole region, one file
         "cells": "cells/z{z}/{x}/{y}/rail.pmtiles",  // the same graph cut per cell (one archive per layer per cell)
         "cell_zoom": 11, "geojson": "rail/tracks.geojson", "checksums": "rail/files.sha256"}
```

## `rail/graph.json`

WGS84 lon/lat. `pts` are points every ~4 m; draw them as a centripetal Catmull-Rom spline through the points.

| key | what |
|---|---|
| `nodes[]` | `id`, `lon`, `lat`, `kind`: `switch`, `end`, `crossing`, `bridge_start`, `bridge_end`, `diamond`, `junction` (2 tracks meeting, no choice); optional `placed_by: "detected"`, `fra` (FRA crossing id), `listed`, `osm_tagged` |
| `edges[]` | `id`, `a`, `b` (node ids), `pts`, `length_m`, `type` (`main`, `branch`, `siding`, `yard`, `spur`, `crossover`, `industry`), `track` (chain id through non-switch nodes), `parallel_group`, `yard`, `bridge`, `bridge_inferred`, `tunnel`, `source` (`mapped`, `detected`, `both`), `confidence` (0-1), `coverage` (share of a mapped edge seen in the imagery), `review` (true = newly detected, not yet confirmed by a person), `mapped_by` (OSM way / NARN arc ids), `name`, `detection` |
| `switches[]` | `node`, `trunk` (edge on the points side), `legs` [straight, diverging], `side` (`L`/`R`: the diverging leg seen from the trunk looking toward the legs), `diverge_angle_deg`, `turnout_number_est`, `placed_by`, `osm_tagged` |
| `diamonds[]` | `node`, `pairs` (edges that continue each other) |
| `bridges[]` | `id`, `edges`, `pts` (ends), `length_m`, `over` (`road`, `river`, `stream`, `water`, `unknown`), `over_names`, `class` (`bridge`, or `trestle`/`truss`/`girder`/`viaduct` only from a recorded structure), `class_evidence`, `evidence`, `inferred` |
| `crossings[]` | `kind` (`level`, `level_unlisted`, `rail_over_road`, `road_over_rail`, `water`), `lon`, `lat`, `edge`, `node`, `road`, `fra`, `clearance_m`, `nbi` |
| `yards[]` | `id`, `name`, `edges`, `max_tracks_side_by_side`, `area_m2`, `outline` |
| `candidates[]` | detections that touch no track (review only, not part of the graph) |
| `stats`, `sources`, `imagery`, `generator`, `built_utc` | provenance |

Ids are stable for the same inputs: `o<osm node>` / `o<osm way>-<k>[a|b...]` for mapped parts (a split appends
`a`/`b`), `b<way>h|t` where a track leaves the region, `x<east>_<north>` (rounded UTM metres) for nodes this code
places, `d<east>_<north>` for detected edges.

## Cell archives `cells/z11/<x>/<y>/rail.pmtiles`

One PMTiles v3 archive per cell, holding one gzip MVT tile at the cell's own zoom (extent 65536, ~0.25 m per unit
at mid latitudes). Layers:

- `rail_edges`: edge pieces clipped to the cell. Properties: `edge`, `piece`, `pieces`, `a`, `b` (the whole edge's
  end nodes), `from`, `to` (node or portal id at each end of this piece), `type`, `track`, `parallel_group`,
  `bridge`, `tunnel`, `source`, `confidence`, `review`, `yard`.
- `rail_nodes`: every graph node inside the cell with its `kind`, plus `portal` points where an edge crosses the cell
  edge. Portal ids are `<edge>~<k>` (k-th boundary crossing from the edge's `a` end), identical in both cells, so a
  reader stitches pieces by id. A node on a boundary belongs to the tile that contains it, so no switch is ever lost
  or duplicated at a cell edge.

Archive metadata: `name` (`<SW lat/lon>__z<z>_<x>_<y>.rail`), `layer: "rail"`, `format_version`, `attribution`,
`generator`.

## License

The graph is derived from OpenStreetMap (ODbL: credit "© OpenStreetMap contributors"), FRA/FHWA NTAD data (public
domain) and USDA NAIP (public domain). Publish packages that include it under the ODbL.
