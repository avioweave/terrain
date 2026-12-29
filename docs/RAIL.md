# Rail layer: track detection and the track graph

`python -m avt.rail.run all configs/<region>.rail.json <out dir>` finds railroad tracks in NAIP imagery, using the
open rail maps as a guide, and writes a topological **track graph** (switches, sidings, yards, crossovers, level
crossings, bridges) as the optional map-package layer `rail` ([FORMAT-rail.md](FORMAT-rail.md)).

New in 0.3.0; manual corrections (below) new in 0.5.0. Example config: `configs/warren_rail.example.json` (Warren County, Virginia).

| Material map + track graph, Virginia Inland Port yard | Material map + track graph, the wye and the two river bridges at Riverton |
|---|---|
| ![Yard: eight tracks side by side, mapped tracks seen in the imagery drawn green, two mapped tracks not seen drawn blue, switches yellow](rail/rail_vip_yard_material_tracks.png) | ![Junction: the wye where two lines meet, both river bridges in magenta, one newly detected stub track in orange](rail/rail_riverton_junction_material_tracks.png) |

Colors: green = mapped and seen in the imagery, blue = mapped but not seen, orange = newly detected (flagged for
review), magenta = bridge, yellow dots = switches (ringed red when the detector placed them), white = level crossings.
These are material maps (no photo).

## How it works

1. **Guides** (`avt/rail/sources.py`, `guides.py`). OpenStreetMap `railway=rail` ways (with `service`/`usage`,
   `bridge`, switch and buffer-stop nodes), FRA North American Rail Network lines (main, siding, yard, industry), the
   FRA crossing inventory and the FHWA National Bridge Inventory. NARN lines that OSM already maps are marked as
   duplicates. Search **axes** are picked greedily (main lines, then branches, then service tracks); any part of a
   lower-priority line already inside a corridor is skipped, so every mapped track is searched once. Each axis has a
   half width of 40 m, widened where roughly parallel mapped tracks lie further out (yards, up to 150 m), and never
   wider than 0.8 x the local curve radius so the strip cannot fold over.
2. **Straightened strips** (`corridor.py`). NAIP (0.3 m, 4 band) is resampled along each axis into strips: rows every
   0.6 m along the track, columns every 0.3 m across it. Tracks parallel to the axis become horizontal lines.
   Strips are read with COG range reads and cached locally (they are derived imagery: never commit or publish them).
3. **Template** (`template.py`). From a dark-tie-band-between-bright-ballast starting bar, cross-profiles at mapped,
   isolated single tracks are aligned and averaged (3 rounds) into the region's own symmetric track profile. For
   Warren County (3,187 aligned profiles) it came out as a ~3 m dark core with bright shoulders out to ~3 m: the
   rail pair (1.435 m, about 5 pixels) is not resolved as two separate lines, and tie spacing (~0.5 m) is finer than
   two pixels, so neither is used directly.
4. **Detection** (`detect.py`). Every strip is averaged along 15 m at 11 small slopes (up to +-14 degrees, so
   diverging tracks still line up); each row is correlated with the template (normalized cross-correlation) and
   gated by low NDVI (no vegetation on the bar) and by bright shoulders (tree-shadow edges are rejected). Peaks at
   least 3.3 m apart (parallel tracks are ~4-4.6 m center to center) are linked into curves u(s), then mapped back
   to coordinates, deduplicated across chunk overlaps and corridors, and joined where they continue each other.
5. **Graph** (`graph.py`). The mapped OSM graph (split at shared nodes and switches; NARN lines that OSM lacks are
   added and snapped) is the base. Loose track ends that stop a few metres short of the track they run into (two OSM
   ways that should share a node) are joined, when the gap continues the track; a stub siding ending beside a parallel
   track stays an end. A mapped edge is **seen** where detections lie within 2.5 m of it.
   A detection becomes a **new track** only if it is at least 3.8 m from every mapped track (US track centers are
   13 ft or more apart), off every OSM road surface (lane lines look like rails to the detector), at least 45 m long
   with a mean score of 0.72 or more, and its end meets an existing track when extended up to 35 m at an angle of
   1.2-25 degrees. That meeting point becomes a **switch**; its diverging angle gives an estimated turnout number
   (N = 1 / (2 tan(angle / 2))). Detections that touch no track are kept only as `candidates` for review, never in
   the graph. A detection running 3-7 m beside a mapped edge that was not itself seen is counted as that edge drawn a
   few metres off, not as a new track.
6. **Analysis.** Switch trunk/straight/diverging legs and side; diamonds; parallel groups (3.3-6.8 m apart and
   parallel for at least 60 m); crossovers (short edges between switches); yards (4 or more tracks side by side for
   150 m or more, or tracks mapped as yard); level crossings (track x road, FRA at-grade record within 40 m;
   unlisted ones are marked); bridges (OSM `bridge=*` on the track, plus spans inferred where a track crosses a
   river/canal or a road the FRA lists as "RR Over", or a road mapped in a tunnel / below the track). Structure class
   (trestle, truss, girder, viaduct) is only set from OSM `bridge:structure`; otherwise it stays `bridge`. NBI
   records give clearances where a road passes over the track. Lidar is not used in this repo (the sim adds lidar
   heights itself).

7. **Manual corrections** (`avt/rail/corrections.py`, optional). A GeoJSON file of hand-drawn or observed features
   (`--corrections FILE`, schema in [FORMAT-rail.md](FORMAT-rail.md#corrections-input-manual--observed-features))
   is applied after splicing and before the analysis: it confirms tracks (and how many run side by side), adds
   missing track with its switches, deletes false detections, joins gaps, sets end-of-track bumpers, marks
   crossings, bridges and yards, and records how much a track is used (`usage`). Each feature's outcome is listed in
   `graph.json` `corrections.applied`; the file itself (observer names, notes) stays with whoever keeps it.

## Warren County results (NAIP 2025, run 2026-12-29)

| | count |
|---|---|
| Graph | 200 nodes, 210 edges, 102.4 km of track; main and branch lines form one connected network |
| Mapped track seen in the imagery | 60.2 km of 101.9 km (59%) |
| Newly detected tracks put in the graph (flagged for review) | 4 edges, 0.5 km (3 more were removed by a correction, below) |
| Detected candidates touching no track (review only) | 70 |
| Switches | 56 (51 from the maps, 5 placed by the detector) |
| Gaps in the map data closed | 2 (track ends a few metres short of the line they join; the west B-Line was cut off by one) |
| Yards | 2 (Virginia Inland Port: 8 tracks side by side; a 4-track yard near Front Royal) |
| Bridges | 21 (20 OSM-tagged, 1 inferred); none has a recorded structure type, so none is called a trestle |
| Crossings | 61 listed level crossings, 4 unlisted, 13 rail over road, 10 road over rail, 24 water crossings |
| Manual corrections (0.5.0) | 9: 10 edges confirmed, 2 bumpers, 3 false detected edges deleted (below) |

**Accuracy, checked by eye on the photo (not field truth):**

- Mapped tracks that are marked seen sit on real track wherever I looked. Misses (41.7 km not seen) are mostly track
  under tree cover or shade, and some plainly visible track whose ballast and ties do not match the learned profile:
  recall is roughly 60%, and a track not marked seen is not evidence that it is gone.
- Yard (Virginia Inland Port): 4 of the 6 mapped yard tracks confirmed; one unconfirmed mapped track crosses the
  paved container area where no ballasted track is visible (probably track set in pavement); no new yard tracks.
- Detected switches: of 7, about 3 look right (stub tracks at Riverton and an industrial spur), 2 are false (a
  "siding" traced along a gravel road shoulder), 2 were not checked. Treat every `review: true` edge as a lead.
- Candidates touching no track are mostly road lanes, road edges and shadow lines; they are not used.

**First corrections file (Baugh Drive industrial spur, north of Front Royal).** A local pointed us at the spur that
leaves the main line north-east of the Virginia Inland Port, curves north past the Baker Plaza buildings, crosses
Baugh Drive, runs along the Ferguson Enterprises lot (where two tracks split and rejoin, then end) and turns back
south-southwest to end behind the Sysco Baugh Northeast warehouse. Every position was measured on NAIP 2025 (OSM
geometry kept where NAIP shows the track on it); the tip was a hint of where to look, not a source. Results:

- OSM already maps the whole spur and the graph already connected it; the corrections confirm 10 edges, mark both
  track ends as bumpers (NAIP ends of ballast 0.7 m and 4.5 m from the OSM end nodes) and give `usage`.
- The detector's two "new tracks" and one link at the Baugh Drive crossing were false: on NAIP they lie on the
  grass strip between a string of parked railcars and the paved drive, and on the road shoulder. They are deleted.
- `usage`: the warehouse line is `active` (railcars standing on it). The split/rejoin pair is `unknown`: its track
  bed looks like the other spur tracks on NAIP (NDVI about -0.06, no vegetated pixels, same ballast brightness), and
  rust or polish on the rail head is far below 0.3 m, so the imagery cannot say it is rarely used.
- The Virginia Inland Port yard is a different place: it joins the main line by its own wye. The only piece left
  unconnected there is an 80 m FRA NARN yard arc west of the yard; NAIP and the state orthophoto show three to four
  tail tracks there that OSM does not map, so that gap needs a traced `track` correction, not a gap rule.

## Signals and crossing safety (0.7.0)

`python -m avt.rail.run signals ...` adds crossing warning devices (from the FRA crossing inventory), signal
territory per line (FRA "track signaled"), and rule-based signals, whistle posts, mileposts, derails and switch
stands, each marked confirmed or inferred. Method, rules, Warren County numbers and what a person who knows the line
could correct: [SIGNALS.md](SIGNALS.md). Format: [FORMAT-rail.md](FORMAT-rail.md#signals-layer-signals).

## Limits

- 0.3 m NAIP shows a track as a dark band in bright ballast; it does not resolve the rails or ties, so frog angles
  and turnout numbers are rough (from the detected centerline, +-2 degrees at best).
- Tracks set in pavement (intermodal yards, street running) and tracks under trees are usually missed.
- Bridge structure types are not detected from the image.
- Everything is per region and deterministic for the same inputs; ids are stable while OSM and NARN do not change.

## Data and privacy

Strips and photo crops are derived from public-domain NAIP but are kept local (the cache, and a private review
folder for photo overlays). The published layer holds only track geometry and attributes. Sources and licenses are
listed in `graph.json` `sources` and in [DATA.md](DATA.md).
