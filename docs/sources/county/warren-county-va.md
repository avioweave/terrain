# Warren County, Virginia (county GIS): evaluated, not used

Worked example of checking a county's GIS portal. Result for Warren County: **no county layer is used**; the open
statewide copies (VGIN, CC0) and federal data cover the same needs.

| | |
|---|---|
| Publisher | Warren County, VA, GIS Department |
| Portal | https://warrengis-warrencountyva.hub.arcgis.com/ (ArcGIS Hub; ArcGIS Online organization id `iHsDjI19VqyUMCS1`) |
| Datasets checked | parcels (`Warren_County_Parcels`, item `7e8ee4d39e404949b6ff75fdaed3581a`) and assessor records (year built, stories, roof and wall material); zoning, land use 1975-2024, future land use, historic districts; E911 road centerlines (names, speeds); facilities, points of interest, driveways, hydrants, trails |
| License | none granted. On 2026-12-29 the organization had 104 items: 101 with blank `licenseInfo` (terms silent), one that says "Data must not be re-distributed without explicit permission from Warren County GIS.", and two with disclaimers only (one is the portal's "all data provided is for representational and informational purposes only"). The assessor site's terms allow display "via this website" only |
| Status | **not used** |
| Checked | 2026-12-29: `licenseInfo` of all 104 items via the search API (step 2 below) and the parcels item via the item API |
| Who to ask | Warren County GIS Department (layers); Commissioner of the Revenue (assessment records) |

## Method (reusable for any county)

1. **Find the portal and organization id.** Most counties run an ArcGIS Hub site. Open any item and note the
   organization id in the service URL (`services<N>.arcgis.com/<org id>/...`).
2. **List every item of the organization.** `<org>/arcgis/rest/services?f=json` is often empty for hosted services;
   the search API is reliable:

   ```sh
   curl -s 'https://www.arcgis.com/sharing/rest/search?q=orgid:iHsDjI19VqyUMCS1&num=100&f=json' \
     | python3 -c "import json,sys; [print(r['id'], r['type'], r['title'], '|', (r.get('licenseInfo') or '')[:100]) for r in json.load(sys.stdin)['results']]"
   ```

   Page with `&start=101`, and so on.
3. **Read each item's terms**, not the portal's front page: `https://www.arcgis.com/sharing/rest/content/items/<id>?f=json`,
   fields `licenseInfo` (terms of use) and `accessInformation` (credits). Also read the portal's and the assessor
   site's own disclaimer pages.
4. **Classify.** Blank or disclaimer-only = terms silent = not used. "Must not be re-distributed without permission"
   = not used until you hold written permission. A named open license (CC0, CC BY, ODbL, public domain statement) =
   usable; record it.
5. **Look upstream.** Counties feed statewide and federal programs. In Virginia, localities submit roads, addresses,
   parcels, buildings and boundaries to VGIN, which republishes them statewide under CC0
   ([../state/vgin-vbmp.md](../state/vgin-vbmp.md)). Warren County's footprints in the VGIN layer carry
   `DATASOURCENAME` "Jurisdiction": they are the county's own submission. The US DOT National Address Database and
   Census TIGER are federal routes for addresses and boundaries in other states.
6. **Record the outcome** here (or in a new `county/<county>-<state>.md`) with item ids, quotes and dates, and add
   the source to "Evaluated, not used" in [../README.md](../README.md).

## What was found

| Layer | What it has | Terms | Open alternative |
|---|---|---|---|
| Parcels / assessor (CAMA) | parcel lines, year built, stories, materials | parcels `licenseInfo` blank; assessor site: "all data provided is for representational and informational purposes only", records "authorized for display via this website" | VGIN parcels (CC0, internal only, geometry and parcel id only); building era from NLCD impervious and Census ACS |
| Zoning, land use, future land use, historic districts | land use classes | `licenseInfo` blank on every item | OpenStreetMap `landuse=*` as a labeled proxy (not zoning) |
| E911 road centerlines | names, speeds, one-way | terms silent | VGIN road centerlines (CC0; includes `SPEED_MPH`) and OpenStreetMap |
| Facilities, POIs, driveways, hydrants, trails | points and lines | terms silent; some items forbid redistribution | OpenStreetMap; federal layers |
| Orthoimagery | none of its own: the county's 104 items include no imagery service; its web maps show the state's VBMP imagery | n/a | VGIN VBMP orthoimagery (CC0; 1 ft 2026, see [state/vgin-vbmp.md](../state/vgin-vbmp.md#orthoimagery)) |

## Privacy

Even if a county grants reuse, parcels and assessor records carry owner names and mailing addresses: never publish
them; keep values such as year built only where the license allows, without owner or address fields.
