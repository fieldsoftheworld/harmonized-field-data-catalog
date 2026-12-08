# Agent guidance — Field boundaries for Austria

Austria field boundaries in the [fiboa](https://github.com/fiboa/specification) schema, 12 editions (2015, 2016, 2017, 2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025, 2026). Every claim below is quoted from the source, the converter, or measured from the published files; each query was run before it was written down, and its output follows it as comments.

## Access

- Latest edition, stable path: `https://data.source.coop/ftw/harmonized-field-data/at/latest/at.parquet`
- One edition: `https://data.source.coop/ftw/harmonized-field-data/at/year=<year>/<file>.parquet`, e.g. `https://data.source.coop/ftw/harmonized-field-data/at/year=2026/at-2026.parquet`
- All editions (hive partitioned): `s3://ftw/harmonized-field-data/at/year=*/*.parquet` — the S3 form of the same prefix through the Source Cooperative proxy, because `*` needs a listing that plain https does not provide. In DuckDB: `CREATE SECRET sc (TYPE s3, PROVIDER config, ENDPOINT 'data.source.coop', URL_STYLE 'path', REGION 'us-west-2');` then `read_parquet(glob, hive_partitioning = true)` adds the `year` column. No credentials are needed.
- PMTiles for maps: `https://data.source.coop/ftw/harmonized-field-data/at/year=2026/at-2026.pmtiles`, layer `at`; MapLibre styles in `styles/`.

## Quirks that produce silently wrong answers

- **The CRS differs between editions, none of them WGS84:** EPSG:3035 in 2015, 2016 and 2017, a CRS without an authority code in 2018, 2019 and 2020, EPSG:31287 in 2021, 2022, 2023, 2024, 2025 and 2026. `ST_Area`/`ST_Distance` return units of each edition's CRS; transform each to one CRS with `ST_Transform(geometry, <source CRS>, <target CRS>, always_xy := true)` (without `always_xy`, DuckDB reads EPSG:4326 as lat/lon) before combining editions in one geometry operation, or use `metrics:area`.
- **`metrics:area` is in square metres** (source column `SL_FLAECHE_BRUTTO_HA`, hectares × 10 000; where the source value is missing or 0 the converter computed it from the geometry, in EPSG:6933 when the CRS is not metric). Divide by 10 000 for hectares.
- **`year` is the year the boundaries represent**: the declaration year or season of a register, the year a snapshot was taken, or (for a source covering several years) the year of each field's own `determination:datetime`. `determination:datetime`, where present, is the source's own date for a field.
- **`id` is only guaranteed unique within one edition** (fiboa requires uniqueness per file; it is the source column `GEO_ID`). Whether an id persists across editions is not verified here; do not join editions on it without checking.
- **`hcat:code` is hierarchical.** The first 4/6/8 digits are increasingly specific crop groups; compare prefixes, not equality, to aggregate (see the crop query below). Source crops without a mapping in the converter's HCAT table (`https://fiboa.org/code/at/at.csv`) have `NULL`. 1 of the 2,932,674 rows of the 2026 edition (0.00%) have none, so a query that filters or groups on crop silently leaves them out.
- **Some fiboa properties are not columns.** Values constant for the whole file are stored once in the GeoParquet `collection` key-value metadata: `admin:country_code` = `AT`, `crop:code_list` = `https://fiboa.org/code/at/at.csv` (2026 edition). Read them with `parquet_kv_metadata()` in DuckDB or `pyarrow.parquet.ParquetFile(f).schema_arrow.metadata[b'collection']`; they differ per edition where the source does.
- **Not every edition comes from the same source.** The 2015, 2016 and 2017 editions, which the source above does not offer, come from Field boundaries for Austria — EuroCrops V2 (Agrarmarkt Austria, converter `ec_at`), under CC-BY-4.0; attribution: Agrarmarkt Austria; European Commission, Joint Research Centre — EuroCropsV2; their items carry those terms.

## Tested queries

Fields and hectares per edition, through the partition glob:

```sql
INSTALL httpfs; LOAD httpfs;
CREATE SECRET sc (TYPE s3, PROVIDER config, ENDPOINT 'data.source.coop', URL_STYLE 'path', REGION 'us-west-2');
SELECT year, count(*) AS fields, round(sum("metrics:area") / 1e4) AS hectares
FROM read_parquet('s3://ftw/harmonized-field-data/at/year=*/*.parquet', hive_partitioning = true)
GROUP BY year ORDER BY year;
-- year | fields | hectares
-- 2015 | 2499283 | 3229362.0
-- 2016 | 2492555 | 3225122.0
-- 2017 | 2505150 | 3218553.0
-- 2018 | 2523190 | 3209297.0
-- 2019 | 2529896 | 3200107.0
-- 2020 | 2614636 | 3197674.0
-- 2021 | 2610511 | 3187824.0
-- 2022 | 2603946 | 3179044.0
-- ... 4 more rows
```

Largest crop groups in the latest edition (HCAT level 3 = first 6 digits):

```sql
SELECT substr(CAST("hcat:code" AS VARCHAR), 1, 6) AS hcat_group, mode("hcat:name") AS most_common_name,
       count(*) AS fields, round(sum("metrics:area") / 1e4) AS hectares
FROM read_parquet('https://data.source.coop/ftw/harmonized-field-data/at/latest/at.parquet')
WHERE "hcat:code" IS NOT NULL
GROUP BY 1 ORDER BY hectares DESC LIMIT 5;
-- hcat_group | most_common_name | fields | hectares
-- 330200 | pasture_meadow_grassland_grass | 1588918 | 1802022.0
-- 330101 | grain_maize_corn_popcorn | 389495 | 735556.0
-- 330109 | green_silo_maize | 112384 | 161636.0
-- 330111 | fallow_land_not_crop | 259787 | 91327.0
-- 330116 | soy_soybeans | 37700 | 82859.0
```

Fields within 500 m of a point given in lon/lat, transforming the point into the data's CRS instead of the data into WGS84:

```sql
INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;
SELECT id, round("metrics:area") AS m2
FROM read_parquet('https://data.source.coop/ftw/harmonized-field-data/at/latest/at.parquet')
WHERE ST_Intersects(geometry, ST_Buffer(ST_Transform(ST_Point(13.3452, 47.7088), 'EPSG:4326', 'EPSG:31287', always_xy := true), 500))
LIMIT 5;
-- id | m2
-- 108471251.0 | 57502.0
-- 108471152.0 | 4561.0
-- 108471159.0 | 556.0
-- 108471154.0 | 1215.0
-- 108471157.0 | 792.0
```

## Related collections

Every collection in this catalog shares the fiboa core columns, so the same queries work across countries; `s3://ftw/harmonized-field-data/*/latest/*.parquet` with `union_by_name = true` reads the newest edition of all of them (see the catalog [AGENTS.md](https://source.coop/ftw/harmonized-field-data/AGENTS.md)).

## Structure

Assets and structural links resolve relative to the object that carries them; there is no `self` link. Source: this collection is generated by [tools/catalogize.py](https://github.com/fieldsoftheworld/harmonized-field-data-catalog/blob/main/tools/catalogize.py) in the catalog repository — fix documentation there.
