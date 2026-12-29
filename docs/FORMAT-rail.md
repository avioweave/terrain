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
| `nodes[]` | `id`, `lon`, `lat`, `kind`: `switch`, `end`, `crossing`, `bridge_start`, `bridge_end`, `diamond`, `junction` (2 tracks meeting, no choice); optional `placed_by` (`detected`, `observer`), `fra` (FRA crossing id), `listed`, `osm_tagged`, `bumper` (true = end of track with a stop, set by a correction), `observed`, `corrections` (ids of the corrections that touched it) |
| `edges[]` | `id`, `a`, `b` (node ids), `pts`, `length_m`, `type` (`main`, `branch`, `siding`, `yard`, `spur`, `crossover`, `industry`), `track` (chain id through non-switch nodes), `parallel_group`, `yard`, `bridge`, `bridge_inferred`, `tunnel`, `source` (`mapped`, `detected`, `both`, `observer` = added by a manual correction), `confidence` (0-1), `coverage` (share of a mapped edge seen in the imagery), `review` (true = newly detected, not yet confirmed by a person), `mapped_by` (OSM way / NARN arc ids), `name`, `detection`; optional `usage` (`active`, `light`, `disused`, `unknown`: how much the track is used, from corrections; absent = not assessed), `observed` (true = confirmed or added by a correction), `corrections` (ids) |
| `switches[]` | `node`, `trunk` (edge on the points side), `legs` [straight, diverging], `side` (`L`/`R`: the diverging leg seen from the trunk looking toward the legs), `diverge_angle_deg`, `turnout_number_est`, `placed_by`, `osm_tagged` |
| `diamonds[]` | `node`, `pairs` (edges that continue each other) |
| `bridges[]` | `id`, `edges`, `pts` (ends), `length_m`, `over` (`road`, `river`, `stream`, `water`, `unknown`), `over_names`, `class` (`bridge`, or `trestle`/`truss`/`girder`/`viaduct` only from a recorded structure), `class_evidence`, `evidence`, `inferred` |
| `crossings[]` | `kind` (`level`, `level_unlisted`, `rail_over_road`, `road_over_rail`, `water`), `lon`, `lat`, `edge`, `node`, `road`, `fra`, `clearance_m`, `nbi` |
| `yards[]` | `id`, `name`, `edges`, `max_tracks_side_by_side`, `area_m2`, `outline` |
| `candidates[]` | detections that touch no track (review only, not part of the graph) |
| `corrections` | `files` [{`sha256`, `features`}] and `applied` [one record per correction: `id`, `kind`, `action`, `source`, `date`, `evidence`, `confidence`, `usage`, `result`, `edges` / `added` / `node`, `offset_m`, `tracks_found`, `warnings`]. The corrections file itself (with any observer names and notes) is not copied into the graph. |
| `stats`, `sources`, `imagery`, `generator`, `built_utc` | provenance |

Ids are stable for the same inputs: `o<osm node>` / `o<osm way>-<k>[a|b...]` for mapped parts (a split appends
`a`/`b`), `b<way>h|t` where a track leaves the region, `x<east>_<north>` (rounded UTM metres) for nodes this code
places, `d<east>_<north>` for detected edges.

Readers: `usage` is an activity level, not OpenStreetMap's `usage=main/branch/industrial` tag (that one is folded into
`type`). A sim should keep `disused` and `light` track drivable for the player but leave it out of generated traffic.

## Corrections input (manual / observed features)

`python -m avt.rail.run graph <config> <out> --corrections FILE` (repeatable, or a `corrections` list in the config)
applies a GeoJSON **FeatureCollection** of hand-drawn or observed features after detection and before the analysis
(switches, crossings, yards, bridges). Drawing tools that edit the rail layer (for example `avioweave/trace`) export
exactly this; `python -m avt.rail.corrections check FILE` validates a file. Coordinates are WGS84 lon/lat.

| property | | what |
|---|---|---|
| `kind` | required | `track` (LineString), `switch` (Point), `bumper` (Point), `crossing` (Point), `bridge` (LineString), `yard` (Polygon); for the signals layer (0.7.0, read by `avt.rail.signals`, ignored by the graph stage): `signal` (Point), `wayside` (Point), `territory` (LineString) |
| `action` | optional | `track`: `auto` (default: confirm the tracks the line follows, add the parts no track follows), `confirm`, `add`, `delete`, `join` (add a link whose both ends must meet a track within 37.5 m); `crossing`: `auto` (default), `confirm`, `add`; `switch`: `confirm`; `bumper`, `bridge`, `yard`: `set` |
| `source` | required | who or what the feature comes from, e.g. `observer` (seen on site), `observer-imagery-hint` (a person pointed at it, the geometry was traced on open imagery), `imagery-trace` |
| `date` | required | `YYYY-MM-DD` the feature was observed or traced |
| `observer` | optional | person or tool; kept in the corrections file only, never copied into the graph |
| `evidence` | optional | what the position was measured on (imagery item and date, map source); copied into `corrections.applied` |
| `tracks` | optional | `track`: number of tracks side by side along the line (default 1). `confirm` reports `tracks_found` and warns when the graph has fewer; `add` with `tracks` > 1 draws parallel copies 4.5 m apart centred on the line |
| `usage` | optional | `active`, `light`, `disused`, `unknown`; set on every edge the line confirms or adds |
| `type` | optional | edge type for added track: `spur` (default), `siding`, `main`, `branch`, `yard`, `crossover`, `industry` |
| `confidence` | optional | 0-1; raises the edge confidence to at least this |
| `note` | optional | free text; kept in the corrections file only |
| `id` | optional | stable id (default `c<file>-<n>`), reported in `corrections.applied` and on touched edges/nodes |
| `tolerance_m` | optional | how close a track must lie to count as followed (default 3 m + 2.25 m per extra track) or how far a point snaps (default 15 m) |
| `name`, `structure` | optional | yard / added track name; bridge structure (`truss`, `girder`, `trestle`, `viaduct`) |

Rules: deletions run first (so a redrawn track can replace a wrong one), then lines, then points. A line confirms an
edge where at least half of the edge lies within the tolerance and runs parallel; edges running past the ends of the
line are split there first, so only the drawn stretch is marked. `delete` removes edges that lie at least 70 % within
the tolerance (keep it small, about 1.5 m, beside parallel tracks). Added track (`source: "observer"`, `review:
false`) starts and ends on the nearest track within 15 m (a switch or junction is placed there) or at a new end node.
A `bumper` marks the nearest loose track end within 15 m (`bumper: true`); a `switch` confirms an existing switch
(it cannot invent one: draw the diverging track instead); a `crossing` confirms the nearest crossing or adds an
unlisted one on the nearest track. Every feature is reported in `corrections.applied` with its `result`; features
that cannot be applied say why, nothing is dropped silently.

**Signals-layer kinds and properties** (0.7.0; [SIGNALS.md](SIGNALS.md#4-manual-corrections)):

| property | kinds | what |
|---|---|---|
| `action` | `signal`, `wayside` | `add` (default), `confirm`, `move`, `delete`; `territory`: `set` |
| `target` | `signal`, `wayside` | id of a feature in `signals.json` to confirm / move / delete; without it the nearest feature of that kind within `tolerance_m` (default 60 m) of `from` (`[lon, lat]`) or of the point is used. `move` needs `target` or `from`; the point is the new position |
| `signal_type` | `signal` | `home`, `approach`, `intermediate`, `dwarf`, `unknown` |
| `direction_deg` | `signal`, `wayside` | compass direction of the trains it governs / faces; if missing on `add`, taken from the side of the track the point is on (right-hand rule) |
| `heads`, `mount`, `aspects` | `signal` | head count; `mast`, `bridge`, `dwarf`; aspect names |
| `type`, `value` | `wayside` | `whistle_post`, `milepost`, `yard_limit`, `derail`, `switch_stand` (required); milepost number |
| `signal_system`, `speed_mph` | `territory` | `ctc`, `abs`, `apb`, `signaled`, `dark`, `unknown` (required); timetable speed |
| `gates`, `flasher_pairs`, `cantilevers`, `bells`, `crossbucks`, `stop_signs`, `yield_signs` | `crossing` | device counts (integers 0-16) that replace the FRA counts for the nearest crossing within 25 m |
| `quiet_zone` | `crossing` | true / false (no whistle posts when true) |

Only put geometry in a corrections file that you are allowed to derive map data from: field observation, public
domain imagery (USDA NAIP, USGS), CC0/open orthoimagery, or open maps (OSM, FRA). Commercial web maps and their
imagery do not allow it; use them, if at all, only as a hint of where to look and measure the position yourself on
open imagery.

```json
{"type": "FeatureCollection", "features": [
  {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[-78.1600, 38.9900], [-78.1610, 38.9915]]},
   "properties": {"kind": "track", "action": "confirm", "tracks": 2, "usage": "unknown", "source": "imagery-trace",
                  "date": "2026-12-29", "evidence": "USDA NAIP 2025 item ...", "confidence": 0.8}},
  {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-78.1690, 38.9942]},
   "properties": {"kind": "bumper", "source": "observer", "date": "2026-12-29", "confidence": 0.75}}]}
```

## Cell archives `cells/z11/<x>/<y>/rail.pmtiles`

One PMTiles v3 archive per cell, holding one gzip MVT tile at the cell's own zoom (extent 65536, ~0.25 m per unit
at mid latitudes). Layers:

- `rail_edges`: edge pieces clipped to the cell. Properties: `edge`, `piece`, `pieces`, `a`, `b` (the whole edge's
  end nodes), `from`, `to` (node or portal id at each end of this piece), `type`, `track`, `parallel_group`,
  `bridge`, `tunnel`, `source`, `confidence`, `review`, `yard`, and when set `usage`, `observed`.
- `rail_nodes`: every graph node inside the cell with its `kind`, plus `portal` points where an edge crosses the cell
  edge. Portal ids are `<edge>~<k>` (k-th boundary crossing from the edge's `a` end), identical in both cells, so a
  reader stitches pieces by id. A node on a boundary belongs to the tile that contains it, so no switch is ever lost
  or duplicated at a cell edge.

Archive metadata: `name` (`<SW lat/lon>__z<z>_<x>_<y>.rail`), `layer: "rail"`, `format_version`, `attribution`,
`generator`.

## Signals layer `signals`

Written by `python -m avt.rail.run signals` ([SIGNALS.md](SIGNALS.md)), from `rail/graph.json`, the FRA crossing
inventory, OSM and a rules file.

```jsonc
// manifest.layers
"signals": {"kind": "rail-signals", "required": false, "format_version": 1, "url": "rail/signals.json",
            "cells": "cells/z{z}/{x}/{y}/signals.pmtiles", "cell_zoom": 11, "geojson": "rail/signals.geojson",
            "checksums": "rail/signals.sha256"}
```

### `rail/signals.json`

| key | what |
|---|---|
| `features[]` | one record per placed item. Common keys: `id` (`<type>-<east>_<north>` in rounded UTM meters; stable for the same inputs and rules), `kind` (`signal`, `crossing_assembly`, `advance_warning`, `whistle_post`, `milepost`, `derail`, `switch_stand`, `yard_limit`), `type`, `lon`, `lat`, **`status`** (`confirmed` = a public record, an OSM tag or a manual correction says it exists; `inferred` = placed by a rule), **`position`** (`recorded` = OSM node, `observed` = correction, `rule` = placed by rule, including confirmed FRA devices), `source` (`fra`, `osm`, `observer`, `inferred`), `rule` (rule id, [SIGNALS.md](SIGNALS.md#2-inferred-features-the-rules)), `confidence` (`low`, `medium`, `high`), `inputs` (what the rule read), `why` (one sentence), `direction_deg` (compass direction of the trains or road traffic it governs), `facing_deg` (the way its face looks), `side` (`right`, `left`, `over`), `edge` (graph edge), optional `corrections`, `evidence`, `osm_node` |
| signal keys | `type` (`home`, `approach`, `intermediate`, `dwarf`, `unknown`), `mount` (`mast`, `bridge`, `dwarf`), `heads`, `aspects` (generic names), `path` / `chainage_m` (running path id and distance along it), `next` (id of the next signal in the same direction on the same path), `protects` (switch node ids a home signal covers) |
| crossing assembly keys | `crossing` (crossing record id), `fra`, `devices` {`crossbuck`, `flashers` (pairs on this mast), `gate`, `exit_gate`, `bell`, `cantilever`, `stop_sign`, `yield_sign`, `ens_sign`} |
| other keys | milepost `value` (prefix + number), `number`, `prefix`; derail / switch stand `switch`; whistle post `crossing`, `fra`; yard limit `yard` |
| `crossings[]` | one record per level crossing (tracks a road crosses together are one crossing): `id`, `lon`, `lat`, `fra`, `fra_record` (public FRA facts: type, position, closed, revision date, railroad, subdivision, milepost, timetable speed, track counts, train counts, track signaled, whistle ban, paved, FRA page URL), `status` (`open`, `closed`, `grade_separated`), `public`, `equipment` (counts: gates, flasher_pairs, flasher_masts, cantilevers, bells, crossbucks, stop_signs, yield_signs, advance_warning_signs, ens_sign, gate_configuration, train_detection), `equipment_status` (`confirmed`, `inferred`, `unknown`), `rule`, `confidence`, `quiet_zone`, `road_class`, `road_bearing`, `track_type`, `tracks_crossed`, `in_graph` (false = added from the FRA inventory), `fra_offset_m` |
| `territory[]` | per graph edge: `edge`, `system` (`signaled`, `dark`, `unknown`, or `ctc` / `abs` / `apb` from a correction), `source` (`fra`, `rules`, `observer`, `none`), `confidence`, `speed_mph` (FRA timetable), `subdivision`, `railroad`, `out_of_service` (FRA "No Train Traffic" at 0 mph), `evidence` |
| `summary` | counts: `features` (confirmed / inferred per kind and signal type), `crossings_by_equipment`, `crossings`, `territory` (edges, km), totals |
| `milepost_fits`, `notes`, `deleted` | milepost fits per line, things the rules skipped and why, features removed by corrections |
| `rules` | id, name, sha256 and the full values used |
| `references`, `sources`, `corrections` (`files`, `applied`), `generator`, `built_utc` | provenance |

Nothing in the file names a person, an address or a private road: FRA street names and narratives are dropped, phone
numbers are never kept.

### Cell archives `cells/z11/<x>/<y>/signals.pmtiles`

Same cell and metadata rules as the other layers ([FORMAT.md](FORMAT.md), `layer: "signals"`, `format: "pbf"`).
Layers: `rail_signals` (points, every `features[]` record; list and object values are JSON strings) and
`rail_territory` (edge lines with `edge`, `system`, `source`, `confidence`, `speed_mph`, `subdivision`, `railroad`,
`out_of_service`, `evidence`).

## License

The graph is derived from OpenStreetMap (ODbL: credit "© OpenStreetMap contributors"), FRA/FHWA NTAD data (public
domain) and USDA NAIP (public domain). The signals layer adds the FRA Highway-Rail Crossing Inventory (public domain,
credit "US DOT Federal Railroad Administration"). Publish packages that include them under the ODbL.
