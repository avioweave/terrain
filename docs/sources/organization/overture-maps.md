# Overture Maps Foundation: buildings

| | |
|---|---|
| Publisher | Overture Maps Foundation (a Linux Foundation project) |
| Dataset | Overture buildings theme (`theme=buildings/type=building`), latest release **2026-12-16.0** (checked 2026-12-29; previous 2026-11-18.0) |
| Landing pages | https://docs.overturemaps.org/getting-data/ ; attribution https://docs.overturemaps.org/attribution/ |
| Storage | `s3://overturemaps-us-west-2/release/<release>/theme=buildings/type=building/*` (also on Azure); public, no account |
| Format | GeoParquet |
| Cadence | monthly releases; ids are stable across releases where the source feature is unchanged |
| License | buildings theme: ODbL 1.0 |
| Credit line | © OpenStreetMap contributors, Overture Maps Foundation (add the other source credits Overture lists when such features are used, below) |
| Status | **in development** (footprints and heights where OSM and VGIN have none) |
| Checked | 2026-12-29 (attribution page read; release list from the S3 bucket) |

## License and how it was verified

The attribution page, Buildings section: "License for theme: ODbL © OpenStreetMap contributors. Available under the
Open Database License." It then lists the other contributors folded into the theme, each with its own terms:
"Esri Community Maps contributors. Available under CC BY 4.0", "Global ML Building Footprints. Licensed by Microsoft
under the Open Database License", "Google Open Buildings. Available under CC BY 4.0", "USGS 3D Elevation Program
Digital Elevation Program", and others. Each feature's `sources` column names its dataset, so filter or credit
accordingly: in a downtown Front Royal, Virginia test box (release 2026-12-16.0, checked 2026-12-29) the source
entries were OpenStreetMap 1,005 and Microsoft ML Buildings 4,318, nothing else; if a build keeps Esri or Google
features, add their CC BY credit. Count them for your own area:

```sql
SELECT s.dataset, count(*) FROM (
  SELECT unnest(sources) AS s
  FROM read_parquet('s3://overturemaps-us-west-2/release/2026-12-16.0/theme=buildings/type=building/*', hive_partitioning=1)
  WHERE bbox.xmin > -78.21 AND bbox.xmax < -78.17 AND bbox.ymin > 38.90 AND bbox.ymax < 38.94
) GROUP BY 1;
```

Other Overture themes have different licenses (places: Meta CDLA Permissive 2.0, Foursquare Apache 2.0,
AllThePlaces CC0). Check the theme you read.

## How to download

List releases, then read one bounding box with DuckDB (spatial and httpfs extensions):

```sh
curl -s 'https://overturemaps-us-west-2.s3.amazonaws.com/?list-type=2&prefix=release/&delimiter=/' | grep -o 'release/[^<]*'
```

```sql
INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;
SET s3_region='us-west-2';
COPY (
  SELECT id, height, num_floors, class, sources, geometry
  FROM read_parquet('s3://overturemaps-us-west-2/release/2026-12-16.0/theme=buildings/type=building/*', hive_partitioning=1)
  WHERE bbox.xmin > -78.40 AND bbox.xmax < -78.00 AND bbox.ymin > 38.80 AND bbox.ymax < 39.05
) TO 'buildings.geojson' WITH (FORMAT GDAL, DRIVER 'GeoJSON');
```

The bbox struct filter lets DuckDB skip most of the files (a 4 x 4 km box took about a minute). No script in this
repo downloads Overture yet.

## What we use

Footprint geometry, `height` (Microsoft ML heights or OSM tags where present), `class`, `id` (to keep track of
which footprints come from an open source), `sources`.

## Known gaps

- ML footprints are blocky and can merge attached buildings; heights are estimates.
- Coverage is a mix: where OSM has a building, Overture uses it; elsewhere ML footprints fill in.

## Privacy

The buildings theme has no addresses or owners. The places theme has business names, some of them personal names
(home businesses): if used, keep categories only, never names on houses.
