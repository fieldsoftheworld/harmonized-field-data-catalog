# Agent guidance — Field boundaries for Czech

Czech field boundaries in the [fiboa](https://github.com/fiboa/specification) schema, 8 editions (2019, 2020, 2021, 2022, 2023, 2024, 2025, 2026). Every claim below is quoted from the source, the converter, or measured from the published files; each query was run before it was written down, and its output follows it as comments.

## Access

- Latest edition, stable path: `https://data.source.coop/ftw/harmonized-field-data/cz/latest/cz.parquet`
- One edition: `https://data.source.coop/ftw/harmonized-field-data/cz/year=<year>/<file>.parquet`, e.g. `https://data.source.coop/ftw/harmonized-field-data/cz/year=2026/cz-2026.parquet`
- All editions (hive partitioned): `s3://ftw/harmonized-field-data/cz/year=*/*.parquet` — the S3 form of the same prefix through the Source Cooperative proxy, because `*` needs a listing that plain https does not provide. In DuckDB: `CREATE SECRET sc (TYPE s3, PROVIDER config, ENDPOINT 'data.source.coop', URL_STYLE 'path', REGION 'us-west-2');` then `read_parquet(glob, hive_partitioning = true)` adds the `year` column. No credentials are needed.
- PMTiles for maps: `https://data.source.coop/ftw/harmonized-field-data/cz/year=2026/cz-2026.pmtiles`, layer `cz`; MapLibre styles in `styles/`.

## Quirks that produce silently wrong answers

- **CRS is EPSG:4258, not WGS84.** `ST_Area`/`ST_Distance` return units of that CRS; transform with `ST_Transform(geometry, <source CRS>, <target CRS>, always_xy := true)` (without `always_xy`, DuckDB reads EPSG:4326 as lat/lon) if you need lon/lat, or use `metrics:area`.
- **`metrics:area` is in square metres** (source column `ZAKRES_VYM`, hectares × 10 000; where the source value is missing or 0 the converter computed it from the geometry, in EPSG:6933 when the CRS is not metric). Divide by 10 000 for hectares.
- **`year` is the year the boundaries represent**: the declaration year or season of a register, the year a snapshot was taken, or (for a source covering several years) the year of each field's own `determination:datetime`. `determination:datetime`, where present, is the source's own date for a field.
- **`id` is only guaranteed unique within one edition** (fiboa requires uniqueness per file; it is the source column `ZAKRES_ID`). Whether an id persists across editions is not verified here; do not join editions on it without checking.
- **`hcat:code` is hierarchical.** The first 4/6/8 digits are increasingly specific crop groups; compare prefixes, not equality, to aggregate (see the crop query below). Source crops without a mapping in the converter's HCAT table (`cz_2023.csv`) have `NULL`. All 415,300 rows of the 2026 edition carry one.
- **Some fiboa properties are not columns.** Values constant for the whole file are stored once in the GeoParquet `collection` key-value metadata: `admin:country_code` = `CZ`, `crop:code_list` = `https://raw.githubusercontent.com/maja601/EuroCrops/refs/heads/main/csvs/country_mappings/cz_2023.csv` (2026 edition). Read them with `parquet_kv_metadata()` in DuckDB or `pyarrow.parquet.ParquetFile(f).schema_arrow.metadata[b'collection']`; they differ per edition where the source does.
- AgriGIS no longer serves these editions. They are the files fiboa-cli 0.21.0 and vecorel-cli 0.2.16 converted on 2026-09-12, with `hcat:name` 'parsley' corrected to HCAT's 'parsly' and, in 2019-2022, `determination:datetime` added as a column; the software and conversion dates this catalog gives for them are those of that rebuild.

## Tested queries

Fields and hectares per edition, through the partition glob:

```sql
INSTALL httpfs; LOAD httpfs;
CREATE SECRET sc (TYPE s3, PROVIDER config, ENDPOINT 'data.source.coop', URL_STYLE 'path', REGION 'us-west-2');
SELECT year, count(*) AS fields, round(sum("metrics:area") / 1e4) AS hectares
FROM read_parquet('s3://ftw/harmonized-field-data/cz/year=*/*.parquet', hive_partitioning = true)
GROUP BY year ORDER BY year;
-- year | fields | hectares
-- 2019 | 292798 | 2605548.0
-- 2020 | 312512 | 2780359.0
-- 2021 | 331329 | 2935829.0
-- 2022 | 327692 | 2856657.0
-- 2023 | 397798 | 2585724.0
-- 2024 | 426583 | 2574414.0
-- 2025 | 411105 | 2539750.0
-- 2026 | 415300 | 2527959.0
```

Largest crop groups in the latest edition (HCAT level 3 = first 6 digits):

```sql
SELECT substr(CAST("hcat:code" AS VARCHAR), 1, 6) AS hcat_group, mode("hcat:name") AS most_common_name,
       count(*) AS fields, round(sum("metrics:area") / 1e4) AS hectares
FROM read_parquet('https://data.source.coop/ftw/harmonized-field-data/cz/latest/cz.parquet')
WHERE "hcat:code" IS NOT NULL
GROUP BY 1 ORDER BY hectares DESC LIMIT 5;
-- hcat_group | most_common_name | fields | hectares
-- 330101 | winter_common_soft_wheat | 155383 | 1320484.0
-- 330109 | temporary_grass | 127687 | 535929.0
-- 330106 | winter_rapeseed_rape | 38950 | 402366.0
-- 330102 | peas | 13117 | 83594.0
-- 330129 | sugar_beet | 4877 | 56841.0
```

Fields within about 500 m (0.005°; the CRS is in degrees) of a point given in lon/lat, transforming the point into the data's CRS instead of the data into WGS84:

```sql
INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;
SELECT id, round("metrics:area") AS m2
FROM read_parquet('https://data.source.coop/ftw/harmonized-field-data/cz/latest/cz.parquet')
WHERE ST_Intersects(geometry, ST_Buffer(ST_Transform(ST_Point(15.4745, 49.8084), 'EPSG:4326', 'EPSG:4258', always_xy := true), 0.005))
LIMIT 5;
-- id | m2
-- 58866869 | 56044.0
-- 58866512 | 215160.0
-- 58866870 | 49387.0
-- 59738752 | 172340.0
```

## Related collections

Every collection in this catalog shares the fiboa core columns, so the same queries work across countries; `s3://ftw/harmonized-field-data/*/latest/*.parquet` with `union_by_name = true` reads the newest edition of all of them (see the catalog [AGENTS.md](https://source.coop/ftw/harmonized-field-data/AGENTS.md)).

## Structure

Assets and structural links resolve relative to the object that carries them; there is no `self` link. Source: this collection is generated by [tools/catalogize.py](https://github.com/fieldsoftheworld/harmonized-field-data-catalog/blob/main/tools/catalogize.py) in the catalog repository — fix documentation there.
