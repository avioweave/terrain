# OpenStreetMap

| | |
|---|---|
| Publisher | OpenStreetMap contributors; licensed by the OpenStreetMap Foundation (OSMF) |
| Dataset | OpenStreetMap map data |
| Landing page | https://www.openstreetmap.org/copyright |
| Our access | Overpass API: `https://overpass-api.de/api/interpreter`, fallback `https://overpass.kumi.systems/api/interpreter`; bulk alternative: state extracts from https://download.geofabrik.de/ |
| Format | Overpass JSON (`out geom`); PBF for bulk extracts |
| Cadence | continuous edits; Overpass is minutes behind the main database; record the response's `osm3s.timestamp_osm_base` |
| License | Open Data Commons Open Database License (ODbL) 1.0 |
| Credit line | © OpenStreetMap contributors (link https://www.openstreetmap.org/copyright) |
| Status | **used** (`avt/vector.py overpass`, `rasterize_osm`) |
| Checked | 2026-12-29 (copyright page) |

## License and how it was verified

The copyright page says: "OpenStreetMap is open data, licensed under the Open Data Commons Open Database License
(ODbL) by the OpenStreetMap Foundation (OSMF). ... You are free to copy, distribute, transmit and adapt our data, as
long as you credit OpenStreetMap and its contributors. If you alter or build upon our data, you may distribute the
result only under the same license." Overpass responses also carry: "The data included in this document is from
www.openstreetmap.org. The data is made available under ODbL."

What this means here: material maps built with OSM masks are a **derived database**; publish them under the ODbL with
the credit line (the preview page shows it). Images rendered from them are "produced works" and need the credit too.
OSMF's attribution guideline: https://osmfoundation.org/wiki/Licence/Attribution_Guidelines

## How to download

`avt/vector.py` sends one Overpass query per box for `highway`, `building`, `natural=water`, `waterway`,
`landuse=reservoir`, `amenity=parking`, `natural=wood` and `landuse=forest` ways (`out geom`), caches the JSON in
`data/<name>.osm.json`, and retries on the fallback server. Set `AVT_USER_AGENT` to identify yourself if you run many
boxes. For a whole county, a Geofabrik extract cut with `osmium extract -b <bbox>` is kinder to the public servers.

## What we use

Tags only for geometry classes: roads (buffered by a width per `highway` class), buildings, parking, water, woods.
OSM is treated as authoritative for non-vegetated pixels it covers.

Roads and markings (`avt/roads.py`, since 0.4.0): drivable `highway` ways (`service=driveway` and private service
roads are skipped), plus a second small Overpass query for `aeroway` = runway / taxiway / taxilane / apron
(`fetch_aeroways`, cached as `<name>.aeroway.json`), and `amenity=parking` polygons. The centerlines are only the
starting point: the paved edges, the re-centered line and the outline come from NAIP. Tags used: `highway`,
`aeroway`, `width`, `lanes`, `oneway`, `surface`, `service`, `access`, `tunnel`, `covered`, `area`, `parking`. The
road and markings layers are derived from OSM and carry the ODbL credit like the material tiles.

Signals layer (`avt/rail/signals.py`, since 0.7.0): one more Overpass query for railway detail nodes
(`railway` = signal / milestone / derail / crossing / level_crossing / switch / buffer_stop, plus any node with
`railway:signal:direction` or `crossing:barrier`), cached as `osm_rail_detail.geojson`. In Warren County (checked
2026-12-29) OSM has 2 `railway=signal` nodes with no detail tags, no mileposts, no derails, and 120 level crossing nodes (county plus margin)
without any `crossing:*` device tags, so the device data comes from the FRA inventory. The rail ways carry
`usage`, `service`, `operator`, `railway:traffic_mode=freight` on some ways; none has `maxspeed` or
`railway:signal:*` / train protection tags.

## Known gaps

- Coverage depends on volunteers: many rural buildings and driveways are missing; small streams are lines without
  width; footprints can be offset from the imagery.
- Road buffers include sidewalks and verges.

## Privacy

OSM objects can carry names, addresses (`addr:*`) and, on houses, occupants' business names. Don't keep `addr:*` or
names of residential buildings in published files; the material maps keep no tags at all.
