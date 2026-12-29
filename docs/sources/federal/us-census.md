# US Census Bureau: TIGER boundaries and ACS

| | |
|---|---|
| Publisher | U.S. Census Bureau |
| Datasets | TIGERweb `State_County` map service (county outlines; Warren County, VA GEOID `51187`); TIGER/Line shapefiles (same geometry as files); American Community Survey (ACS) 5-year tables B25034 (year structure built) and B25035 (median year built), block groups |
| Landing pages | https://tigerweb.geo.census.gov/ ; https://www.census.gov/geographies/mapping-files/time-series/geo/tiger-line-file.html ; https://www.census.gov/programs-surveys/acs |
| Endpoints | `https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/State_County/MapServer` ; ACS table-based summary files `https://www2.census.gov/programs-surveys/acs/summary_file/<year>/table-based-SF/data/5YRData/acsdt5y<year>-<table>.dat` |
| Format | ArcGIS REST (GeoJSON output), shapefile; ACS as pipe-delimited text |
| Cadence | TIGER yearly; ACS 5-year estimates yearly (2020-2024 was the latest used) |
| License | Public domain (US government work, 17 U.S.C. 105) |
| Credit line | Boundaries and housing age: U.S. Census Bureau (TIGER, American Community Survey) |
| Status | **in development** (county outline for whole-region runs; area-level building era) |
| Checked | 2026-12-29 (TIGERweb service returned 200) |

## License and how it was verified

Census Bureau products are federal works with no copyright and no license text on the services. Credit the Census
Bureau; don't imply endorsement.

## How to download

County outline as GeoJSON. On 2026-12-29 layer 1 of `State_County` was "Counties", January 1, 2026 vintage; the
service has many layers (other vintages and scales), so read `MapServer?f=json` and `MapServer/1?f=json` first:

```sh
T=https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/State_County/MapServer
curl -s "$T/1?f=json" | python3 -c "import json,sys; d=json.load(sys.stdin); print(d['name'], d['description'])"
curl -s "$T/1/query?where=GEOID%3D%2751187%27&outFields=NAME,GEOID&outSR=4326&f=geojson" > boundary.geojson
```

ACS: the Census API now wants a key; the table-based summary files need none. Download one table (~18 MB) and keep
only rows whose GEO_ID starts with `1500000US<state FIPS><county FIPS>` (block groups in the county; Warren County:
`1500000US51187`).

## What we use

- County polygon (`NAME`, `GEOID`) to bound a whole-region run, plus a small buffer.
- B25035 median year built per block group as an area-level "era" for buildings with no better date.

## Known gaps

- TIGER county lines are generalized compared with surveyed boundaries; Virginia's VGIN boundaries
  ([../state/vgin-vbmp.md](../state/vgin-vbmp.md)) start from TIGER and fold in locality corrections.
- ACS values are estimates with margins of error, and block groups mix old and new houses; never present them as a
  per-building date.

## Privacy

Aggregates only; nothing personal.
