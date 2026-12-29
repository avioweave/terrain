# FRA Highway-Rail Crossing Inventory (current records)

| | |
|---|---|
| Publisher | U.S. Department of Transportation, Federal Railroad Administration (FRA), Office of Research, Data and Innovation |
| Dataset | "Crossing Inventory Data (Form 71) - Current", data.transportation.gov id `m2f8-22s6` (one record per crossing, the latest Form FRA F 6180.71 filing) |
| Landing page | https://data.transportation.gov/d/m2f8-22s6 (official site: https://railroads.dot.gov/crossing-and-inventory-data/grade-crossing-inventory/crossing-inventory-dashboards-data-downloads) |
| Endpoint | `https://data.transportation.gov/resource/m2f8-22s6.json` (Socrata SODA API, no key needed for small queries) |
| Format | JSON / CSV rows, about 200 fields per crossing; positions in `latitude` / `longitude` |
| Cadence | updated continuously as railroads and states file changes (rows updated 2026-12 at the check) |
| License | Public domain. The dataset metadata (`https://data.transportation.gov/api/views/m2f8-22s6.json`) has `"license": {"name": "Public Domain"}`, `"licenseId": "PUBLIC_DOMAIN"`, `"Rights": "public"`; it is a US government work (17 U.S.C. 105). |
| Credit line | Crossing inventory: U.S. DOT Federal Railroad Administration (FRA), Form 6180.71 |
| Status | **used** by the signals layer (0.7.0): crossing warning devices, track signaled, timetable speed, mileposts ([SIGNALS.md](../../SIGNALS.md)) |
| Checked | 2026-12-29 |

The same inventory, reduced to positions and a few fields, is the NTAD "Railroad Grade Crossings" layer on
[usdot-ntad.md](usdot-ntad.md); the track graph uses that one to tell level crossings from bridges. This page is the
full record, needed for the devices.

## How to download (one county)

```sh
curl -s "https://data.transportation.gov/resource/m2f8-22s6.json?statename=VIRGINIA&countyname=WARREN&\$limit=1000&\$order=crossingid"
```

`avt/rail/sources.py` `fetch_safety()` does this for every (state, county) pair whose NTAD crossings lie inside the
region, keeps only the fields below and caches `fra_inventory.json` in the rail cache. FRA spells state and county
names in capitals.

## Fields used

- Identity and status: `crossingid`, `crossingtype` (Public / Private), `crossingposition` (At Grade / RR Under /
  RR Over), `crossingclosed`, `reasondescription` (e.g. "No Train Traffic"), `revisiondate`.
- Railroad: `railroadcode`, `railroadsubdivision`, `branchname`, `railroadmilepostprefix`,
  `railroadmilepostnumber`, `maximumtimetablespeed`, train counts, `numberofmaintracks` and the other track counts,
  `tracksignaled` (Yes / No), `traindetection1`.
- Devices: `countroadwaygatearms`, `gateconfiguration`, `countflashinglightpair`, `countmastmountedflashinglight`,
  `countcantileveroverlane`, `countcantilevernolane`, `numberofbells`, `numbercrossbuckassemblies`,
  `numberstopsigns`, `numberyieldsigns`, `advancewarnings`, `enssigndisplayed`, `whistleban` (quiet zone),
  `waysidehorn`.
- Road: `highwaypaved`, `highwaysystem`, `roadatcrossingtype`, `publicaccess`, `highwayspeedlimit`.

## Warren County, Virginia (worked example)

102 records: 82 at grade (65 open, 17 closed), 10 railroad over road, 10 road over railroad; 34 public, 67 private, 1 without a type;
all Norfolk Southern (98 NS, 4 under the old NW code). Of the 65 open at-grade crossings, 35 say the track is
signaled and 30 say not; 9 have gates (all two-quadrant), 10 have flashing lights, 32 have stop signs; none has a
whistle ban (no quiet zone).

## Known gaps

- "Track signaled" is yes/no only: it does not say CTC, ABS or another system.
- Device counts are what was last filed; a crossing upgraded since may lag. Many private crossings list no devices.
- Positions are single points, sometimes tens of meters from the real crossing (`latlongsource` says whether they
  are measured or estimated).
- `countmastmountedflashinglight` counts masts, `countflashinglightpair` counts light pairs; do not add them.

## Privacy

The records carry railroad and state contact phone numbers, free-text narratives (which can name places and
sometimes people) and, for private crossings, a road name that can be an owner's name. `scrub_fra()` keeps only the
fields listed above and the street name of public crossings; nothing else is cached or published.
