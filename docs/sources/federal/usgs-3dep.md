# USGS 3D Elevation Program (3DEP): lidar and DEMs

| | |
|---|---|
| Publisher | U.S. Geological Survey (USGS), National Geospatial Program |
| Datasets | Lidar point cloud project `VA_NorthernShenandoah_2020_D20` (Warren County example tile `17spd425110`); 1 m DEM (same project); 1/3 and 1 arc-second seamless DEMs |
| Landing page | https://www.usgs.gov/3d-elevation-program ; downloader https://apps.nationalmap.gov/downloader/ |
| Staged files | lidar: `https://rockyweb.usgs.gov/vdelivery/Datasets/Staged/Elevation/LPC/Projects/VA_NorthernShenandoah_2020_D20/` ; DEMs: `https://prd-tnm.s3.amazonaws.com/StagedProducts/Elevation/` (`1m/Projects/<project>/TIFF/`, `13/TIFF/current/<n39w079>/`) ; lidar also as Entwine Point Tiles at `https://s3-us-west-2.amazonaws.com/usgs-lidar-public/` |
| Format | LAZ (lidar, NAD83(2011) UTM 17N, EPSG:6346 for this project); GeoTIFF DEMs, heights in meters NAVD88 |
| Cadence | one-time collections per project (this one flown 2020); new projects replace coverage over years |
| License | Public domain (US government work, 17 U.S.C. 105) |
| Credit line | Elevation and lidar: U.S. Geological Survey, 3D Elevation Program (3DEP) |
| Status | **in development** (building heights and roof shapes) |
| Checked | 2026-12-29 |

## License and how it was verified

3DEP products are produced under USGS contracts and distributed by USGS as public domain; USGS's copyright policy
(https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits) asks for a credit line and says
USGS-authored data is not copyrighted. That page blocks scripted fetches, so open it in a browser. The credit line
above follows its suggested form.

## How to download

Find the tile names in The National Map downloader (dataset "Lidar Point Cloud (LPC)" or "Elevation Products
(3DEP)"), or ask the TNM Access API, which returns the exact download URL:

```sh
curl -s 'https://tnmaccess.nationalmap.gov/api/v1/products?datasets=Lidar%20Point%20Cloud%20(LPC)&q=17spd425110&max=5'
curl -O https://rockyweb.usgs.gov/vdelivery/Datasets/Staged/Elevation/LPC/Projects/VA_NorthernShenandoah_2020_D20/VA_NShenandoah_1_2020/LAZ/USGS_LPC_VA_NorthernShenandoah_2020_D20_17spd425110.laz
```

(61,885,946 bytes; TNM publication date 2021-12-22. The rockyweb folder listing rate-limits scripted clients with
HTTP 429; use the API and space out requests.) For a bounding box use `&bbox=<west>,<south>,<east>,<north>` instead
of `q=`. For DEMs read only a
window with GDAL `/vsicurl/` instead of downloading whole tiles. No script in this repo downloads 3DEP yet.

## What we use

Points above the bare-earth DEM (height above ground, number of returns): single-return roof points give building
heights and roof pitch; first returns give canopy heights. DEMs give ground height.

## Known gaps

- One downtown tile was fitted in the Warren County trial; most of the county has no per-building lidar fit yet.
- 2020 collection: buildings built after 2020 are missing; leaf-off flight, so canopy height is less reliable than
  roof height.
- Roof fits fail on dormers, chimneys, overhanging trees and footprint/lidar offsets; keep only high-confidence fits.

## Privacy

Point clouds are not photos and carry no names, but per-house roof details are still house-level data: publish them
only as part of generic building shapes, never labeled with addresses.
