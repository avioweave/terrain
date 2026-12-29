# Data sources

All raw downloads go to `data/` (git-ignored). Nothing raw is committed.

## USDA NAIP (public domain)
4-band (R, G, B, NIR), 0.3 m, via Microsoft Planetary Computer STAC (`naip` collection), cropped to the box with COG
range reads (`avt/fetch.py`); never whole quarter-quads. The newest year over the box is used.

License: NAIP is produced by the USDA Farm Service Agency (FSA) and is in the public domain as a work of the US
government. Planetary Computer's STAC metadata labels the `naip` collection `"license": "proprietary"`; that is
Planetary Computer's generic label for data without an SPDX license id (the collection has no license link); it does
not add restrictions to the USDA imagery. The code reads the imagery from Planetary Computer's Azure copy (`naipeuwest.blob.core.windows.net`) only because it
supports cheap range reads; the same imagery is distributed by USDA FSA's Aerial Photography Field Office and on USGS EarthExplorer.

| Box | Year | NAIP items | Crop (GeoTIFF, EPSG:26917, deflate) | sha256 of crop |
|---|---|---|---|---|
| front_royal_downtown (2 x 2 km) | 2025 (flown 2025-06-29) | `va_m_3807807_sw_17_030_20250629`, `va_m_3807807_se_17_030_20250629` | 157,088,010 bytes | `b11397dbf85497c27881910bf8ee6f9f1709235c9ae4fcbb8b1da76a9864cd34` |
| front_royal_airport (1 x 1 km) | 2025 (flown 2025-06-29) | `va_m_3807807_sw_17_030_20250629`, `va_m_3807806_se_17_030_20250629` | 35,264,471 bytes | `ba8c7dcccbae107ccf8d7711c4e77b139a71dd2619a646aaf58ead76a370d465` |

Source URL pattern: `https://naipeuwest.blob.core.windows.net/naip/v002/va/2025/va_030cm_2025/38078/<item>.tif`
(STAC item: `https://planetarycomputer.microsoft.com/api/stac/v1/collections/naip/items/<item>`).
The sha256 is of our cropped GeoTIFF, not of the source quarter-quad.
Crop bytes and sha256 above are from the original pilot run; a rerun with other library versions may write
a slightly different file (a 2026-12-29 rerun of the airport box gave 35,050,035 bytes).

## OpenStreetMap (ODbL)
Roads, buildings, water, parking and wooded areas from the Overpass API for each box (`avt/vector.py`).
Data (c) OpenStreetMap contributors, ODbL: https://www.openstreetmap.org/copyright. Any published derivative must carry
this credit (the preview HTML does).

## NLCD land cover (public domain)
NLCD 2021 Land Cover (CONUS), 30 m, fetched per box from the MRLC GeoServer WMS
(`https://www.mrlc.gov/geoserver/mrlc_display/NLCD_2021_Land_Cover_L48/wms`). The palette index is mapped back to NLCD
class codes by nearest legend color. Used only as a weak prior for forest and crop/field.
Planetary Computer's NLCD collection returned no items for this area, hence the WMS.
