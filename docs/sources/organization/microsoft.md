# Microsoft: Global ML Building Footprints and Planetary Computer

Two separate things from one company: a dataset (ML building footprints) and a host (Planetary Computer, which serves
the public-domain NAIP imagery this repo reads).

## Global ML Building Footprints

| | |
|---|---|
| Publisher | Microsoft (Bing Maps / AI for Good) |
| Dataset | Global ML Building Footprints (machine-learned footprint polygons, some with heights) |
| Landing page | https://github.com/microsoft/GlobalMLBuildingFootprints |
| Format | line-delimited GeoJSON by region/quadkey |
| License | **direct download: CDLA Permissive 2.0** (README: "This data is licensed by Microsoft under the CDLA Permissive 2.0"). **Through Overture: ODbL** (Overture attribution page: "Global ML Building Footprints. Licensed by Microsoft under the Open Database License") |
| Credit line | through Overture: © OpenStreetMap contributors, Overture Maps Foundation, Microsoft. Direct: Microsoft Global ML Building Footprints (CDLA Permissive 2.0) |
| Status | **in development**, read through Overture only (see [overture-maps.md](overture-maps.md)) |
| Checked | 2026-12-29 (README from the GitHub repo; Overture attribution page) |

We read the footprints as part of Overture's buildings theme, so the Overture (ODbL) terms and credit apply. If you
download Microsoft's files directly instead, CDLA Permissive 2.0 applies (attribution with the license text; no
share-alike).

Known gaps: blocky shapes, merged attached buildings, missed small sheds; footprints are model output, not surveys.
No addresses or owner data.

## Planetary Computer (host for NAIP)

| | |
|---|---|
| Publisher | Microsoft Planetary Computer |
| Service | STAC API `https://planetarycomputer.microsoft.com/api/stac/v1`, collection `naip`; blobs on `naipeuwest.blob.core.windows.net` |
| License of the data | the NAIP imagery is public domain (USDA FSA), see [../federal/usda-naip.md](../federal/usda-naip.md). Planetary Computer's metadata says `"license": "proprietary"` with USDA FSA as `producer, licensor`; that is its generic label for data without an SPDX id |
| Terms of the service | Planetary Computer terms of use apply to using the API (https://planetarycomputer.microsoft.com/terms); URLs are signed with short-lived tokens through the `planetary-computer` Python package |
| Credit line | none required for hosting; credit the imagery to USDA FSA. Optional: "NAIP accessed through Microsoft Planetary Computer" |
| Status | **used** (`avt/fetch.py`) |
| Checked | 2026-12-29 (STAC collection metadata) |

Why this host: cloud-optimized GeoTIFFs with HTTP range reads, so a 1 km box downloads ~35 MB instead of whole
quarter-quads. Any other NAIP copy (USDA APFO, USGS EarthExplorer, AWS) gives the same imagery.
