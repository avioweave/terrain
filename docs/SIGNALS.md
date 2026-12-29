# Signals and crossing safety

`python -m avt.rail.run signals configs/<region>.rail.json <package dir>` (or `python -m avt.rail.signals build ...`)
adds railroad signals, crossing warning devices, whistle posts, mileposts, derails and switch stands to a rail
package. It reads the track graph (`rail/graph.json`, [RAIL.md](RAIL.md)), collects every public fact it can find,
and only then fills the gaps with typical North American practice. **Every feature says which of the two it is.**
Format: [FORMAT-rail.md](FORMAT-rail.md#signals-layer-signals). New in 0.7.0.

The rule that matters most: if no public source says a line has signals, none are drawn there. A placed signal
whose existence nobody recorded is labeled `inferred`, with the rule that put it there and what that rule read.

## 1. What is confirmed and where it comes from

| source | license | what it gives | used for |
|---|---|---|---|
| FRA Highway-Rail Crossing Inventory, current records (data.transportation.gov `m2f8-22s6`) | public domain | per crossing: public/private, open/closed, at grade or not, gates, flashing-light pairs, cantilevers, bells, crossbucks, stop and yield signs, advance warning signs, emergency notification sign, train detection, **track signaled yes/no**, maximum timetable speed, railroad milepost, train counts, quiet zone (whistle ban) | crossing equipment (confirmed), signal territory, speed, milepost positions |
| OpenStreetMap railway detail nodes | ODbL | `railway=signal`, `railway=milestone`, `railway=derail`, `crossing:*` tags | confirmed signals (position recorded), any mapped mileposts or derails |
| FRA North American Rail Network (NTAD) | public domain | owner, subdivision, track count | already in the track graph; its `SIGNAL`, `PTC`, `ATCS` fields exist but are **empty** for this region, so it says nothing about signals |
| VBMP 2022 3-inch orthoimagery (VGIN) | public domain (VGIN citation) | 7.5 cm photos of the town area | looking for signal masts, signal bridges and crossing gates; what is clearly visible is entered as a manual correction with the tile name as evidence |

Not used as data: **Mapillary** street photos are CC BY-SA 4.0 and would be allowed, but the API needs a personal
access token (an anonymous request answers "Invalid OAuth 2.0 Access Token"), and anything traced from them would be
share-alike. They are a manual follow-up: a person looks at the photos near a crossing and enters what they see as a
correction. **Google Street View / Maps**: for looking only; nothing seen there goes into the data (their terms forbid
derived data). Railroad timetables, special instructions, track charts and rulebooks are copyrighted or not public
and are not used.

### Signal system of each line

The FRA inventory's "track signaled" field, read at the crossings along each line, is the only public statement found
for this region. It says **signaled or not**; it does not say which system (CTC, ABS, APB). Each track edge takes the
value of the nearest FRA crossings along the track (by network distance, two nearest, within 8 km), so the line is
marked `signaled`, `dark` or `unknown` with the crossing ids and distances as evidence. The method (CTC vs ABS) stays
unknown until someone who knows the line adds a `territory` correction.

## 2. Inferred features: the rules

Rules live in a data file, one per railroad or era: [configs/rail-signals/na-freight-generic.json](../configs/rail-signals/na-freight-generic.json)
(default) and [na-freight-dark.json](../configs/rail-signals/na-freight-dark.json) (the same with no wayside block
signals anywhere). Every number is a typical value for a plausible layout, not a railroad's own standard. Copy the
file, change the numbers, and pass it with `--rules`.

| rule | what it places | where | confidence |
|---|---|---|---|
| `SIG-HOME` | home (interlocking) signal, 2 heads | on the main track at each control point (a group of power switches on signaled track whose diverging route is a siding, crossover, branch, main or yard lead; switches within 400 m form one control point), 60 m before the first points a train meets, one per direction | medium |
| `SIG-HOME-LEG` / `SIG-DWARF` | home signal on the siding (dwarf on a yard lead) | 60 m back from the points on the diverging track, governing moves out through the switch | medium / low |
| `SIG-APPROACH` | approach signal | a braking distance before a home signal, when the previous signal is farther than about 4 km (otherwise the previous control point's home gives the approach indication); braking distance = v^2 / (2 x 0.15 m/s^2) + 10 s x v, 1.2-4 km, from the FRA timetable speed | low |
| `SIG-APPROACH-OPEN` / `SIG-IBS` / `SIG-IBS-OPEN` | intermediate (automatic block) signals, in pairs for both directions | evenly between the approach signals when control points are far apart, about every 3.2 km (2 miles) out to the edge of the region, or along signaled track with no control point at all | low |
| side | all signals and signs | right of the track in the direction they govern (the engineer's side); left if another track lies on the right; on a signal bridge if tracks are on both sides | (per feature: `side`) |
| clearances | all signals | moved off level crossings (40 m) and bridges, in 10 m steps | |
| `WP-1` | whistle post | 402 m (1/4 mile) before every open public crossing, each direction, unless the FRA lists a whistle ban (quiet zone); private crossings only if the rules file says so | medium (FRA public crossing) |
| `MP-1` / `MP-1x` | mileposts | a straight-line fit of FRA crossing mileposts against distance along each line (Warren County: H line 26 anchors, 1.001 track miles per mile, worst error 0.06 mi; B line 25 and 12 anchors); interpolated between anchors / extrapolated up to 3 km beyond | medium / low |
| `DR-1` | derail | on spur and industry tracks 55 m from the switch where they leave a main, branch or siding | low |
| `SW-HAND` | hand-thrown switch stand with target | spur, industry and yard switches everywhere; every switch in dark territory; not at power switches of control points; not asserted on lines whose system is unknown | medium / low |
| `YL-1` | yard limit signs | 300 m beyond each yard on dark lines | low |
| `FRA-inventory` | crossing device assemblies | FRA device counts, one assembly per road approach, to the right of the approaching traffic, 4.6 m before the track (plus half the track spread), past the road edge; gates, flashers, bells, cantilevers, crossbucks, stop/yield signs and the ENS sign split over the two approaches | confirmed (existence), position by rule |
| `ADV-1` | advance warning sign | only where the FRA lists them, 100 m before the crossing | confirmed (existence), position by rule |
| `XR-1`..`XR-3` | crossing devices with no FRA record | public road over a main or branch line: gates + flashers + bell + crossbucks; public road over a side track: crossbucks; private or service road: crossbucks + stop signs | low |

Unknown territory (`territory.unknown_mode: "none"`, the default): no signals, no switch stands on running track.
Set it to `dark` or `signaled` to assume one, which the output then labels `source: "rules"`.

References (described in our own words; no rulebook text is copied): 49 CFR Part 236 (signal and train control
systems), 49 CFR Part 222 (locomotive horn at public crossings, quiet zones), 49 CFR Part 234 (crossing safety and
inventory, ENS signs), FHWA MUTCD Part 8 (crossing signs and signals), and general North American practice. They are
listed in `signals.json` `references`.

## 3. Warren County, Virginia (FRA inventory revised through 2026-11, OSM and graph of 2026-12-29)

**Signal system.** FRA says signaled: the Norfolk Southern Hagerstown District through Front Royal and Riverton
(39 km, timetable 30-60 mph) and the B-Line east of Front Royal (19 km, 45 mph). FRA says not signaled: the B-Line
west of Front Royal (16 km; FRA reports "No Train Traffic" and 0 mph on 13 km of it, marked out of service). CTC or
ABS: **not stated by any public source**.

| | confirmed | inferred |
|---|---|---|
| Level crossings | 63 with an FRA record (14 of them were missing from the track graph: private crossings with no road in OSM, mostly on the out-of-service B-Line) | 3 with no FRA record (devices inferred) |
| Crossings by FRA devices | gates + flashers 9, flashers only 1, crossbucks + stop 11, stop signs only 20, crossbucks + yield 5, crossbucks only 2, none listed 15 | gates + flashers 1 (XR-1), crossbucks + stop 2 (XR-3) |
| Crossing device assemblies | 116 (positions by rule) | 6 |
| Advance warning signs | 6 | 0 |
| Signals | 4: 2 OSM-mapped (type unknown) and 2 home signals on a signal cantilever seen on VBMP 2022 imagery (Hagerstown District, Front Royal) | 57: 35 home, 10 approach, 12 intermediate |
| Whistle posts | 0 | 34 (no quiet zones listed) |
| Mileposts | 0 | 42 (37 interpolated, 5 extrapolated) |
| Derails | 0 | 9 |
| Hand-thrown switch stands | 0 | 40 |

Two open FRA crossings lie more than 60 m from any track in the graph (track not mapped there) and were not placed.

**Imagery check (VBMP 2022 3-inch, town area only; private review images, not published).** At FRA crossing 714419J
(gates, flashers, bell) both gate masts stand within a few meters of where the rule put the two assemblies; at
468644X (four tracks, gates) the masts are also on the rule's sides of the road. On the Hagerstown
District in Front Royal (tile DO_N17_5062_13SE) a truss signal cantilever spans the main track and a siding about
14 m from the two inferred home signals; it is entered as a correction (`mount: bridge`, both moved onto it). At the
wye where the two lines meet, tall thin poles and a small equipment shed stand near the switches; they could be signal, crossing or yard lighting equipment
and were not classified. At the two OSM signals nothing is clearly resolvable from above.

## 4. Manual corrections

Same GeoJSON file as the track corrections ([FORMAT-rail.md](FORMAT-rail.md#corrections-input-manual--observed-features)),
new kinds:

- `signal` (Point): `action` `add` / `confirm` / `move` / `delete`; `target` (a feature id from `signals.json`) or
  the nearest signal within `tolerance_m` (60 m) of `from` or of the point; `signal_type` (home, approach,
  intermediate, dwarf, unknown), `direction_deg` (compass direction of the trains it governs; if missing, taken from
  the side of the track the point is on, right-hand rule), `heads`, `mount` (mast, bridge, dwarf), `aspects`.
- `wayside` (Point): `type` whistle_post / milepost / yard_limit / derail / switch_stand, same actions, `value`
  (milepost number).
- `territory` (LineString along a line): `signal_system` ctc / abs / apb / signaled / dark / unknown, optional
  `speed_mph`. Overrides the FRA-derived system on every edge the line follows.
- `crossing` (Point) gains equipment counts: `gates`, `flasher_pairs`, `cantilevers`, `bells`, `crossbucks`,
  `stop_signs`, `yield_signs`, and `quiet_zone`. They replace the FRA counts for that crossing (the FRA record stays
  in `fra_record`).

A confirmed or added feature becomes `status: "confirmed"`, `source: "observer"`, `confidence: "high"`; every
correction is reported in `signals.json` `corrections.applied`, nothing is dropped silently. Only enter what you saw
on site or measured on open imagery; Street View is a hint of where to look, never the position.

### What would help most (for someone who knows the line)

1. The signal system of each line (CTC or ABS) and where it changes: one `territory` line each.
2. Control point locations and which switches are power-operated: confirm or delete the `SIG-HOME` signals.
3. Intermediate signal locations on the Hagerstown District between Riverton and the county line: the inferred ones
   are evenly spaced, the real ones are not.
4. Whether the B-Line west of Front Royal still has any signals, crossing gear or whistle posts.
5. The 3 crossings without an FRA record (closed, private, or missing from the inventory?) and the 15 FRA crossings
   with no devices listed.
6. Facing directions of the 2 OSM-mapped signals.

## 5. For the sim

The data is meant to be turned into [avioweave/railroad](https://github.com/avioweave/railroad) models (its
`docs/API.md`): `signal` -> `createSignal({type: mount == 'dwarf' ? 'dwarf' : 'color-light', heads, mount: side ==
'over' ? 'bridge' : 'mast'})` at `lon/lat`, turned to `facing_deg`; `next` names the next signal the same direction
on the same path and `protects` the switches a home signal covers, enough to drive `setAspect()` from block
occupancy. `crossing_assembly` / the `crossings` records -> `createCrossing({gates, lights, tracks, cantilever,
bell})`, activated by the train like the existing crossing gates. `whistle_post` -> `createWhistlePost()`,
`milepost` -> `createMilepost({mile: number})`, `derail` -> `createDerail()`. Draw `status: "inferred"` features
ghosted or labeled so confirmed equipment is easy to tell apart.

## Limits

- Signal positions are a plausible layout, not the railroad's. Expect the count of intermediate signals to be off by
  one or two per stretch and control points to sit tens of meters away from the real ones.
- The FRA inventory is filed by the railroads and the state; device counts can lag a change. Its positions are
  usually good to tens of meters.
- Device assembly positions are by rule even when the FRA confirms the devices exist.
- Signal heads, lens colors and aspects are generic; the real head arrangement is unknown.
