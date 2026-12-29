# Town of Front Royal, Virginia (town GIS): evaluated, not used

Result: **no town layer is used.** Use the same method as the county page
([../county/warren-county-va.md](../county/warren-county-va.md#method-reusable-for-any-county)); towns often publish
under a separate ArcGIS organization, so check it on its own.

| | |
|---|---|
| Publisher | Town of Front Royal, VA, Department of GIS (some items name Warren County GIS as the permission holder) |
| Portal | https://gis-frontroyalva.hub.arcgis.com/ (ArcGIS Online organization id `omafPaVdnFtLNdHR`) |
| Items | 518 on 2026-12-29: 506 with blank `licenseInfo` (terms silent); 8 say "Data must not be re-distributed without explicit permission from Warren County GIS."; 2 say "... from Front Royal GIS." |
| Access note on items | "Data courtesy of Front Royal, VA Department of GIS." |
| Status | **not used** |
| Checked | 2026-12-29 via `https://www.arcgis.com/sharing/rest/search?q=orgid:omafPaVdnFtLNdHR&num=100&f=json` (paged) and the item API |
| Who to ask | Town of Front Royal GIS (Planning & Zoning); Warren County GIS for items that name it |

## What was found

| Item | Id | What it has | Terms (quote) |
|---|---|---|---|
| `TOFR_Zoning` | `d4f67ff9859c43e6833bfa2fe51394c6` | legal zoning districts in town | "Data must not be re-distributed without explicit permission from Warren County GIS." |
| `TOFR_Parcels` | `222cbba6335941ed9bd35e79fb90287d` | parcels, including year built | "Data must not be re-distributed without explicit permission from Front Royal GIS." |
| `TOFR_NationalRegisterHistoricDistrict` | `aa87fcd7ee514f2a9c6d19cb30f4550d` | exact historic district outline (property lines) | blank (terms silent) |
| `TOFR_HistoricDistrict` | `3af57943a5a6408aa16a445094d46789` | local historic district outline | blank (terms silent) |
| Poles, transformers, decorative lights, banners, school zones, structures, parking, road speeds | various | street furniture and attributes | blank, or "must not be re-distributed" |
| Zoning and historic district PDF maps | `8503a357d0b442b0b4eaacb0abac35fc`, `7c168b0c9524437f9c0390e036b87f95` | printed maps | blank; maps are copyrighted works regardless: link only, never trace |

## Open alternatives used instead

- Historic district: rebuilt from the National Register nomination's UTM references (facts from a federal form), see
  [../federal/nps-national-register.md](../federal/nps-national-register.md). Approximate; labeled so.
- Town boundary: VGIN administrative boundaries (CC0), see [../state/vgin-vbmp.md](../state/vgin-vbmp.md).
- Zoning: none licensable. OpenStreetMap `landuse=*` areas can serve as a labeled land-use proxy, never called zoning.
- Year built: NLCD impervious history (after 2001) and Census ACS block-group medians, never per-house dates in public.
- Aerial photos: the town's portal publishes no imagery service of its own. The town's 3 in (7.6 cm) flights of 2015,
  2018 and 2022 are upgrades flown in the state program (VBMP lets localities buy 6 in and 3 in) and VGIN
  publishes them under CC0, so they are used from there: [../state/vgin-vbmp.md](../state/vgin-vbmp.md#orthoimagery).

## If permission is granted later

Get it in writing from the office the item names, record the scope (which layers, publish or internal, credit wording)
on this page, and still drop owner names, addresses and parcel ids from anything public.
