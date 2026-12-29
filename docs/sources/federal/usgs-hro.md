# USGS high-resolution orthoimagery (HRO) and The National Map imagery: evaluated, not used

| | |
|---|---|
| Publisher | U.S. Geological Survey, National Geospatial Program (The National Map) |
| Datasets | High Resolution Orthoimagery (HRO, mostly 2000s-2010s urban areas, 1 ft and better); `USGSNAIPPlus` image service (NAIP plus HRO); `USGSImageryOnly` cached basemap |
| Services | https://imagery.nationalmap.gov/arcgis/rest/services/USGSNAIPPlus/ImageServer, https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer |
| License | public domain (US government work; The National Map calls its orthoimagery downloads "public domain") |
| Credit line | Imagery: U.S. Geological Survey, The National Map |
| Status | **not used** (nothing sharper than NAIP for Warren County, Virginia) |
| Checked | 2026-12-29 |

## What was checked

- **HRO.** The TNM Access API dataset list (`https://tnmaccess.nationalmap.gov/api/v1/datasets`) no longer offers an
  HRO product; only "Imagery - NAIP" is listed under imagery. Older HRO is a bulk request by e-mail to USGS
  (`bulkdatainfo@usgs.gov`) and was collected mainly for large urban areas; none is known for Warren County.
- **NAIP Plus.** At Front Royal the service returns NAIP footprints (`agency` USDA, 0.6 m in its catalog), so it adds
  nothing over the 0.3 m NAIP 2025 that `avt/fetch.py` already reads from Planetary Computer.
- **Imagery basemap.** The cached `USGSImageryOnly` service stops at zoom 16 (about 2 m); fine for looking, too coarse
  for detection. AvioWeave Trace offers it as its default basemap.

## For another area

Query the NAIP Plus footprints at your point (`/query` with `geometry=<lon>,<lat>&geometryType=esriGeometryPoint&inSR=4326&outFields=*`)
and look at `agency`, `resolution_value` and `Year`: a non-USDA agency there means a state or local partner's HRO.
For Virginia the better route is the state program, [VBMP](../state/vgin-vbmp.md#orthoimagery) (CC0, 1 ft statewide,
3 in in some towns).
