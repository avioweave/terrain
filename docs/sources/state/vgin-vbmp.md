# Virginia Geographic Information Network (VGIN): Virginia Base Mapping Program (VBMP)

| | |
|---|---|
| Publisher | Virginia Geographic Information Network (VGIN), Virginia Department of Emergency Management (VDEM) |
| Program | Virginia Base Mapping Program (VBMP): statewide layers aggregated from local government submissions |
| Program page | https://vgin.vdem.virginia.gov/pages/base-mapping (hub page item `9ef6ad40b19f4850bb7f8e2284f7617b`) |
| License | **CC0 1.0** for the statewide vector layers below and for the orthoimagery (https://creativecommons.org/publicdomain/zero/1.0/); see [Orthoimagery](#orthoimagery) |
| Credit line | Virginia Geographic Information Network (VGIN), Virginia Base Mapping Program. (CC0 needs no credit; we give it anyway, and thank the Virginia localities whose data it is built from.) |
| Status | footprints, road centerlines, administrative boundaries: **available**; orthoimagery: **used** (optional, roads and markings); address points, parcels: **internal only** |
| Checked | 2026-12-29 |

## License and how it was verified

The program page says (read from the hub page's JSON, item above):

> VBMP vector layers are rooted in local government source datasets. Virginia localities provide the basis for deltas
> in the data update cycle and overall high resolution accuracy to Roads, Addresses, Parcels, Buildings, and
> Administrative Boundaries. ... The VGIN base map vector layers are open and public datasets and operate under the
> Creative Commons Zero (CC0) data license.

Each statewide item also carries the CC0 link in its own `licenseInfo`. Check any item with the VGIN hub search API or
the ArcGIS item API:

```sh
curl -s 'https://vgin.vdem.virginia.gov/api/search/v1/collections/all/items?q=Virginia%20Road%20Centerlines&limit=10' \
  | python3 -c "import json,sys; [print(f['id'], f['properties']['title'], f['properties'].get('owner'), (f['properties'].get('licenseInfo') or '')[:80]) for f in json.load(sys.stdin)['features']]"
curl -s 'https://www.arcgis.com/sharing/rest/content/items/cd9bed71346d4476a0a08d3685cb36ae?f=json' | python3 -c "import json,sys; print(json.load(sys.stdin)['licenseInfo'])"
```

Use only items **owned by `VGIN`** with the CC0 `licenseInfo`. The web-map "Service View" items add a disclaimer, which
applies to all VBMP layers: "The Virginia Base Data layers are intended for cartographic use and spatial analysis
only, and not for use as a legal description. ... all warranties regarding the accuracy of the map data and any
representation or inferences derived there from are hereby expressly disclaimed."

### Pitfall: county items on the same hub

The VGIN hub search also returns layers published by individual localities, some with "VGIN" in the title, under
their own terms. Example: Essex County's "Building Footprints VGIN2025" (item `2505faa04d084dc08487e0365054e814`)
says "Data contained anywhere on this website is Copyright © County of Essex, Virginia. The GIS data are proprietary
to the County of Essex". Not CC0; not used. Always read the owner and `licenseInfo` of the exact item you download.

## Layers

All five vector layers: statewide File Geodatabase item (the one with the CC0 license), "2026 Q4 Product", item
modified **2026-12-17**; GDB version ArcGIS Pro 3.5; localities are asked to submit twice a year and VGIN publishes
quarterly (administrative boundaries: annual download). Feature services are in Web Mercator, 2,000 records per
request.

| Layer | Item id | GDB download (zip) | Shapefile | Feature service (`.../arcgis/rest/services/VA_Base_Layers/...`) | Warren County features (FIPS 51187, 2026-12-29) | Status |
|---|---|---|---|---|---|---|
| Virginia Building Footprints | `994d0afa44c046498f9774613671ce9a` | `Virginia_BuildingFootprint.zip`, 267 MB | `VirginiaBuildingFootprint.shp.zip` | `VA_Building_Footprints/FeatureServer/0` | 31,628 | available |
| Virginia Road Centerlines (RCL) | `cd9bed71346d4476a0a08d3685cb36ae` | `Virginia_RoadCenterline.zip`, 110 MB | `VirginiaRoadCenterline.shp.zip` (223 MB) | `VBMP_RCL/FeatureServer/5` (all segments; layers 1, 2, 4 are scale views) | 3,714 segments | available |
| Virginia Administrative Boundaries | `777890ecdb634d18a02eec604db522c6` | `Virginia_AdministrativeBoundary.zip`, 10 MB | `VirginiaAdministrativeBoundary.shp.zip` and `..._ClippedToShoreline.shp.zip` | `VA_Admin_Boundaries/FeatureServer/0` (towns), `/1` (cities and counties); `VA_Admin_Boundaries_Clipped` | county 1, town 1 | available |
| Virginia Address Points | `8105f26377d2495f8eb8aeed0794fe7c` | `Virginia_SiteAddressPoint.zip`, 177 MB | `VirginiaSiteAddressPoint.shp.zip` | `VA_Address_Points/FeatureServer/0` | 18,167 | internal only |
| Virginia Parcels | `29627d7c051a47dc8ce71b4484531ab3` (+ local schema tables `523d89ebf23d4d84957f9fe5b9158bd9`) | `Virginia_Parcels.zip`, 994 MB | `VirginiaParcel.shp.zip` | `VA_Parcels/FeatureServer/0` | 28,005 | internal only |

Landing pages: `https://vgin.vdem.virginia.gov/datasets/<slug>/about` (for example
https://vgin.vdem.virginia.gov/datasets/virginia-building-footprints/about), or
`https://vgin.vdem.virginia.gov/datasets/<item id>`. Shapefile zips are under
`https://vginmaps.vdem.virginia.gov/download/BaseMapData/SHP/`; feature services under
`https://vginmaps.vdem.virginia.gov/arcgis/rest/services/VA_Base_Layers/`. GDB zips download from the item page.

## How to download one county

Statewide zips are large; for one locality, query the feature service by FIPS and page with `resultOffset`:

```sh
B=https://vginmaps.vdem.virginia.gov/arcgis/rest/services/VA_Base_Layers
# count first
curl -s -G "$B/VA_Building_Footprints/FeatureServer/0/query" --data-urlencode "where=FIPS='51187'" -d returnCountOnly=true -d f=json
# then page through, 2000 at a time (offset 0, 2000, 4000, ...)
curl -s -G "$B/VA_Building_Footprints/FeatureServer/0/query" --data-urlencode "where=FIPS='51187'" \
  -d outFields=OBJECTID,FIPS -d outSR=4326 -d resultOffset=0 -d resultRecordCount=2000 -d f=geojson > bld-0.geojson
# road centerlines use MFIPS; a town outline by name
curl -s -G "$B/VBMP_RCL/FeatureServer/5/query" --data-urlencode "where=MFIPS='51187'" \
  -d outFields=RCL_ID,ST_FULL,MTFCC,SEG_TYPE,SPEED_MPH,ONE_WAY,DUAL_CW -d outSR=4326 -d resultOffset=0 -d f=geojson > rcl-0.geojson
curl -s -G "$B/VA_Admin_Boundaries/FeatureServer/0/query" --data-urlencode "where=NAME='Front Royal'" -d outFields=NAME,NAMELSAD -d outSR=4326 -d f=geojson > town.geojson
```

FIPS codes are 5-digit strings (state 51 + county). No script in this repo downloads VBMP yet.

## Building footprints

- Fields: `FIPS`, `MUNICIPALITY`, `FEATURECODE`, `BUILDINGCLASS`, `BLDGHEIGHT`, `NUMSTORIES`, `DATASOURCENAME`,
  `LASTUPDATE`, ... In Warren County only geometry is filled: on 2026-12-29 no feature had `BLDGHEIGHT` or
  `NUMSTORIES`, and `FEATURECODE` / `BUILDINGCLASS` were empty. `DATASOURCENAME` is "Jurisdiction" (the county's own
  submission), last updated 2026-08-10.
- The item description: footprints are digitized from VBMP orthoimagery or subdivision plats, "carry no addressing,
  nor is there any ownership, resident information, or construction specifications", are "not assumed to be of survey
  quality", and not every locality has submitted.
- Use: outlines; heights come from 3DEP lidar or Overture.

## Road centerlines

- Fields of interest: `ST_FULL` (street name), `MTFCC` (Census road class), `SEG_TYPE`, `SPEED_MPH`, `ONE_WAY`,
  `DUAL_CW`, `VDOT_ID`, `LOCAL_ID`, `RCL_ID`. The layer also has address ranges (`ADD_LF` ... `ADD_RT`), ZIP and
  emergency-service fields: don't keep them in published files.
- Maintained by localities, VDOT and VGIN; "extracted and provided back ... every quarter". A routable network
  dataset GDB is also offered (`.../download/basemapdata/gdb/Virginia_RoadCenterlineNetworkDatasetRouting.zip`).
- Publishing road geometry, names and classes is fine.
- Not read by the 0.4.0 road outlines, which start from OSM centerlines so that the code works in any US county. The
  VBMP centerlines (CC0) are a good second source in Virginia: OSM gaps (new subdivision streets) could be filled
  from them, with `SEG_TYPE`/`ONE_WAY` as extra attributes. Status stays **available**.

## Administrative boundaries

- Fields: `NAME`, `NAMELSAD`, `STCOFIPS` (counties) / `STPLFIPS` (towns), `GNIS`, `GSOURCE`, `LADOPT`, `AREASQMI`,
  `LASTUPDATE`. Warren County: GNIS 1674058, 217.8 sq mi; Front Royal town: GNIS 2390195, 10.5 sq mi.
- Started from Census TIGER and improved with locality boundaries; unclipped by default, with a clipped-to-shoreline
  variant. Fine to publish.

## Address points and parcels (internal only)

Both are CC0 and may be **used in processing** (for example: "is there an address on this street?", "does this
footprint sit on a parcel?"), but under this project's privacy rule they are **never committed, never published as a
layer, and no output carries their fields**. Address points have full street addresses, unit numbers and ZIP codes;
parcels have parcel ids (the local schema tables add whatever each locality submits, which can include owner data).
Delete working copies when the job is done. The VGIN Composite Geocoding Service (item
`64216809ef54479e95535fa822cbd6ee`, CC0) is built on the same address points; the same rule applies to its results.

## Orthoimagery

| | |
|---|---|
| Product | VBMP orthoimagery: leaf-off, spring flights, ASPRS Class 1; four bands (red, green, blue, near-infrared) |
| Resolution | 1 ft (0.3048 m) wherever a year flies; localities can buy 6 in and 3 in (0.076 m) upgrades |
| License | **CC0 1.0** (VGIN data-usage page, quoted below) |
| Credit line | Imagery: Virginia Geographic Information Network (VGIN), Virginia Base Mapping Program (VBMP), CC0 1.0 |
| Required note | Code of Virginia 54.1-402(C), with anything that shows measurements: "Any determination of topography or contours, or any depiction of physical improvements, property lines or boundaries is for general information only and shall not be used for the design, modification, or construction of improvements to real property or for flood plain determination." |
| Status | **used** (optional imagery source for roads and markings, `avt/vbmp.py`, since 0.8.0) |
| Checked | 2026-12-29 |

### License and how it was verified

VGIN's "Clearinghouse VGIN Data Usage" page (https://vgin.vdem.virginia.gov/pages/cl-vgin-data-usage, hub page item
`3541ffe285d142a7a3db0d95c23e1d6a`; read from the item's JSON because the page is rendered by JavaScript) says:

> VGIN Orthoimagery Downloads and Orthoimagery REST services (True Color and Infrared) utilize a Creative Commons Zero
> (CC0) data license. You may leverage these products in your operations without requesting permission. Credit where
> necessary should be given to the Virginia Geographic Information Network (VGIN) and the Virginia Base Mapping Program
> (VBMP). PLEASE NOTE: Pursuant to §54.1-402 subsection C of the Code of Virginia (quoted below), VBMP imagery in any
> form is to be used as referenced by paragraph C.

```sh
curl -s 'https://www.arcgis.com/sharing/rest/content/items/3541ffe285d142a7a3db0d95c23e1d6a/data?f=json' | grep -o 'VGIN Orthoimagery Downloads[^"]*'
```

Supporting evidence: in 2021 the VBMP program manager wrote that "VBMP is public domain data and is not licensed" and
asked for VGIN to be cited (a copy is on the OpenStreetMap wiki page https://wiki.openstreetmap.org/wiki/Virginia/VBMP).
The imagery map-service items carry only the credit request and the 54.1-402(C) note in their descriptions; their
`licenseInfo` is blank, so the data-usage page is the statement to cite. The download folder holds the same note
(`PLEASE_READ_VBMP_Imagery_usage.txt`) plus a liability disclaimer.

What CC0 allows here: download, keep, process, publish the imagery and anything derived from it (marking positions and
shapes, outlines), commercially or not, with no permission needed. This project still never publishes photos of
residential areas (privacy rule in [the index](../README.md#privacy-rule)); published products are derived vectors and
non-residential crops only.

### Which flight covers an area

Each year flies part of the state; Warren County was flown in **spring 2026** at 1 ft (753 tiles, no upgrades) and the
Town of Front Royal bought **3 in** in **2022** (263 tiles over about -78.225 to -78.141 W, 38.890 to 38.963 N) and
2015 and 2018. The 2026 1 ft and the 2022 3 in are the best open imagery for the county (NAIP 2025 is 0.3 m, leaf-on).

- Most recent imagery per tile, with year and product: map service
  `https://vginmaps.vdem.virginia.gov/arcgis/rest/services/VBMP_Imagery/MostRecentImagery_WGS_Tile_Index/MapServer`
  (layers per year), query with a point or box.
- All years, with download links: `.../arcgis/rest/services/Download/VBMP_Imagery_Download_Tile_Index/MapServer`. Its
  layer list is hidden; query a year as a dynamic layer (map layer ids: 2002 = 0, 2007 = 2, 2011 = 5, 2015 = 9,
  2018 = 12, 2022 = 15, 2026 = 19). `python -m avt.vbmp tiles --bbox W,S,E,N [--year Y]` does this and prints
  tile name, product, scale and the Box share link.

### Downloading

The download links (fields `TIF_Download`, `MrSID_Download`, `DTM_Download`) point to one public Box shared folder per
year (no sign-in), arranged `<year>_TIF / North|South / 050|100|200 (3 in / 6 in / 1 ft) / <zone>_<block>` with one
GeoTIFF + `.tfw` per tile: 5000 x 5000 px, four bands, uncompressed (1 ft tiles about 100 MB, 3 in tiles about
140 MB), Virginia State Plane North or South, NAD83(HARN), US feet (EPSG:2924 / 2925).

```sh
python -m avt.vbmp fetch --bbox -78.26,38.91,-78.25,38.92 --year 2026 --dest /path/outside/the/repo   # one file at a time
python -m avt.vbmp crop front_royal_airport --tiles /path/outside/the/repo --grid data/front_royal_airport.tif \
    --res 0.3 --data data-vbmp                                                                       # on the NAIP grid
```

The crop step writes `<name>.tif` + `<name>.meta.json` on the CRS and bounds of an existing NAIP crop, so the roads
step can read it in place of NAIP (`docs/ROADS.md`, section 6). Be polite: the fetcher pauses between files and stops
above a size cap; never commit the tiles.

### Web services (for viewing and tracing)

Cached tiles of the most recent imagery, free, no key, with CORS headers for browser use:

- XYZ / ArcGIS tiles: `https://vginmaps.vdem.virginia.gov/arcgis/rest/services/VBMP_Imagery/MostRecentImagery_WGS/MapServer/tile/{z}/{y}/{x}`
  (Web Mercator, up to zoom 19; z19 is about 0.23 m on the ground at this latitude).
- WMTS: `https://vginmaps.vdem.virginia.gov/arcgis/rest/services/VBMP_Imagery/MostRecentImagery_WGS/MapServer/WMTS/1.0.0/WMTSCapabilities.xml`
- Single years: `.../VBMP_Imagery/VBMP<year>_WGS/MapServer` (true color) and `VBMP<year>_Infrared_WGS` (false color);
  these caches stop at zoom 18, and their `export` endpoint only resamples the cache, so the 3 in detail is in the
  downloaded tiles, not the services.

### Older notes

AvioWeave Sim's live server already shows the "most recent imagery" tiles as its optional photo layer.

Signals review (0.7.0): the VBMP 2022 3-inch (7.5 cm) county tiles (`DO_N17_<sheet>.2022.tif`, Virginia State Plane
North, US feet, EPSG:2283; downloaded for the town area) are used to **look** for signal masts, signal bridges and
crossing gates near the inferred positions. Visible structures are entered as manual corrections with the tile name
in `evidence` (Warren County: one signal cantilever on the Hagerstown District). The photo crops stay private and are
never published (they show houses near the track).

## Known gaps

- Coverage and attributes vary by locality; some localities submit rarely or not at all.
- Parcels are not edge-matched across locality lines and are not survey data.
