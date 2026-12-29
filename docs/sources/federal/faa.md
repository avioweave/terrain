# Federal Aviation Administration (FAA): NASR airport data and advisory circulars

| | |
|---|---|
| Publisher | Federal Aviation Administration, Aeronautical Information Services (NASR) and Office of Airport Safety & Standards (ACs) |
| Datasets | 28 Day NASR Subscription, cycle effective **2026-12-24** (CSV groups, mainly APT: airports, runways, runway ends); AC 150/5340-1M *Standards for Airport Markings* (issued 2019-05-10); AC 150/5300-13B *Airport Design*, Change 1 (issued 2024-08-16) |
| Landing pages | https://www.faa.gov/air_traffic/flight_info/aeronav/aero_data/NASR_Subscription/ (cycle page `.../NASR_Subscription/2026-12-24/`) ; https://www.faa.gov/airports/resources/advisory_circulars/index.cfm/go/document.current/documentNumber/150_5340-1 ; https://www.faa.gov/airports/resources/advisory_circulars/index.cfm/go/document.current/documentNumber/150_5300-13 |
| Format | NASR: zipped CSV per group plus a README; ACs: PDF |
| Cadence | NASR every 28 days (AIRAC); cycle dates are 2025-01-23 + 28 n days. ACs change rarely (letter suffix = revision) |
| License | Public domain (US government work, 17 U.S.C. 105) |
| Credit line | Airport data: FAA National Airspace System Resources (NASR), cycle effective 2026-12-24. Runway markings and clear areas approximate FAA AC 150/5340-1M and AC 150/5300-13B. |
| Status | **in development** (runway and taxiway surfaces and markings) |
| Checked | 2026-12-29 (cycle page and both AC pages returned 200; AC numbers, titles, dates and "Active" status read from the pages) |

## License and how it was verified

Both are FAA publications, produced by the agency, with no license text; as US government works they have no
copyright. The AC pages list each document as "Active", which is how to confirm you are on the current revision.

## How to download

```sh
# one CSV group of the cycle (day_Mon_year in the file name; HEAD requests may return 503, GET works)
curl -O https://nfdc.faa.gov/webContent/28DaySub/extra/24_Dec_2026_APT_CSV.zip
unzip 24_Dec_2026_APT_CSV.zip APT_BASE.csv APT_RWY.csv APT_RWY_END.csv
```

Read the CSV files with `newline=''` in Python (quoted fields contain line breaks). Filter by airport id (Front
Royal-Warren County Airport: `FRR`). The ACs are read by a person; nothing is parsed from the PDFs.

## What we use

- NASR `APT_RWY.csv` / `APT_RWY_END.csv`: runway designators, length, width, surface type; for FRR the 2026-12-24 cycle lists
  runway 10/28, 3,008 x 75 ft, asphalt (`RWY_ID`, `RWY_LEN`, `RWY_WIDTH`, `SURFACE_TYPE_CODE`).
- AC 150/5340-1M: marking layout rules (threshold, designation, centerline, aiming point) to draw runway paint by rule.
- AC 150/5300-13B: object free areas and safety areas, approximated generously, to keep trees and objects off
  aeroways. Appendix E, E.2.3.2 (tiedowns: a 6 in yellow tee, wing anchors at least half a wingspan apart) for the
  tiedown tee in the avioweave-decals catalog.
- AC 150/5340-1M, paragraphs 3.3.4.1 (runway holding position marking, Pattern A: four yellow lines, 12 in, or 6 in
  at non-towered non-Part 139 airports) and 4.2.5.1 (taxiway centerline 6 in or 12 in yellow), Figure A-13 (taxiway
  edge: two 6 in lines, 6 in apart): catalog shapes and line styles that `avt.markings` matches taxiway paint to.
- AC 20-35C *Tiedown Sense* (1983, https://www.faa.gov/documentLibrary/media/Advisory_Circular/AC_20-35C.pdf):
  tiedown anchors marked with white or yellow paint; 10 in anchor casting. Used for the tiedown anchor shape (not
  detectable at 0.3 m).

Markings and clear areas drawn from the ACs are **inferred**, not measured; label them so.

## Known gaps

- NASR has no geometry for runway outlines (only ends' coordinates); outlines come from OSM `aeroway=runway` or are
  built from the end points and width.
- The AC rules depend on the runway's category and approach type; small airports often deviate. Check against
  imagery.

## Privacy

`APT_CON.csv` holds contact names and phone numbers, and some remarks fields have phone numbers: don't keep them.
