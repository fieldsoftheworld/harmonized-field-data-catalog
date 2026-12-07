# Agent guidance — Field boundaries for Flanders, Belgium

Belgium, Flanders field boundaries in the [fiboa](https://github.com/fiboa/specification) schema, 19 editions (2008, 2009, 2010, 2011, 2012, 2013, 2014, 2015, 2016, 2017, 2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025, 2026). Every claim below is quoted from the source, the converter, or measured from the published files; each query was run before it was written down, and its output follows it as comments.

## Access

- Latest edition, stable path: `https://data.source.coop/ftw/harmonized-field-data/be_vlg/latest/be_vlg.parquet`
- One edition: `https://data.source.coop/ftw/harmonized-field-data/be_vlg/year=<year>/<file>.parquet`, e.g. `https://data.source.coop/ftw/harmonized-field-data/be_vlg/year=2026/be_vlg-2026.parquet`
- All editions (hive partitioned): `s3://ftw/harmonized-field-data/be_vlg/year=*/*.parquet` — the S3 form of the same prefix through the Source Cooperative proxy, because `*` needs a listing that plain https does not provide. In DuckDB: `CREATE SECRET sc (TYPE s3, PROVIDER config, ENDPOINT 'data.source.coop', URL_STYLE 'path', REGION 'us-west-2');` then `read_parquet(glob, hive_partitioning = true)` adds the `year` column. No credentials are needed.
- PMTiles for maps: `https://data.source.coop/ftw/harmonized-field-data/be_vlg/year=2026/be_vlg-2026.pmtiles`, layer `be_vlg`; MapLibre styles in `styles/`.

## Quirks that produce silently wrong answers

- **The CRS differs between editions, none of them WGS84:** EPSG:3035 in 2008, 2009, 2010, 2011, 2012, 2013, 2014, 2015, 2016 and 2017, EPSG:31370 in 2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025 and 2026. `ST_Area`/`ST_Distance` return units of each edition's CRS; transform each to one CRS with `ST_Transform(geometry, <source CRS>, <target CRS>, always_xy := true)` (without `always_xy`, DuckDB reads EPSG:4326 as lat/lon) before combining editions in one geometry operation, or use `metrics:area`.
- **`metrics:area` is in square metres** (source column `GRAF_OPP`, hectares × 10 000; where the source value is missing or 0 the converter computed it from the geometry, in EPSG:6933 when the CRS is not metric). Divide by 10 000 for hectares.
- **`year` is the year the boundaries represent**: the declaration year or season of a register, the year a snapshot was taken, or (for a source covering several years) the year of each field's own `determination:datetime`. `determination:datetime`, where present, is the source's own date for a field.
- **`id` is only guaranteed unique within one edition** (fiboa requires uniqueness per file; it is assigned by the converter). Whether an id persists across editions is not verified here; do not join editions on it without checking.
- **`hcat:code` is hierarchical.** The first 4/6/8 digits are increasingly specific crop groups; compare prefixes, not equality, to aggregate (see the crop query below). Source crops without a mapping in the converter's HCAT table have `NULL`. 650 of the 594,647 rows of the 2026 edition (0.11%) have none, so a query that filters or groups on crop silently leaves them out.
- **Some fiboa properties are not columns.** Values constant for the whole file are stored once in the GeoParquet `collection` key-value metadata: `admin:country_code` = `BE`, `admin:subdivision_code` = `VLG`, `determination:datetime` = `2026-01-01T00:00:00Z`, `crop:code_list` = `https://raw.githubusercontent.com/maja601/EuroCrops/refs/heads/main/csvs/country_mappings/be_vlg_2021.csv` (2026 edition). Read them with `parquet_kv_metadata()` in DuckDB or `pyarrow.parquet.ParquetFile(f).schema_arrow.metadata[b'collection']`; they differ per edition where the source does.
- **Not every edition comes from the same source.** The 2008, 2009, 2010, 2011, 2012, 2013, 2014, 2015, 2016 and 2017 editions, which the source above does not offer, come from Field boundaries for Flanders, Belgium — EuroCrops V2 (Joint Research Centre, European Commission, converter `ec_be_vlg`), under CC-BY-4.0; attribution: European Commission, Joint Research Centre — EuroCropsV2; their items carry those terms.

## Tested queries

Fields and hectares per edition, through the partition glob:

```sql
INSTALL httpfs; LOAD httpfs;
CREATE SECRET sc (TYPE s3, PROVIDER config, ENDPOINT 'data.source.coop', URL_STYLE 'path', REGION 'us-west-2');
SELECT year, count(*) AS fields, round(sum("metrics:area") / 1e4) AS hectares
FROM read_parquet('s3://ftw/harmonized-field-data/be_vlg/year=*/*.parquet', hive_partitioning = true)
GROUP BY year ORDER BY year;
-- year | fields | hectares
-- 2008 | 463167 | 692555.0
-- 2009 | 462064 | 683842.0
-- 2010 | 466704 | 685285.0
-- 2011 | 472422 | 684727.0
-- 2012 | 477585 | 685366.0
-- 2013 | 482799 | 681166.0
-- 2014 | 485244 | 681405.0
-- 2015 | 490792 | 680115.0
-- ... 11 more rows
```

Largest crop groups in the latest edition (HCAT level 3 = first 6 digits):

```sql
SELECT substr(CAST("hcat:code" AS VARCHAR), 1, 6) AS hcat_group, mode("hcat:name") AS most_common_name,
       count(*) AS fields, round(sum("metrics:area") / 1e4) AS hectares
FROM read_parquet('https://data.source.coop/ftw/harmonized-field-data/be_vlg/latest/be_vlg.parquet')
WHERE "hcat:code" IS NOT NULL
GROUP BY 1 ORDER BY hectares DESC LIMIT 5;
-- hcat_group | most_common_name | fields | hectares
-- 330200 | pasture_meadow_grassland_grass | 229935 | 234691.0
-- 330109 | green_silo_maize | 89256 | 143476.0
-- 330101 | grain_maize_corn_popcorn | 73391 | 131074.0
-- 330103 | potatoes | 20219 | 47526.0
-- 330129 | sugar_beet | 10489 | 23777.0
```

Fields within 500 m of a point given in lon/lat, transforming the point into the data's CRS instead of the data into WGS84:

```sql
INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;
SELECT id, round("metrics:area") AS m2
FROM read_parquet('https://data.source.coop/ftw/harmonized-field-data/be_vlg/latest/be_vlg.parquet')
WHERE ST_Intersects(geometry, ST_Buffer(ST_Transform(ST_Point(4.2222, 51.0993), 'EPSG:4326', 'EPSG:31370', always_xy := true), 500))
LIMIT 5;
-- id | m2
-- 420989 | 22326.0
-- 468912 | 13250.0
-- 468913 | 17121.0
-- 420994 | 4132.0
-- 420996 | 4434.0
```

## Related collections

Every collection in this catalog shares the fiboa core columns, so the same queries work across countries; `s3://ftw/harmonized-field-data/*/latest/*.parquet` with `union_by_name = true` reads the newest edition of all of them (see the catalog [AGENTS.md](https://source.coop/ftw/harmonized-field-data/AGENTS.md)).

## Structure

Assets and structural links resolve relative to the object that carries them; there is no `self` link. Source: this collection is generated by [tools/catalogize.py](https://github.com/fieldsoftheworld/harmonized-field-data-catalog/blob/main/tools/catalogize.py) in the catalog repository — fix documentation there.
