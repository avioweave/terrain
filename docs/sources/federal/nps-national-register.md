# National Park Service: National Register of Historic Places

| | |
|---|---|
| Publisher | National Park Service (NPS), Cultural Resources GIS and the National Register of Historic Places program; nomination forms archived by the National Archives (NARA) |
| Datasets | NRHP locations map service (layer 0 points, layer 1 polygons); National Register nomination for the **Front Royal Historic District**, reference number `03000209` (listed 2003), NARA id `41684039` |
| Endpoints | `https://mapservices.nps.gov/arcgis/rest/services/cultural_resources/nrhp_locations/MapServer` ; nomination record https://catalog.archives.gov/id/41684039 |
| Format | ArcGIS REST; nomination as a scanned PDF |
| Cadence | map service updated as listings change; nominations are fixed documents |
| License | NPS data: public domain (US government work). Nomination: the federal form's facts are public; NARA marks the file "Some of the materials in this file may be subject to copyright" (photos, maps, attached material) |
| Credit line | Historic places: National Park Service, National Register of Historic Places |
| Status | **in development** (historic district outline and period of significance for building styles) |
| Checked | 2026-12-29 (map service copyright text: "Matt Stutts, Cultural Resources GIS, National Park Service"; NARA record page returned 200) |

## License and how it was verified

The map service is NPS-produced. Its copyright field names the NPS GIS author and its features carry the note "This
data is provided for general reference. Its use does not constitute, replace, or satisfy consultation, review, or
compliance requirements under Section 106 of the NHPA." Carry that note where the layer is shown.

For the nomination, the NARA record says access is unrestricted, but its use restriction is "Restricted - Possibly:
Copyright". So use **facts only** (the section 10 UTM reference points, acreage, period of significance); don't copy
photos, maps or prose, and don't keep the PDF.

## How to download

```sh
S=https://mapservices.nps.gov/arcgis/rest/services/cultural_resources/nrhp_locations/MapServer
curl -s "$S/0/query?geometry=-78.40,38.80,-78.00,39.05&geometryType=esriGeometryEnvelope&inSR=4326&outFields=*&outSR=4326&f=geojson" > nrhp-points.geojson
curl -s "$S/1/query?geometry=-78.40,38.80,-78.00,39.05&geometryType=esriGeometryEnvelope&inSR=4326&outFields=*&outSR=4326&f=geojson" > nrhp-polygons.geojson
```

Nomination PDF: `https://catalog.archives.gov/api/v2/records/search?naId=41684039` lists the digital objects
(`objectUrl`); `pdftotext` extracts the text.

## What we use

- Individually listed buildings (points) to flag historic structures.
- The Front Royal Historic District has only a generalized point in the map service (its record notes it "was not
  originally included in NRIS Spatial.mdb"). Its outline is rebuilt as a polygon through the nomination's six UTM
  references (NAD27, zone 17 assumed for a pre-2010 form), with the period of significance 1788-1953.

## Known gaps

- The UTM-reference polygon is a circumscribing shape (about 286 acres against the form's "approximately 170 acres"):
  it overshoots the real property-line boundary. Label it approximate.
- The town's own exact district outline exists but has no reuse terms (see [../town/front-royal-va.md](../town/front-royal-va.md)).

## Privacy

Nominations list owners and addresses of contributing buildings: don't extract them.
