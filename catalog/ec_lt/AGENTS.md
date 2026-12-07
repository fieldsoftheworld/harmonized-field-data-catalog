# Agent guidance — Field boundaries for Lithuania - Eurocrops 2021

Lithuania - Eurocrops 2021 field boundaries in the [fiboa](https://github.com/fiboa/specification) schema, 1 edition (2021). Every claim below is quoted from the source, the converter, or measured from the published files; each query was run before it was written down, and its output follows it as comments.

## Access

- Latest edition, stable path: `https://data.source.coop/ftw/harmonized-field-data/ec_lt/latest/ec_lt.parquet`
- One edition: `https://data.source.coop/ftw/harmonized-field-data/ec_lt/year=<year>/<file>.parquet`, e.g. `https://data.source.coop/ftw/harmonized-field-data/ec_lt/year=2021/ec_lt-2021.parquet`
- All editions (hive partitioned): `s3://ftw/harmonized-field-data/ec_lt/year=*/*.parquet` — the S3 form of the same prefix through the Source Cooperative proxy, because `*` needs a listing that plain https does not provide. In DuckDB: `CREATE SECRET sc (TYPE s3, PROVIDER config, ENDPOINT 'data.source.coop', URL_STYLE 'path', REGION 'us-west-2');` then `read_parquet(glob, hive_partitioning = true)` adds the `year` column. No credentials are needed.
- PMTiles for maps: `https://data.source.coop/ftw/harmonized-field-data/ec_lt/year=2021/ec_lt-2021.pmtiles`, layer `ec_lt`; MapLibre styles in `styles/`.

## Quirks that produce silently wrong answers

- **CRS is EPSG:4326 (lon/lat in degrees).** `ST_Area`/`ST_Distance` return square degrees and degrees; transform to a metric CRS with `ST_Transform(geometry, <source CRS>, <target CRS>, always_xy := true)` (without `always_xy`, DuckDB reads EPSG:4326 as lat/lon), or use `metrics:area`.
- **`metrics:area` is in square metres** (source column `Shape_Area`; where the source value is missing or 0 the converter computed it from the geometry, in EPSG:6933 when the CRS is not metric). Divide by 10 000 for hectares.
- **`year` is the year the boundaries represent**: the declaration year or season of a register, the year a snapshot was taken, or (for a source covering several years) the year of each field's own `determination:datetime`. `determination:datetime`, where present, is the source's own date for a field.
- **`id` is only guaranteed unique within one edition** (fiboa requires uniqueness per file; it is assigned by the converter). Whether an id persists across editions is not verified here; do not join editions on it without checking.
- **`hcat:code` is hierarchical.** The first 4/6/8 digits are increasingly specific crop groups; compare prefixes, not equality, to aggregate (see the crop query below). Source crops without a mapping in the converter's HCAT table (`https://fiboa.org/code/lt/lt_2021.csv`) have `NULL`. All 439,199 rows of the 2021 edition carry one.
- **Some fiboa properties are not columns.** Values constant for the whole file are stored once in the GeoParquet `collection` key-value metadata: `determination:datetime` = `2021-10-08T00:00:00Z`, `crop:code_list` = `https://fiboa.org/code/lt/lt_2021.csv` (2021 edition). Read them with `parquet_kv_metadata()` in DuckDB or `pyarrow.parquet.ParquetFile(f).schema_arrow.metadata[b'collection']`; they differ per edition where the source does.

## Tested queries

Fields and hectares per edition, through the partition glob:

```sql
INSTALL httpfs; LOAD httpfs;
CREATE SECRET sc (TYPE s3, PROVIDER config, ENDPOINT 'data.source.coop', URL_STYLE 'path', REGION 'us-west-2');
SELECT year, count(*) AS fields, round(sum("metrics:area") / 1e4) AS hectares
FROM read_parquet('s3://ftw/harmonized-field-data/ec_lt/year=*/*.parquet', hive_partitioning = true)
GROUP BY year ORDER BY year;
-- year | fields | hectares
-- 2021 | 439199 | 1583923.0
```

Largest crop groups in the latest edition (HCAT level 3 = first 6 digits):

```sql
SELECT substr(CAST("hcat:code" AS VARCHAR), 1, 6) AS hcat_group, mode("hcat:name") AS most_common_name,
       count(*) AS fields, round(sum("metrics:area") / 1e4) AS hectares
FROM read_parquet('https://data.source.coop/ftw/harmonized-field-data/ec_lt/latest/ec_lt.parquet')
WHERE "hcat:code" IS NOT NULL
GROUP BY 1 ORDER BY hectares DESC LIMIT 5;
-- hcat_group | most_common_name | fields | hectares
-- 330101 | winter_unspecified_cereals | 349080 | 1346739.0
-- 330102 | legumes_dried_pulses_protein_crops | 31265 | 148014.0
-- 330115 | buckwheat | 14811 | 50232.0
-- 330107 | fresh_vegetables | 37020 | 15822.0
-- 330129 | sugar_beet | 985 | 15766.0
```

Fields within about 500 m (0.005°; the CRS is in degrees) of a point given in lon/lat, transforming the point into the data's CRS instead of the data into WGS84:

```sql
INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;
SELECT id, round("metrics:area") AS m2
FROM read_parquet('https://data.source.coop/ftw/harmonized-field-data/ec_lt/latest/ec_lt.parquet')
WHERE ST_Intersects(geometry, ST_Buffer(ST_Transform(ST_Point(23.9644, 55.1737), 'EPSG:4326', 'EPSG:4326', always_xy := true), 0.005))
LIMIT 5;
-- id | m2
-- 79401 | 310019.0
-- 79435 | 9854.0
```

## Related collections

Every collection in this catalog shares the fiboa core columns, so the same queries work across countries; `s3://ftw/harmonized-field-data/*/latest/*.parquet` with `union_by_name = true` reads the newest edition of all of them (see the catalog [AGENTS.md](https://source.coop/ftw/harmonized-field-data/AGENTS.md)).

## Structure

Assets and structural links resolve relative to the object that carries them; there is no `self` link. Source: this collection is generated by [tools/catalogize.py](https://github.com/fieldsoftheworld/harmonized-field-data-catalog/blob/main/tools/catalogize.py) in the catalog repository — fix documentation there.
