# Field boundaries for Austria

**Crop Field boundaries for Austria - INVEKOS Schläge Österreich.**

This layer includes all field uses recorded by the applicants, which serve as the basis for the funding process. A field
is a contiguous area of a piece of land that is cultivated for a growing season with only one crop (field use type) and
uniform management requirements or as a landscape element type in accordance with Annex 1 of the regulation of the responsible
Federal Ministry with horizontal rules for the area of the Common Agricultural Policy (Horizontal CAP Regulation)
StF: BGBl. II No. 100/2015 or is simply maintained in good agricultural and ecological condition in accordance with
Art. 94 of Regulation (EU) No. 1306/2013 and is digitized in the GIS as a polygon or as a point.

- **Source data provider:** [Agrarmarkt Austria](https://geometadatensuche.inspire.gv.at/metadatensuche/inspire/api/records/9db8a0c3-e92a-4df4-9d55-8210e326a7ed)
- **License:** CC-BY-4.0
- **Editions:** 2015, 2016, 2017, 2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025, 2026 (one GeoParquet per year)
- **Fields in the latest edition (2026):** 2,932,674
- **Coordinate reference system:** EPSG:3035 in 2015, 2016 and 2017, a CRS without an authority code in 2018, 2019 and 2020, EPSG:31287 in 2021, 2022, 2023, 2024, 2025 and 2026 (as published by the source; not reprojected)
- **Converted with:** fiboa-cli 0.21.0 and 0.30.0+g58c3ab4f9555, vecorel-cli 0.4.0 and 0.2.16 and 0.4.4 ([converter](https://github.com/fiboa/cli/blob/main/fiboa_cli/datasets/at.py))
- **Data survey:** [AT.md](https://github.com/fiboa/data-survey/blob/main/data/AT.md)

Browse this collection in the [data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/ftw/harmonized-field-data/at/collection.json), or start from the [AGENTS.md](https://source.coop/ftw/harmonized-field-data/at/AGENTS.md) for tested queries.

## Files

| Year | Fields | GeoParquet | PMTiles | STAC item |
|---|---:|---|---|---|
| 2015 | 2,499,283 | [741.1 MB](https://data.source.coop/ftw/harmonized-field-data/at/year=2015/at-2015.parquet) | — | [at-2015.json](https://data.source.coop/ftw/harmonized-field-data/at/year=2015/at-2015.json) |
| 2016 | 2,492,555 | [729.2 MB](https://data.source.coop/ftw/harmonized-field-data/at/year=2016/at-2016.parquet) | — | [at-2016.json](https://data.source.coop/ftw/harmonized-field-data/at/year=2016/at-2016.json) |
| 2017 | 2,505,150 | [733.5 MB](https://data.source.coop/ftw/harmonized-field-data/at/year=2017/at-2017.parquet) | — | [at-2017.json](https://data.source.coop/ftw/harmonized-field-data/at/year=2017/at-2017.json) |
| 2018 | 2,523,190 | [488.0 MB](https://data.source.coop/ftw/harmonized-field-data/at/year=2018/at-2018.parquet) | — | [at-2018.json](https://data.source.coop/ftw/harmonized-field-data/at/year=2018/at-2018.json) |
| 2019 | 2,529,896 | [508.9 MB](https://data.source.coop/ftw/harmonized-field-data/at/year=2019/at-2019.parquet) | — | [at-2019.json](https://data.source.coop/ftw/harmonized-field-data/at/year=2019/at-2019.json) |
| 2020 | 2,614,636 | [535.8 MB](https://data.source.coop/ftw/harmonized-field-data/at/year=2020/at-2020.parquet) | — | [at-2020.json](https://data.source.coop/ftw/harmonized-field-data/at/year=2020/at-2020.json) |
| 2021 | 2,610,511 | [551.7 MB](https://data.source.coop/ftw/harmonized-field-data/at/year=2021/at-2021.parquet) | — | [at-2021.json](https://data.source.coop/ftw/harmonized-field-data/at/year=2021/at-2021.json) |
| 2022 | 2,603,946 | [558.9 MB](https://data.source.coop/ftw/harmonized-field-data/at/year=2022/at-2022.parquet) | — | [at-2022.json](https://data.source.coop/ftw/harmonized-field-data/at/year=2022/at-2022.json) |
| 2023 | 2,947,754 | [808.6 MB](https://data.source.coop/ftw/harmonized-field-data/at/year=2023/at-2023.parquet) | — | [at-2023.json](https://data.source.coop/ftw/harmonized-field-data/at/year=2023/at-2023.json) |
| 2024 | 2,956,449 | [811.4 MB](https://data.source.coop/ftw/harmonized-field-data/at/year=2024/at-2024.parquet) | — | [at-2024.json](https://data.source.coop/ftw/harmonized-field-data/at/year=2024/at-2024.json) |
| 2025 | 2,949,054 | [812.8 MB](https://data.source.coop/ftw/harmonized-field-data/at/year=2025/at-2025.parquet) | — | [at-2025.json](https://data.source.coop/ftw/harmonized-field-data/at/year=2025/at-2025.json) |
| 2026 | 2,932,674 | [811.7 MB](https://data.source.coop/ftw/harmonized-field-data/at/year=2026/at-2026.parquet) | [610.4 MB](https://data.source.coop/ftw/harmonized-field-data/at/year=2026/at-2026.pmtiles) | [at-2026.json](https://data.source.coop/ftw/harmonized-field-data/at/year=2026/at-2026.json) |

The latest edition is also available at a stable path: [at/latest/at.parquet](https://data.source.coop/ftw/harmonized-field-data/at/latest/at.parquet). All editions together through the S3 glob `s3://ftw/harmonized-field-data/at/year=*/*.parquet` (see the [AGENTS.md](https://source.coop/ftw/harmonized-field-data/at/AGENTS.md) for the DuckDB setup; plain https cannot expand `*`).

The 2015, 2016 and 2017 editions, which the source above does not offer, come from Field boundaries for Austria — EuroCrops V2 (Joint Research Centre, European Commission, converter `ec_at`), under CC-BY-4.0; attribution: European Commission, Joint Research Centre — EuroCropsV2; their items carry those terms.

## Columns

| Column | Type | Description |
|---|---|---|
| `id` | string | An identifier for the field. ([spec](https://github.com/fiboa/specification/blob/main/core/README.md)) |
| `geometry` | binary | A geometry that reflects the footprint of the field, usually a Polygon. Stored in the source CRS (see `proj:code`), not reprojected. ([spec](https://github.com/fiboa/specification/blob/main/core/README.md)) |
| `crop:code` | string | The crop code, from the code list of the source. ([spec](https://github.com/fiboa/crop-extension/blob/main/README.md)) |
| `crop:name` | string | Crop name in the original language. ([spec](https://github.com/fiboa/crop-extension/blob/main/README.md)) |
| `metrics:area` | float | Area of the field, in square meters (m²). Must be > 0 and <= 1,000,000,000. ([spec](https://github.com/fiboa/specification/blob/main/core/README.md)) |
| `determination:datetime` | timestamp[ms, tz=UTC] | The last timestamp at which the field did exist and was observed. ([spec](https://github.com/fiboa/specification/blob/main/core/README.md)) |
| `hcat:name_en` | string | The original crop name translated into English. ([spec](https://github.com/fiboa/hcat-extension/blob/main/README.md)) |
| `hcat:name` | string | The machine-readable HCAT name of the crop (Hierarchical Crop and Agriculture Taxonomy, EuroCrops). ([spec](https://github.com/fiboa/hcat-extension/blob/main/README.md)) |
| `hcat:code` | uint32 | The 10-digit HCAT code indicating the hierarchy of the crop. The first 4, 6, 8 digits select increasingly specific crop groups. ([spec](https://github.com/fiboa/hcat-extension/blob/main/README.md)) |
| `bbox` | struct<xmin: double, ymin: double, xmax: double, ymax: double> | The bounding box of the field. Per-feature covering column (GeoParquet 1.1), in the source CRS. ([spec](https://github.com/fiboa/specification/blob/main/core/README.md)) |
| `collection` | string | The identifier of the collection. ([spec](https://github.com/fiboa/specification/blob/main/core/README.md)) *(not a column in the 2026 edition)* |

Properties that are the same for every field are stored once, in the GeoParquet file's `collection` metadata rather than as columns (latest edition shown; a client reading only the table will not see them):

- `admin:country_code`: `AT`
- `crop:code_list`: `https://fiboa.org/code/at/at.csv`

## Access

Query the published files in place with DuckDB; nothing needs downloading first.

```sql
INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;
SELECT count(*) AS fields, round(sum("metrics:area") / 1e4) AS hectares
FROM read_parquet('https://data.source.coop/ftw/harmonized-field-data/at/latest/at.parquet');
-- fields | hectares
-- 2932674 | 3147965.0
```

## Provenance

This catalog is a mirror: the data is produced and licensed by [Agrarmarkt Austria](https://geometadatensuche.inspire.gv.at/metadatensuche/inspire/api/records/9db8a0c3-e92a-4df4-9d55-8210e326a7ed) and republished here as cloud-native GeoParquet and PMTiles by Fields of the World. Each edition was downloaded from the source and converted with the software named below:

- 2015: converted 2026-10-15 with fiboa-cli 0.21.0, vecorel-cli 0.4.0 from <https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/DRLL/EuroCropsV2/gpqtv202/at_2015.parquet>
- 2016: converted 2026-10-15 with fiboa-cli 0.21.0, vecorel-cli 0.4.0 from <https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/DRLL/EuroCropsV2/gpqtv202/at_2016.parquet>
- 2017: converted 2026-10-15 with fiboa-cli 0.21.0, vecorel-cli 0.4.0 from <https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/DRLL/EuroCropsV2/gpqtv202/at_2017.parquet>
- 2018: converted 2026-09-03 with fiboa-cli 0.21.0, vecorel-cli 0.2.16 from <https://inspire.lfrz.gv.at/009501/ds/inspire_schlaege_2018_polygon.gpkg.zip>
- 2019: converted 2026-09-03 with fiboa-cli 0.21.0, vecorel-cli 0.2.16 from <https://inspire.lfrz.gv.at/009501/ds/inspire_schlaege_2019_polygon.gpkg.zip>
- 2020: converted 2026-09-03 with fiboa-cli 0.21.0, vecorel-cli 0.2.16 from <https://inspire.lfrz.gv.at/009501/ds/inspire_schlaege_2020_polygon.gpkg.zip>
- 2021: converted 2026-09-03 with fiboa-cli 0.21.0, vecorel-cli 0.2.16 from <https://inspire.lfrz.gv.at/009501/ds/inspire_schlaege_2021_polygon.gpkg.zip>
- 2022: converted 2026-12-06 with fiboa-cli 0.30.0+g58c3ab4f9555, vecorel-cli 0.4.4 from <https://inspire.lfrz.gv.at/009501/ds/inspire_schlaege_2022-2_polygon.gpkg.zip>
- 2023: converted 2026-09-04 with fiboa-cli 0.21.0, vecorel-cli 0.2.16 from <https://inspire.lfrz.gv.at/009501/ds/inspire_schlaege_2023-2_polygon.gpkg.zip>
- 2024: converted 2026-09-04 with fiboa-cli 0.21.0, vecorel-cli 0.2.16 from <https://inspire.lfrz.gv.at/009501/ds/inspire_schlaege_2024-2_polygon.gpkg.zip>
- 2025: converted 2026-12-05 with fiboa-cli 0.30.0+g58c3ab4f9555, vecorel-cli 0.4.4 from <https://inspire.lfrz.gv.at/009501/ds/inspire_schlaege_2025-2_polygon.gpkg.zip>
- 2026: converted 2026-12-05 with fiboa-cli 0.30.0+g58c3ab4f9555, vecorel-cli 0.4.4 from <https://inspire.lfrz.gv.at/009501/ds/inspire_schlaege_2026-1_polygon.gpkg.zip>

The conversion is deterministic and lives in [fiboa-cli](https://github.com/fiboa/cli); changes to how a column is mapped are made there, not in this catalog.

## License

CC-BY-4.0. Attribute the data to Agrarmarkt Austria. The 2015, 2016 and 2017 editions, which the source above does not offer, come from Field boundaries for Austria — EuroCrops V2 (Joint Research Centre, European Commission, converter `ec_at`), under CC-BY-4.0; attribution: European Commission, Joint Research Centre — EuroCropsV2; their items carry those terms.
