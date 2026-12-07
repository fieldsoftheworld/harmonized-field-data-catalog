# Agent guidance — Ireland INSPIRE Geospatial aid application (GSAA) dataset

Ireland field boundaries in the [fiboa](https://github.com/fiboa/specification) schema, 4 editions (2022, 2023, 2024, 2025). Every claim below is quoted from the source, the converter, or measured from the published files; each query was run before it was written down, and its output follows it as comments.

## Access

- Latest edition, stable path: `https://data.source.coop/ftw/harmonized-field-data/ie/latest/ie.parquet`
- One edition: `https://data.source.coop/ftw/harmonized-field-data/ie/year=<year>/<file>.parquet`, e.g. `https://data.source.coop/ftw/harmonized-field-data/ie/year=2025/ie-2025.parquet`
- All editions (hive partitioned): `s3://ftw/harmonized-field-data/ie/year=*/*.parquet` — the S3 form of the same prefix through the Source Cooperative proxy, because `*` needs a listing that plain https does not provide. In DuckDB: `CREATE SECRET sc (TYPE s3, PROVIDER config, ENDPOINT 'data.source.coop', URL_STYLE 'path', REGION 'us-west-2');` then `read_parquet(glob, hive_partitioning = true)` adds the `year` column. No credentials are needed.
- PMTiles for maps: `https://data.source.coop/ftw/harmonized-field-data/ie/year=2025/ie-2025.pmtiles`, layer `ie`; MapLibre styles in `styles/`.

## Quirks that produce silently wrong answers

- **CRS is EPSG:4258, not WGS84.** `ST_Area`/`ST_Distance` return units of that CRS; transform with `ST_Transform(geometry, <source CRS>, <target CRS>, always_xy := true)` (without `always_xy`, DuckDB reads EPSG:4326 as lat/lon) if you need lon/lat, or use `metrics:area`.
- **`metrics:area` is in square metres**, computed by the converter from the geometry (EPSG:6933 when the CRS is not metric). Divide by 10 000 for hectares.
- **`year` is the year the boundaries represent**: the declaration year or season of a register, the year a snapshot was taken, or (for a source covering several years) the year of each field's own `determination:datetime`. `determination:datetime`, where present, is the source's own date for a field.
- **`id` is only guaranteed unique within one edition** (fiboa requires uniqueness per file; it is the source column `gml_id`). Whether an id persists across editions is not verified here; do not join editions on it without checking.
- **`hcat:code` is hierarchical.** The first 4/6/8 digits are increasingly specific crop groups; compare prefixes, not equality, to aggregate (see the crop query below). Source crops without a mapping in the converter's HCAT table have `NULL`. All 1,113,106 rows of the 2025 edition carry one.
- **Some fiboa properties are not columns.** Values constant for the whole file are stored once in the GeoParquet `collection` key-value metadata: `determination:datetime` = `2025-12-31`, `admin:country_code` = `IE`, `crop:code_list` = `https://fiboa.org/code/ie/ie.csv` (2025 edition). Read them with `parquet_kv_metadata()` in DuckDB or `pyarrow.parquet.ParquetFile(f).schema_arrow.metadata[b'collection']`; they differ per edition where the source does.
- The department's INSPIRE bucket serves GSAA_2022 through GSAA_2025; GSAA_2017 through GSAA_2021 answer 403, so the earlier campaigns EuroCrops lists are no longer downloadable there.

## Tested queries

Fields and hectares per edition, through the partition glob:

```sql
INSTALL httpfs; LOAD httpfs;
CREATE SECRET sc (TYPE s3, PROVIDER config, ENDPOINT 'data.source.coop', URL_STYLE 'path', REGION 'us-west-2');
SELECT year, count(*) AS fields, round(sum("metrics:area") / 1e4) AS hectares
FROM read_parquet('s3://ftw/harmonized-field-data/ie/year=*/*.parquet', hive_partitioning = true)
GROUP BY year ORDER BY year;
-- year | fields | hectares
-- 2022 | 1026499 | 4616741.0
-- 2023 | 1117023 | 4966124.0
-- 2024 | 1119949 | 4946224.0
-- 2025 | 1113106 | 4940698.0
```

Largest crop groups in the latest edition (HCAT level 3 = first 6 digits):

```sql
SELECT substr(CAST("hcat:code" AS VARCHAR), 1, 6) AS hcat_group, mode("hcat:name") AS most_common_name,
       count(*) AS fields, round(sum("metrics:area") / 1e4) AS hectares
FROM read_parquet('https://data.source.coop/ftw/harmonized-field-data/ie/latest/ie.parquet')
WHERE "hcat:code" IS NOT NULL
GROUP BY 1 ORDER BY hectares DESC LIMIT 5;
-- hcat_group | most_common_name | fields | hectares
-- 330200 | pasture_meadow_grassland_grass | 992501 | 4423001.0
-- 330101 | spring_barley | 58861 | 301501.0
-- 330109 | temporary_grass | 28179 | 99727.0
-- 330600 | tree_wood_forest | 8531 | 38650.0
-- 330102 | beans | 3517 | 18201.0
```

Fields within about 500 m (0.005°; the CRS is in degrees) of a point given in lon/lat, transforming the point into the data's CRS instead of the data into WGS84:

```sql
INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;
SELECT id, round("metrics:area") AS m2
FROM read_parquet('https://data.source.coop/ftw/harmonized-field-data/ie/latest/ie.parquet')
WHERE ST_Intersects(geometry, ST_Buffer(ST_Transform(ST_Point(-8.2922, 53.4028), 'EPSG:4326', 'EPSG:4258', always_xy := true), 0.005))
LIMIT 5;
-- id | m2
-- idca67a400-6b14-4e1b-b6fb-ea0cf6bb732c | 93079.0
-- id11606677-6fcf-43c4-9dd7-0fe8b3d8c852 | 252383.0
-- id65b5a22b-6139-4193-ad70-c4f61cbb9539 | 93653.0
-- idce4319d1-467b-43a3-9bf7-713f280f5d29 | 81349.0
-- idc9df9fa9-4d2e-4fe9-9f52-6145d238b76b | 89798.0
```

## Related collections

Every collection in this catalog shares the fiboa core columns, so the same queries work across countries; `s3://ftw/harmonized-field-data/*/latest/*.parquet` with `union_by_name = true` reads the newest edition of all of them (see the catalog [AGENTS.md](https://source.coop/ftw/harmonized-field-data/AGENTS.md)).

## Structure

Assets and structural links resolve relative to the object that carries them; there is no `self` link. Source: this collection is generated by [tools/catalogize.py](https://github.com/fieldsoftheworld/harmonized-field-data-catalog/blob/main/tools/catalogize.py) in the catalog repository — fix documentation there.
