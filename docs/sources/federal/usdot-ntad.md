# US DOT National Transportation Atlas Database (NTAD): rail and bridges

| | |
|---|---|
| Publisher | U.S. Department of Transportation: Federal Railroad Administration (FRA), Federal Highway Administration (FHWA); distributed by the Bureau of Transportation Statistics (BTS) |
| Datasets (ArcGIS item id) | North American Rail Network Lines `e143f436d4774402aa8cca1e663b1d24` (and Nodes); Railroad Grade Crossings (FRA Highway-Rail Crossing Inventory) `f51a402931a04fe890a568ef88fb81a6`; National Bridge Inventory `bd1b6ee967134ea68fac351cef461b5e` |
| Landing page | https://geodata.bts.gov/ (NARN DOI https://doi.org/10.21949/1528950) |
| Endpoints | `https://services.arcgis.com/xOi1kZaI0eWDREZv/arcgis/rest/services/<NTAD_North_American_Rail_Network_Lines \| NTAD_North_American_Rail_Network_Nodes \| NTAD_Railroad_Grade_Crossings \| NTAD_National_Bridge_Inventory>/FeatureServer/0` |
| Format | ArcGIS feature services (GeoJSON output); also bulk downloads on the BTS hub |
| Cadence | NTAD layers are refreshed as the source inventories update (crossings and bridges yearly or more often) |
| License | Public domain. Item license text: "This NTAD dataset is a work of the United States government as defined in 17 U.S.C. § 101 and as such are not protected by any U.S. copyrights. This work is available for unrestricted public use." |
| Credit line | Rail and crossings: U.S. DOT Federal Railroad Administration (FRA); bridges: Federal Highway Administration (FHWA); distributed by the Bureau of Transportation Statistics (BTS), NTAD. (Each item's access information asks for this acknowledgment.) |
| Status | **used** by the rail layer (0.3.0): railroad detection guide lines, grade separations, bridges ([RAIL.md](../../RAIL.md)) |
| Checked | 2026-12-29 via `https://www.arcgis.com/sharing/rest/content/items/<id>?f=json` (`licenseInfo`, `accessInformation`) |

## How to download

Query by bounding box and page with `resultOffset` (2,000 features per page is typical):

```sh
N=https://services.arcgis.com/xOi1kZaI0eWDREZv/arcgis/rest/services
curl -s "$N/NTAD_Railroad_Grade_Crossings/FeatureServer/0/query?geometry=-78.40,38.80,-78.00,39.05&geometryType=esriGeometryEnvelope&inSR=4326&outFields=*&outSR=4326&f=geojson" > crossings.geojson
```

Read `<service>/FeatureServer?f=json` first: it gives `serviceItemId` (the item id above, for the license check) and
the layer ids.

## What we use

- NARN lines: track class (`NET`: main, yard, siding, industry) as a guide where to look for rails in the imagery.
- Crossings: position type (at grade, railroad under, railroad over) for grade separations.
- NBI: what each bridge carries and crosses, deck width, year built.

## Known gaps

- NARN lines are generalized; they can sit several meters off the real track.
- NARN has fields for signal system, PTC and train control (`SIGNAL`, `PTC`, `ATCS`), but they are empty for every
  line in Warren County (checked 2026-12-29), so NARN cannot tell signaled from dark track here. The signals layer uses
  the FRA crossing inventory's "track signaled" instead ([fra-crossing-inventory.md](fra-crossing-inventory.md)).
- The NTAD crossings layer has positions and position type but no warning devices; the full current records are on
  [fra-crossing-inventory.md](fra-crossing-inventory.md).
- Crossing and bridge points are single points, not outlines.

## Privacy

No personal data in the fields we read. Check each layer's field list (`FeatureServer/0?f=json`) and drop any contact
or editor fields before keeping a file.
