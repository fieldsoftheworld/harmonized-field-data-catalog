# Agent guidance — Field boundaries for Estonia

Estonia field boundaries in the [fiboa](https://github.com/fiboa/specification) schema, 11 editions (2015, 2016, 2017, 2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025). Every claim below is quoted from the source, the converter, or measured from the published files; each query was run before it was written down, and its output follows it as comments.

## Access

- Latest edition, stable path: `https://data.source.coop/ftw/harmonized-field-data/ee/latest/ee.parquet`
- One edition: `https://data.source.coop/ftw/harmonized-field-data/ee/year=<year>/<file>.parquet`, e.g. `https://data.source.coop/ftw/harmonized-field-data/ee/year=2025/ee-2025.parquet`
- All editions (hive partitioned): `s3://ftw/harmonized-field-data/ee/year=*/*.parquet` — the S3 form of the same prefix through the Source Cooperative proxy, because `*` needs a listing that plain https does not provide. In DuckDB: `CREATE SECRET sc (TYPE s3, PROVIDER config, ENDPOINT 'data.source.coop', URL_STYLE 'path', REGION 'us-west-2');` then `read_parquet(glob, hive_partitioning = true)` adds the `year` column. No credentials are needed.
- PMTiles for maps: `https://data.source.coop/ftw/harmonized-field-data/ee/year=2025/ee-2025.pmtiles`, layer `ee`; MapLibre styles in `styles/`.

## Quirks that produce silently wrong answers

- **The CRS differs between editions, none of them WGS84:** EPSG:3035 in 2015, EPSG:3301 in 2016, 2017, 2018, 2019, 2020, 2021, 2022, 2023, 2024 and 2025. `ST_Area`/`ST_Distance` return units of each edition's CRS; transform each to one CRS with `ST_Transform(geometry, <source CRS>, <target CRS>, always_xy := true)` (without `always_xy`, DuckDB reads EPSG:4326 as lat/lon) before combining editions in one geometry operation, or use `metrics:area`.
- **`metrics:area` is in square metres** (source column `pindala_ha`, hectares × 10 000; where the source value is missing or 0 the converter computed it from the geometry, in EPSG:6933 when the CRS is not metric). Divide by 10 000 for hectares.
- **`year` is the year the boundaries represent**: the declaration year or season of a register, the year a snapshot was taken, or (for a source covering several years) the year of each field's own `determination:datetime`. `determination:datetime`, where present, is the source's own date for a field.
- **`id` is only guaranteed unique within one edition** (fiboa requires uniqueness per file; it is assigned by the converter). Whether an id persists across editions is not verified here; do not join editions on it without checking.
- **`hcat:code` is hierarchical.** The first 4/6/8 digits are increasingly specific crop groups; compare prefixes, not equality, to aggregate (see the crop query below). Source crops without a mapping in the converter's HCAT table have `NULL`. All 163,283 rows of the 2025 edition carry one.
- **Some fiboa properties are not columns.** Values constant for the whole file are stored once in the GeoParquet `collection` key-value metadata: `determination:datetime` = `2025-01-01T00:00:00Z`, `crop:code_list` = `https://fiboa.org/code/ee/ee.csv` (2025 edition). Read them with `parquet_kv_metadata()` in DuckDB or `pyarrow.parquet.ParquetFile(f).schema_arrow.metadata[b'collection']`; they differ per edition where the source does.
- **There is no `crop:code`, because PRIA publishes none.** The WFS carries the crop as free text (`taotletud_kultuur`) and no code column in any edition, so `hcat:code` is derived from that name. The source's own classification is `land_use` (arable, permanent grassland, restored grassland, permanent crops, black fallow).
- **Not every edition comes from the same source.** The 2015 edition, which the source above does not offer, comes from Field boundaries for Estonia — EuroCrops V2 (Joint Research Centre, European Commission, converter `ec_ee`), under CC-BY-4.0; attribution: European Commission, Joint Research Centre — EuroCropsV2; its item carries those terms.

## Tested queries

Fields and hectares per edition, through the partition glob:

```sql
INSTALL httpfs; LOAD httpfs;
CREATE SECRET sc (TYPE s3, PROVIDER config, ENDPOINT 'data.source.coop', URL_STYLE 'path', REGION 'us-west-2');
SELECT year, count(*) AS fields, round(sum("metrics:area") / 1e4) AS hectares
FROM read_parquet('s3://ftw/harmonized-field-data/ee/year=*/*.parquet', hive_partitioning = true)
GROUP BY year ORDER BY year;
-- year | fields | hectares
-- 2015 | 156966 | 930358.0
-- 2016 | 165241 | 956570.0
-- 2017 | 170430 | 963722.0
-- 2018 | 172387 | 966897.0
-- 2019 | 174284 | 970149.0
-- 2020 | 175963 | 972681.0
-- 2021 | 176117 | 973982.0
-- 2022 | 175976 | 973637.0
-- ... 3 more rows
```

Largest crop groups in the latest edition (HCAT level 3 = first 6 digits):

```sql
SELECT substr(CAST("hcat:code" AS VARCHAR), 1, 6) AS hcat_group, mode("hcat:name") AS most_common_name,
       count(*) AS fields, round(sum("metrics:area") / 1e4) AS hectares
FROM read_parquet('https://data.source.coop/ftw/harmonized-field-data/ee/latest/ee.parquet')
WHERE "hcat:code" IS NOT NULL
GROUP BY 1 ORDER BY hectares DESC LIMIT 5;
-- hcat_group | most_common_name | fields | hectares
-- 330101 | winter_common_soft_wheat | 39543 | 377471.0
-- 330200 | pasture_meadow_grassland_grass | 74279 | 253166.0
-- 330109 | legumes_harvested_green | 22882 | 135258.0
-- 330106 | winter_rapeseed_rape | 7349 | 77393.0
-- 330102 | peas | 8042 | 70682.0
```

Fields within 500 m of a point given in lon/lat, transforming the point into the data's CRS instead of the data into WGS84:

```sql
INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;
SELECT id, round("metrics:area") AS m2
FROM read_parquet('https://data.source.coop/ftw/harmonized-field-data/ee/latest/ee.parquet')
WHERE ST_Intersects(geometry, ST_Buffer(ST_Transform(ST_Point(25.0052, 58.5766), 'EPSG:4326', 'EPSG:3301', always_xy := true), 500))
LIMIT 5;
-- id | m2
-- 147785 | 14400.0
-- 82056 | 1800.0
-- 75088 | 200.0
-- 82055 | 11000.0
-- 61994 | 12100.0
```

## Related collections

Every collection in this catalog shares the fiboa core columns, so the same queries work across countries; `s3://ftw/harmonized-field-data/*/latest/*.parquet` with `union_by_name = true` reads the newest edition of all of them (see the catalog [AGENTS.md](https://source.coop/ftw/harmonized-field-data/AGENTS.md)).

## Structure

Assets and structural links resolve relative to the object that carries them; there is no `self` link. Source: this collection is generated by [tools/catalogize.py](https://github.com/fieldsoftheworld/harmonized-field-data-catalog/blob/main/tools/catalogize.py) in the catalog repository — fix documentation there.
