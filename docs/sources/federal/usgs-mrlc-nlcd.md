# NLCD land cover (USGS / MRLC)

| | |
|---|---|
| Publisher | U.S. Geological Survey, for the Multi-Resolution Land Characteristics Consortium (MRLC) |
| Dataset | National Land Cover Database (NLCD) 2021 Land Cover, CONUS (`NLCD_2021_Land_Cover_L48`) |
| Landing page | https://www.mrlc.gov/data |
| Our access | MRLC GeoServer WMS `https://www.mrlc.gov/geoserver/mrlc_display/NLCD_2021_Land_Cover_L48/wms` |
| Format | 30 m raster, NLCD class codes (11 water ... 95 emergent wetlands); via WMS as a colored PNG |
| Cadence | editions 2001-2021 every 2-3 years; Annual NLCD (1985 onward) is a newer separate product |
| License | Public domain (US government work, 17 U.S.C. 105) |
| Credit line | Land cover: NLCD 2021, U.S. Geological Survey / MRLC |
| Status | **used** (`avt/vector.py fetch_nlcd`) |
| Checked | 2026-12-29 |

## License and how it was verified

NLCD is a USGS product (with MRLC federal partners) and is distributed without restrictions as public domain. The
mrlc.gov pages block scripted fetches, so read the data page in a browser. The credit line names USGS and MRLC.

## How to download

`avt/vector.py` requests a WMS `GetMap` for the box at the grid size, then maps each palette color back to the NLCD
class by the nearest legend color. It runs inside the pipeline (cached as `data/<name>.nlcd.tif`). Planetary
Computer's NLCD collection returned no items for this area, hence the WMS.

For exact class codes without color matching, the download WCS works too:
`https://www.mrlc.gov/geoserver/mrlc_download/wcs` with coverage `mrlc_download__NLCD_2021_Land_Cover_L48`
(EPSG:5070, 30 m). The same service has impervious surface coverages
(`mrlc_download__NLCD_<year>_Impervious_L48`), useful for dating construction after 2001.

## What we use

Class codes only, as a weak prior for forest (41-43) and crop/field (81-82). OSM and the image decide everything else.

## Known gaps

- 30 m cells: where NLCD decides, edges follow its grid.
- 2021 data; newer clearing or construction is missing.
- Color matching from the WMS can mislabel a cell if the server's styling changes; the WCS avoids that.

## Privacy

None (30 m land cover classes).
