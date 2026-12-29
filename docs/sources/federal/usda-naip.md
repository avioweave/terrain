# USDA NAIP aerial imagery

| | |
|---|---|
| Publisher | USDA Farm Service Agency (FSA), Aerial Photography Field Office |
| Dataset | National Agriculture Imagery Program (NAIP), 4-band (red, green, blue, near-infrared) |
| Ids used | Planetary Computer STAC collection `naip`; items below |
| Landing page | https://www.fsa.usda.gov/programs-and-services/aerial-photography/imagery-programs/naip-imagery/ |
| Our access | Microsoft Planetary Computer STAC `https://planetarycomputer.microsoft.com/api/stac/v1/collections/naip` (Azure copy) |
| Format | Cloud-optimized GeoTIFF, one file per quarter-quad, UTM (EPSG:269xx) |
| Resolution / cadence | 0.3 m (2025 Virginia), 0.6 m in older years; each state flown about every 2-3 years, leaf-on |
| License | Public domain (US government work, 17 U.S.C. 105) |
| Credit line | Imagery: USDA Farm Service Agency, National Agriculture Imagery Program (NAIP) |
| Status | **used** (`avt/fetch.py`) |
| Checked | 2026-12-29 |

## License and how it was verified

NAIP is produced by USDA FSA, a US government agency, so it has no copyright. Planetary Computer's STAC metadata for the
collection says `"license": "proprietary"` and lists USDA FSA as `producer, licensor`; it has no license link.
"proprietary" is Planetary Computer's generic label for data without an SPDX license id, not a USDA restriction. Check
it yourself:

```sh
curl -s https://planetarycomputer.microsoft.com/api/stac/v1/collections/naip | python3 -m json.tool | grep -A3 -E '"license"|"providers"'
```

The same imagery is distributed by USDA FSA APFO and on USGS EarthExplorer. This repo reads the Azure copy
(`naipeuwest.blob.core.windows.net`) only because it supports cheap HTTP range reads. See
[organization/microsoft.md](../organization/microsoft.md) for the host.

## How to download

`avt/fetch.py` searches the STAC API for items over the box (newest year first), signs the URLs with the
`planetary-computer` package, and reads only the needed window of each COG (range reads, never whole quarter-quads).
Run it through the pipeline:

```sh
.venv/bin/python -m avt.pipeline configs/front_royal_airport.example.json   # writes data/<name>.naip.tif
```

Source URL pattern: `https://naipeuwest.blob.core.windows.net/naip/v002/va/2025/va_030cm_2025/38078/<item>.tif`;
STAC item: `https://planetarycomputer.microsoft.com/api/stac/v1/collections/naip/items/<item>`.

## Pilot boxes (Warren County, VA)

| Box | Year | NAIP items | Crop (GeoTIFF, EPSG:26917, deflate) | sha256 of crop |
|---|---|---|---|---|
| front_royal_downtown (2 x 2 km) | 2025 (flown 2025-06-29) | `va_m_3807807_sw_17_030_20250629`, `va_m_3807807_se_17_030_20250629` | 157,088,010 bytes | `b11397dbf85497c27881910bf8ee6f9f1709235c9ae4fcbb8b1da76a9864cd34` |
| front_royal_airport (1 x 1 km) | 2025 (flown 2025-06-29) | `va_m_3807807_sw_17_030_20250629`, `va_m_3807806_se_17_030_20250629` | 35,264,471 bytes | `ba8c7dcccbae107ccf8d7711c4e77b139a71dd2619a646aaf58ead76a370d465` |

The sha256 is of our cropped GeoTIFF, not of the source quarter-quad. Bytes and sha256 are from the original pilot
run; a rerun with other library versions may write a slightly different file (a 2026-12-29 rerun of the airport box
gave 35,050,035 bytes).

## What we use

All four bands, averaged to a 1 m grid: NDVI from red and near-infrared, brightness, chroma and local texture drive
the material rules (`avt/classify.py`). A 4-8 m color tint is also derived.

Roads and markings (`avt/roads.py`, `avt/markings.py`, since 0.4.0) read the same crops at their native resolution
(0.3 m for Virginia 2025): perpendicular profiles across each road for the paved edges, the median pavement color
every 5 m, and paint (white, yellow, blue) for line runs and marking symbols. Nothing from the photo is published:
the layers carry outlines, colors and marking references only.

## Known gaps

- One flight per cycle, early summer: shadows, leaf-on canopy hides roads and small streams.
- The 2025 Virginia flight is bright and low-contrast; asphalt and concrete overlap in brightness (see
  [../../PILOT.md](../../PILOT.md)).
- Seams between flight lines and quarter-quads can differ in color.

## Privacy

0.3 m imagery shows houses, yards and cars. Keep photo crops local; publish only material maps, and aerial photo
examples only of non-residential ground (the airport, forest, fields).
