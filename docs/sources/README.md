# Data sources and credits

Every dataset AvioWeave Terrain uses or has checked, grouped by who publishes it: **federal** (US government),
**state** (Virginia agencies), **county**, **town**, and **organization** (non-government projects and companies).
Each detail page says how the license was verified, the exact credit line, how to download, what fields are used, and
the known gaps, so you can redo the research for your own area. Warren County and the Town of Front Royal, Virginia,
are the worked example; nothing in the method is specific to them.

Nothing downloaded is committed to this repository; raw downloads go to `data/` (git-ignored). Licenses were last checked on **2026-12-29** unless a page says
otherwise.

Status: **used** = the code in this repo reads it today; **in development** = read by work not yet released;
**available** = license checked and cleared, not used yet; **internal only** = cleared, but used only inside processing
and never published (privacy rule below); **not used** = evaluated and rejected.

## Index

| Source | Level | What we use it for | License | Credit line | Status | Details |
|---|---|---|---|---|---|---|
| USDA NAIP 4-band imagery | federal | the imagery that gets classified into materials; road edges, road colors and paint (native 0.3 m) | public domain (US government work) | Imagery: USDA Farm Service Agency, NAIP | used | [federal/usda-naip.md](federal/usda-naip.md) |
| USGS 3DEP lidar and DEMs | federal | building and tree heights, roof shapes, ground height | public domain | U.S. Geological Survey, 3D Elevation Program (3DEP) | in development | [federal/usgs-3dep.md](federal/usgs-3dep.md) |
| USGS / MRLC NLCD land cover | federal | weak forest / crop prior | public domain | Land cover: NLCD 2021, USGS / MRLC | used | [federal/usgs-mrlc-nlcd.md](federal/usgs-mrlc-nlcd.md) |
| FAA NASR (28-day subscription) | federal | runway and airport facts (widths, surfaces) | public domain | Airport data: FAA NASR, cycle effective 2026-12-24 | in development | [federal/faa.md](federal/faa.md) |
| FAA AC 150/5340-1M, AC 150/5300-13B, AC 20-35C | federal | rules for runway markings and clear areas (approximated); taxiway line, hold line and tiedown shapes in the marking catalog | public domain | after FAA AC 150/5340-1M, AC 150/5300-13B and AC 20-35C | used (markings) / in development | [federal/faa.md](federal/faa.md) |
| FHWA MUTCD (2009, 2023) and Standard Highway Signs and Markings | federal | road-marking shapes and line patterns that detected paint is matched against | public domain | Marking shapes after FHWA MUTCD and Standard Highway Signs and Markings | used (markings) | [federal/fhwa-mutcd.md](federal/fhwa-mutcd.md) |
| US Census TIGERweb / TIGER/Line, ACS | federal | county outline for whole-region runs; area-level building era | public domain | U.S. Census Bureau | in development | [federal/us-census.md](federal/us-census.md) |
| NPS National Register (NRHP) and the Front Royal Historic District nomination | federal | historic district outline and period (facts only) | public domain (facts); nomination may contain third-party copyright | National Park Service, National Register of Historic Places | in development | [federal/nps-national-register.md](federal/nps-national-register.md) |
| US DOT NTAD: FRA rail network and crossings, FHWA bridges | federal | railroad guide lines, grade separations, bridges | public domain | U.S. DOT FRA / FHWA, BTS NTAD | in development | [federal/usdot-ntad.md](federal/usdot-ntad.md) |
| FRA Highway-Rail Crossing Inventory, current records (data.transportation.gov m2f8-22s6) | federal | crossing warning devices, track signaled, timetable speed, mileposts, quiet zones (signals layer) | public domain | Crossing inventory: U.S. DOT Federal Railroad Administration (FRA), Form 6180.71 | used | [federal/fra-crossing-inventory.md](federal/fra-crossing-inventory.md) |
| VGIN Virginia Base Mapping Program (VBMP): building footprints, road centerlines, administrative boundaries | state | footprints, road geometry, county and town outlines | CC0 1.0 | Virginia Geographic Information Network (VGIN), VBMP | available | [state/vgin-vbmp.md](state/vgin-vbmp.md) |
| VBMP address points and parcels | state | matching only (e.g. "does this street have addresses") | CC0 1.0 | (not published) | internal only | [state/vgin-vbmp.md](state/vgin-vbmp.md#address-points-and-parcels-internal-only) |
| VBMP orthoimagery (VGIN): 2026 1 ft statewide flight, 2022 3 in Front Royal | state | optional sharper, leaf-off imagery for road edges and paint (`avt/vbmp.py`); 3 in finds arrows and accessible-parking squares NAIP cannot; the 2022 3 in tiles are also looked at to confirm signal masts and bridges, entered as manual corrections (crops stay private) | CC0 1.0 | Imagery: Virginia Geographic Information Network (VGIN), Virginia Base Mapping Program (VBMP), CC0 1.0 | used (optional; review) | [state/vgin-vbmp.md](state/vgin-vbmp.md#orthoimagery) |
| OpenStreetMap | organization | roads, buildings, parking, water, woods; road centerlines, runways, taxiways and aprons the road outlines start from | ODbL 1.0 | © OpenStreetMap contributors | used | [organization/openstreetmap.md](organization/openstreetmap.md) |
| Overture Maps Foundation buildings | organization | footprints and heights where OSM and VGIN have none | ODbL 1.0 (buildings theme) | © OpenStreetMap contributors, Overture Maps Foundation | in development | [organization/overture-maps.md](organization/overture-maps.md) |
| Microsoft: Global ML Building Footprints; Planetary Computer (host) | organization | footprints (through Overture); NAIP hosting | ODbL inside Overture / CDLA Permissive 2.0 direct; NAIP itself is public domain | Microsoft (through Overture's credit) | used (host) / in development | [organization/microsoft.md](organization/microsoft.md) |
| Warren County, VA GIS | county | nothing | no reuse terms | n/a | not used | [county/warren-county-va.md](county/warren-county-va.md) |
| Town of Front Royal, VA GIS | town | nothing | no reuse terms | n/a | not used | [town/front-royal-va.md](town/front-royal-va.md) |

### Combined credit line

Anything built with the current pipeline (NAIP + OSM + NLCD) must carry at least:

> Imagery: USDA Farm Service Agency, NAIP (public domain). Map data © OpenStreetMap contributors (ODbL,
> https://www.openstreetmap.org/copyright). Land cover: NLCD 2021, USGS / MRLC.

Material maps built with OSM are a derived database and are published under the ODbL. Add a line for every other
source on this page that a build actually reads. The rail signals layer adds: "Crossing inventory: U.S. DOT Federal
Railroad Administration (FRA). Inferred signals, signs and devices are placed by avioweave-terrain rules, not
surveyed."

Runs on VBMP imagery replace the NAIP line with: "Imagery: Virginia Geographic Information Network (VGIN), Virginia
Base Mapping Program (VBMP), CC0 1.0", and anything that shows measurements carries the Code of Virginia 54.1-402(C)
note quoted on [state/vgin-vbmp.md](state/vgin-vbmp.md#orthoimagery).

## Evaluated, not used

Checked and rejected (or held). The reason is the publisher's own terms as of the check date; if they change, the
source can be re-evaluated.

| Source | Level | What it has | Why not | Who to ask | Details |
|---|---|---|---|---|---|
| Warren County parcels / assessor data (year built, stories, materials) | county | per-building attributes | parcels item has no license text; the assessor site allows display on its own site only | Warren County GIS; Commissioner of the Revenue | [county/warren-county-va.md](county/warren-county-va.md) |
| Warren County zoning, land use, E911 roads, facilities | county | zoning, land use history, road names/speeds | license text blank (terms silent); some county items forbid redistribution | Warren County GIS | [county/warren-county-va.md](county/warren-county-va.md) |
| Town of Front Royal zoning (`TOFR_Zoning`) | town | zoning districts | "Data must not be re-distributed without explicit permission from Warren County GIS." | Town of Front Royal GIS / Warren County GIS | [town/front-royal-va.md](town/front-royal-va.md) |
| Town of Front Royal parcels (`TOFR_Parcels`) | town | parcels incl. year built | "Data must not be re-distributed without explicit permission from Front Royal GIS." | Front Royal GIS | [town/front-royal-va.md](town/front-royal-va.md) |
| Town historic district outlines | town | exact district boundary | license text blank (terms silent) | Front Royal GIS | [town/front-royal-va.md](town/front-royal-va.md) |
| County-level footprint layers on the VGIN hub (e.g. Essex County "Building Footprints VGIN2025") | county (other) | footprints | county copyright ("proprietary to the County of Essex") | that county | [state/vgin-vbmp.md](state/vgin-vbmp.md#pitfall-county-items-on-the-same-hub) |
| VDOT Virginia Roads (speeds, lanes, traffic counts) | state | road attributes | liability disclaimer only, no reuse grant (terms silent) | VDOT | - |
| Virginia DHR VCRIS (surveyed historic buildings) | state | building dates | "for reference only"; full data needs an account or paid request | DHR | - |
| USGS high-resolution orthoimagery (HRO), NAIP Plus | federal | urban 1 ft and better imagery | public domain, but nothing sharper than NAIP exists for Warren County | USGS | [federal/usgs-hro.md](federal/usgs-hro.md) |
| Google Maps / Street View | organization | imagery, facades | terms forbid caching and derived data | - | - |
| Mapillary street photos | organization | street-level photos near crossings and signals | CC BY-SA 4.0 (share-alike on anything derived); API needs a personal token; used only as a hint where to look | Mapillary / the contributor | [organization/mapillary.md](organization/mapillary.md) |
| Railroad timetables, special instructions, track charts, rulebooks | organization | signal locations, speeds, operating rules | copyrighted or not public | the railroad | [../SIGNALS.md](../SIGNALS.md) |

## Privacy rule

Public files in this repository and anything built from it must not contain **addresses, owner names, labeled homes
or photos of residences**. Datasets that carry those (VBMP address points and parcels, assessor records) may be read
during processing, for example to check that a road is real, but are never committed, never published as a layer, and
no output may carry their address or parcel fields. Aerial photo examples in this repo show only non-residential
ground. Road centerlines, administrative boundaries and building outlines (without addresses) are fine to publish.

## How to add a source

1. **Find the publisher's own license statement.** Not an aggregator's label, not a third-party catalog. For ArcGIS
   Online / Hub items read `licenseInfo` from
   `https://www.arcgis.com/sharing/rest/content/items/<item id>?f=json`. For US federal works the basis is
   17 U.S.C. 105 (no copyright), but check that the data is really produced by the agency and not a contractor's
   licensed product.
2. **Classify it.** Keep only: public domain (US federal), a named open license (CC0, CC BY, ODbL, CDLA, PDDL), or
   terms that clearly grant reuse. Blank, silent or "for reference only" terms mean **not used**; "must not be
   re-distributed without permission" means **not used** until written permission exists. Non-commercial, no-derivatives
   or share-alike terms must be called out explicitly.
3. **Record it.** Publisher, dataset name, item id or DOI, landing URL, download URL, format, update cadence, the data
   date or release you used, and the date you checked the license. Quote the license text and say how you read it
   (API call, page, file).
4. **Write the credit line** exactly as the publisher asks (or a plain one if they don't ask), and add it to the
   index above and to any app credits screen.
5. **Privacy check.** List any fields with personal data (addresses, names, phone numbers, e-mails, owner fields,
   editor user names) and say how they are dropped. Residential addresses and parcels are internal only.
6. **Make it reproducible.** Name the script in this repo that downloads it, or give the commands. Clip to your area
   plus a small margin; don't commit downloads.
7. **Put it in the right folder** (`federal/`, `state/`, `county/`, `town/`, `organization/`), one file per publisher,
   and link it from the index. Rejected sources go in "Evaluated, not used" with the reason and who to ask.

Run `python3 docs/sources/check_links.py` before committing; it checks that every relative link in `docs/` resolves.

## Doing this for another area

- **Federal** pages apply anywhere in the US: change only the bounding box, county FIPS code or tile ids.
- **State**: Virginia's VGIN publishes statewide CC0 layers. Other states have their own GIS clearinghouse; look for
  its license on each item, the same way as on [state/vgin-vbmp.md](state/vgin-vbmp.md).
- **County / town**: follow the check on [county/warren-county-va.md](county/warren-county-va.md); most local
  portals have no reuse terms, so expect "not used" and look for the same data at the state or federal level, which
  local governments often feed.
