# Agent guidance — Spain Balearic Islands Crop fields

Spain Balearic Islands field boundaries in the [fiboa](https://github.com/fiboa/specification) schema, 5 editions (2022, 2023, 2024, 2025, 2026). Every claim below is quoted from the source, the converter, or measured from the published files; each query was run before it was written down, and its output follows it as comments.

## Access

- Latest edition, stable path: `https://data.source.coop/ftw/harmonized-field-data/es_ib/latest/es_ib.parquet`
- One edition: `https://data.source.coop/ftw/harmonized-field-data/es_ib/year=<year>/<file>.parquet`, e.g. `https://data.source.coop/ftw/harmonized-field-data/es_ib/year=2026/es_ib-2026.parquet`
- All editions (hive partitioned): `s3://ftw/harmonized-field-data/es_ib/year=*/*.parquet` — the S3 form of the same prefix through the Source Cooperative proxy, because `*` needs a listing that plain https does not provide. In DuckDB: `CREATE SECRET sc (TYPE s3, PROVIDER config, ENDPOINT 'data.source.coop', URL_STYLE 'path', REGION 'us-west-2');` then `read_parquet(glob, hive_partitioning = true)` adds the `year` column. No credentials are needed.
- PMTiles for maps: `https://data.source.coop/ftw/harmonized-field-data/es_ib/year=2026/es_ib-2026.pmtiles`, layer `es_ib`; MapLibre styles in `styles/`.

## Quirks that produce silently wrong answers

- **CRS is EPSG:4326 (lon/lat in degrees).** `ST_Area`/`ST_Distance` return square degrees and degrees; transform to a metric CRS with `ST_Transform(geometry, <source CRS>, <target CRS>, always_xy := true)` (without `always_xy`, DuckDB reads EPSG:4326 as lat/lon), or use `metrics:area`.
- **`metrics:area` is in square metres** (source column `DN_SURFACE`; where the source value is missing or 0 the converter computed it from the geometry, in EPSG:6933 when the CRS is not metric). Divide by 10 000 for hectares.
- **`year` is the year the boundaries represent**: the declaration year or season of a register, the year a snapshot was taken, or (for a source covering several years) the year of each field's own `determination:datetime`. `determination:datetime`, where present, is the source's own date for a field.
- **`id` is only guaranteed unique within one edition** (fiboa requires uniqueness per file; it is the source column `DN_OID`). Whether an id persists across editions is not verified here; do not join editions on it without checking.
- **`hcat:code` is hierarchical.** The first 4/6/8 digits are increasingly specific crop groups; compare prefixes, not equality, to aggregate (see the crop query below). Source crops without a mapping in the converter's HCAT table (`https://fiboa.org/code/es/sigpac/land_use.csv`) have `NULL`. All 350,127 rows of the 2026 edition carry one.
- **Some fiboa properties are not columns.** Values constant for the whole file are stored once in the GeoParquet `collection` key-value metadata: `admin:country_code` = `ES`, `admin_province_code` = `07`, `admin:subdivision_code` = `IB`, `crop:code_list` = `https://fiboa.org/code/es/sigpac/land_use.csv` (2026 edition). Read them with `parquet_kv_metadata()` in DuckDB or `pyarrow.parquet.ParquetFile(f).schema_arrow.metadata[b'collection']`; they differ per edition where the source does.

## Tested queries

Fields and hectares per edition, through the partition glob:

```sql
INSTALL httpfs; LOAD httpfs;
CREATE SECRET sc (TYPE s3, PROVIDER config, ENDPOINT 'data.source.coop', URL_STYLE 'path', REGION 'us-west-2');
SELECT year, count(*) AS fields, round(sum("metrics:area") / 1e4) AS hectares
FROM read_parquet('s3://ftw/harmonized-field-data/es_ib/year=*/*.parquet', hive_partitioning = true)
GROUP BY year ORDER BY year;
-- year | fields | hectares
-- 2022 | 478032 | 342459.0
-- 2023 | 463156 | 340793.0
-- 2024 | 350849 | 294805.0
-- 2025 | 415160 | 326619.0
-- 2026 | 350127 | 257932.0
```

Largest crop groups in the latest edition (HCAT level 3 = first 6 digits):

```sql
SELECT substr(CAST("hcat:code" AS VARCHAR), 1, 6) AS hcat_group, mode("hcat:name") AS most_common_name,
       count(*) AS fields, round(sum("metrics:area") / 1e4) AS hectares
FROM read_parquet('https://data.source.coop/ftw/harmonized-field-data/es_ib/latest/es_ib.parquet')
WHERE "hcat:code" IS NOT NULL
GROUP BY 1 ORDER BY hectares DESC LIMIT 5;
-- hcat_group | most_common_name | fields | hectares
-- 330100 | arable_crops | 203935 | 136164.0
-- 330200 | pasture_meadow_grassland_grass | 20803 | 55979.0
-- 330303 | nuts | 24630 | 26068.0
-- 330301 | orchards_fruits | 75682 | 24997.0
-- 330305 | olive_plantations | 15057 | 9971.0
```

Fields within about 500 m (0.005°; the CRS is in degrees) of a point given in lon/lat, transforming the point into the data's CRS instead of the data into WGS84:

```sql
INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;
SELECT id, round("metrics:area") AS m2
FROM read_parquet('https://data.source.coop/ftw/harmonized-field-data/es_ib/latest/es_ib.parquet')
WHERE ST_Intersects(geometry, ST_Buffer(ST_Transform(ST_Point(2.7746, 39.3777), 'EPSG:4326', 'EPSG:4326', always_xy := true), 0.005))
LIMIT 5;
-- id | m2
-- 565049275 | 97029.0
-- 565049255 | 59216.0
-- 565049528 | 82660.0
```

## Related collections

Every collection in this catalog shares the fiboa core columns, so the same queries work across countries; `s3://ftw/harmonized-field-data/*/latest/*.parquet` with `union_by_name = true` reads the newest edition of all of them (see the catalog [AGENTS.md](https://source.coop/ftw/harmonized-field-data/AGENTS.md)).

## Structure

Assets and structural links resolve relative to the object that carries them; there is no `self` link. Source: this collection is generated by [tools/catalogize.py](https://github.com/fieldsoftheworld/harmonized-field-data-catalog/blob/main/tools/catalogize.py) in the catalog repository — fix documentation there.
