# Agent guidance — Croatian Field Boundaries

Croatia field boundaries in the [fiboa](https://github.com/fiboa/specification) schema, 14 editions (2011, 2012, 2013, 2014, 2015, 2016, 2017, 2018, 2019, 2020, 2021, 2022, 2023, 2024). Every claim below is quoted from the source, the converter, or measured from the published files; each query was run before it was written down, and its output follows it as comments.

## Access

- Latest edition, stable path: `https://data.source.coop/ftw/harmonized-field-data/hr/latest/hr.parquet`
- One edition: `https://data.source.coop/ftw/harmonized-field-data/hr/year=<year>/<file>.parquet`, e.g. `https://data.source.coop/ftw/harmonized-field-data/hr/year=2024/hr-2024.parquet`
- All editions (hive partitioned): `s3://ftw/harmonized-field-data/hr/year=*/*.parquet` — the S3 form of the same prefix through the Source Cooperative proxy, because `*` needs a listing that plain https does not provide. In DuckDB: `CREATE SECRET sc (TYPE s3, PROVIDER config, ENDPOINT 'data.source.coop', URL_STYLE 'path', REGION 'us-west-2');` then `read_parquet(glob, hive_partitioning = true)` adds the `year` column. No credentials are needed.
- PMTiles for maps: `https://data.source.coop/ftw/harmonized-field-data/hr/year=2024/hr-2024.pmtiles`, layer `hr`; MapLibre styles in `styles/`.

## Quirks that produce silently wrong answers

- **CRS is EPSG:3765, not WGS84.** `ST_Area`/`ST_Distance` return units of that CRS; transform with `ST_Transform(geometry, <source CRS>, <target CRS>, always_xy := true)` (without `always_xy`, DuckDB reads EPSG:4326 as lat/lon) if you need lon/lat, or use `metrics:area`.
- **`metrics:area` is in square metres** (source column `area`; where the source value is missing or 0 the converter computed it from the geometry, in EPSG:6933 when the CRS is not metric). Divide by 10 000 for hectares.
- **`year` is the year the boundaries represent**: the declaration year or season of a register, the year a snapshot was taken, or (for a source covering several years) the year of each field's own `determination:datetime`. `determination:datetime`, where present, is the source's own date for a field.
- **`id` is only guaranteed unique within one edition** (fiboa requires uniqueness per file; it is the source column `id`). Whether an id persists across editions is not verified here; do not join editions on it without checking.
- **`hcat:code` is hierarchical.** The first 4/6/8 digits are increasingly specific crop groups; compare prefixes, not equality, to aggregate (see the crop query below). Source crops without a mapping in the converter's HCAT table (`None`) have `NULL`. All 1,342,528 rows of the 2024 edition carry one.
- **Some fiboa properties are not columns.** Values constant for the whole file are stored once in the GeoParquet `collection` key-value metadata: `admin:country_code` = `HR`, `determination:datetime` = `2024-01-01T00:00:00Z`, `crop:code_list` = `https://raw.githubusercontent.com/maja601/EuroCrops/refs/heads/main/csvs/country_mappings/hr_2020.csv` (2024 edition). Read them with `parquet_kv_metadata()` in DuckDB or `pyarrow.parquet.ParquetFile(f).schema_arrow.metadata[b'collection']`; they differ per edition where the source does.
- Every edition is the year-end ARKOD archive (`arkod_31_12_<year>.gpkg`), and `id` is ARKOD's own parcel identifier, unique within the edition. Later editions add attributes: 2023 and 2024 have 11 that 2011 lacks, such as `eligibility_coef`, `anc` and `rp`.

## Tested queries

Fields and hectares per edition, through the partition glob:

```sql
INSTALL httpfs; LOAD httpfs;
CREATE SECRET sc (TYPE s3, PROVIDER config, ENDPOINT 'data.source.coop', URL_STYLE 'path', REGION 'us-west-2');
SELECT year, count(*) AS fields, round(sum("metrics:area") / 1e4) AS hectares
FROM read_parquet('s3://ftw/harmonized-field-data/hr/year=*/*.parquet', hive_partitioning = true)
GROUP BY year ORDER BY year;
-- year | fields | hectares
-- 2011 | 1293144 | 1009026.0
-- 2012 | 1303512 | 1020858.0
-- 2013 | 1313072 | 1017856.0
-- 2014 | 1319621 | 1023316.0
-- 2015 | 1283594 | 1095272.0
-- 2016 | 1297604 | 1114089.0
-- 2017 | 1333770 | 1124507.0
-- 2018 | 1356429 | 1134369.0
-- ... 6 more rows
```

Largest crop groups in the latest edition (HCAT level 3 = first 6 digits):

```sql
SELECT substr(CAST("hcat:code" AS VARCHAR), 1, 6) AS hcat_group, mode("hcat:name") AS most_common_name,
       count(*) AS fields, round(sum("metrics:area") / 1e4) AS hectares
FROM read_parquet('https://data.source.coop/ftw/harmonized-field-data/hr/latest/hr.parquet')
WHERE "hcat:code" IS NOT NULL
GROUP BY 1 ORDER BY hectares DESC LIMIT 5;
-- hcat_group | most_common_name | fields | hectares
-- 330100 | arable_crops | 759123 | 843525.0
-- 330200 | pasture_meadow_grassland_grass | 332291 | 231441.0
-- 330301 | orchards_fruits | 89702 | 39578.0
-- 330306 | vineyards_wine_vine_rebland_grapes | 60690 | 17297.0
-- 330305 | olive_plantations | 68243 | 17190.0
```

Fields within 500 m of a point given in lon/lat, transforming the point into the data's CRS instead of the data into WGS84:

```sql
INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;
SELECT id, round("metrics:area") AS m2
FROM read_parquet('https://data.source.coop/ftw/harmonized-field-data/hr/latest/hr.parquet')
WHERE ST_Intersects(geometry, ST_Buffer(ST_Transform(ST_Point(16.2130, 44.3477), 'EPSG:4326', 'EPSG:3765', always_xy := true), 500))
LIMIT 5;
-- id | m2
-- 3888746 | 453.0
-- 3888732 | 9714.0
-- 3888739 | 4982.0
-- 3888749 | 3961.0
```

## Related collections

Every collection in this catalog shares the fiboa core columns, so the same queries work across countries; `s3://ftw/harmonized-field-data/*/latest/*.parquet` with `union_by_name = true` reads the newest edition of all of them (see the catalog [AGENTS.md](https://source.coop/ftw/harmonized-field-data/AGENTS.md)).

## Structure

Assets and structural links resolve relative to the object that carries them; there is no `self` link. Source: this collection is generated by [tools/catalogize.py](https://github.com/fieldsoftheworld/harmonized-field-data-catalog/blob/main/tools/catalogize.py) in the catalog repository — fix documentation there.
