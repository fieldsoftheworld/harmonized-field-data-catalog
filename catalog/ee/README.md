# Field boundaries for Estonia

Geospatial Aid Application Estonia Agricultural parcels.
The original dataset is provided by ARIB and obtained from the INSPIRE theme GSAA (specifically Geospaial Aid Application Estonia Agricultural parcels) through which the data layer Fields and Eco Areas (GSAA) is made available.
The data comes from ARIB's database of agricultural parcels.

- **Source data provider:** [Põllumajanduse Registrite ja Informatsiooni Amet](http://data.europa.eu/88u/dataset/pria-pollud)
- **License:** CC-BY-SA-3.0
- **Editions:** 2015, 2016, 2017, 2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025 (one GeoParquet per year)
- **Fields in the latest edition (2025):** 163,283
- **Coordinate reference system:** EPSG:3035 in 2015, EPSG:3301 in 2016, 2017, 2018, 2019, 2020, 2021, 2022, 2023, 2024 and 2025 (as published by the source; not reprojected)
- **Converted with:** fiboa-cli 0.21.0 and 0.30.0+g58c3ab4f9555, vecorel-cli 0.4.0 and 0.4.4 ([converter](https://github.com/fiboa/cli/blob/main/fiboa_cli/datasets/ee.py))
- **Data survey:** [EE.md](https://github.com/fiboa/data-survey/blob/main/data/EE.md)

Browse this collection in the [data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/ftw/harmonized-field-data/ee/collection.json), or start from the [AGENTS.md](https://source.coop/ftw/harmonized-field-data/ee/AGENTS.md) for tested queries.

## Files

| Year | Fields | GeoParquet | PMTiles | STAC item |
|---|---:|---|---|---|
| 2015 | 156,966 | [239.9 MB](https://data.source.coop/ftw/harmonized-field-data/ee/year=2015/ee-2015.parquet) | — | [ee-2015.json](https://data.source.coop/ftw/harmonized-field-data/ee/year=2015/ee-2015.json) |
| 2016 | 165,241 | [163.1 MB](https://data.source.coop/ftw/harmonized-field-data/ee/year=2016/ee-2016.parquet) | — | [ee-2016.json](https://data.source.coop/ftw/harmonized-field-data/ee/year=2016/ee-2016.json) |
| 2017 | 170,430 | [244.0 MB](https://data.source.coop/ftw/harmonized-field-data/ee/year=2017/ee-2017.parquet) | — | [ee-2017.json](https://data.source.coop/ftw/harmonized-field-data/ee/year=2017/ee-2017.json) |
| 2018 | 172,387 | [277.1 MB](https://data.source.coop/ftw/harmonized-field-data/ee/year=2018/ee-2018.parquet) | — | [ee-2018.json](https://data.source.coop/ftw/harmonized-field-data/ee/year=2018/ee-2018.json) |
| 2019 | 174,284 | [287.9 MB](https://data.source.coop/ftw/harmonized-field-data/ee/year=2019/ee-2019.parquet) | — | [ee-2019.json](https://data.source.coop/ftw/harmonized-field-data/ee/year=2019/ee-2019.json) |
| 2020 | 175,963 | [290.3 MB](https://data.source.coop/ftw/harmonized-field-data/ee/year=2020/ee-2020.parquet) | — | [ee-2020.json](https://data.source.coop/ftw/harmonized-field-data/ee/year=2020/ee-2020.json) |
| 2021 | 176,117 | [295.5 MB](https://data.source.coop/ftw/harmonized-field-data/ee/year=2021/ee-2021.parquet) | — | [ee-2021.json](https://data.source.coop/ftw/harmonized-field-data/ee/year=2021/ee-2021.json) |
| 2022 | 175,976 | [289.2 MB](https://data.source.coop/ftw/harmonized-field-data/ee/year=2022/ee-2022.parquet) | — | [ee-2022.json](https://data.source.coop/ftw/harmonized-field-data/ee/year=2022/ee-2022.json) |
| 2023 | 169,921 | [265.9 MB](https://data.source.coop/ftw/harmonized-field-data/ee/year=2023/ee-2023.parquet) | — | [ee-2023.json](https://data.source.coop/ftw/harmonized-field-data/ee/year=2023/ee-2023.json) |
| 2024 | 166,500 | [251.4 MB](https://data.source.coop/ftw/harmonized-field-data/ee/year=2024/ee-2024.parquet) | [73.7 MB](https://data.source.coop/ftw/harmonized-field-data/ee/year=2024/ee-2024.pmtiles) | [ee-2024.json](https://data.source.coop/ftw/harmonized-field-data/ee/year=2024/ee-2024.json) |
| 2025 | 163,283 | [242.6 MB](https://data.source.coop/ftw/harmonized-field-data/ee/year=2025/ee-2025.parquet) | [72.8 MB](https://data.source.coop/ftw/harmonized-field-data/ee/year=2025/ee-2025.pmtiles) | [ee-2025.json](https://data.source.coop/ftw/harmonized-field-data/ee/year=2025/ee-2025.json) |

The latest edition is also available at a stable path: [ee/latest/ee.parquet](https://data.source.coop/ftw/harmonized-field-data/ee/latest/ee.parquet). All editions together through the S3 glob `s3://ftw/harmonized-field-data/ee/year=*/*.parquet` (see the [AGENTS.md](https://source.coop/ftw/harmonized-field-data/ee/AGENTS.md) for the DuckDB setup; plain https cannot expand `*`).

**There is no `crop:code`, because PRIA publishes none.** The WFS carries the crop as free text (`taotletud_kultuur`) and no code column in any edition, so `hcat:code` is derived from that name. The source's own classification is `land_use` (arable, permanent grassland, restored grassland, permanent crops, black fallow).

The 2015 edition, which the source above does not offer, comes from Field boundaries for Estonia — EuroCrops V2 (Joint Research Centre, European Commission, converter `ec_ee`), under CC-BY-4.0; attribution: European Commission, Joint Research Centre — EuroCropsV2; its item carries those terms.

## Columns

| Column | Type | Description |
|---|---|---|
| `geometry` | binary | A geometry that reflects the footprint of the field, usually a Polygon. Stored in the source CRS (see `proj:code`), not reprojected. ([spec](https://github.com/fiboa/specification/blob/main/core/README.md)) |
| `parcel_id` | int64 | Field identifier (source column `pollu_id`, per the fiboa data survey) |
| `metrics:area` | float | Area of the field, in square meters (m²). Must be > 0 and <= 1,000,000,000. ([spec](https://github.com/fiboa/specification/blob/main/core/README.md)) |
| `crop:name` | string | Crop name in the original language. ([spec](https://github.com/fiboa/crop-extension/blob/main/README.md)) |
| `crop:code` | string | The crop code, from the code list of the source. ([spec](https://github.com/fiboa/crop-extension/blob/main/README.md)) |
| `land_use` | string | Carried over from the source column `taotletud_maakasutus`; the publisher documents no meaning for it. |
| `hcat:name_en` | string | The original crop name translated into English. ([spec](https://github.com/fiboa/hcat-extension/blob/main/README.md)) |
| `hcat:name` | string | The machine-readable HCAT name of the crop (Hierarchical Crop and Agriculture Taxonomy, EuroCrops). ([spec](https://github.com/fiboa/hcat-extension/blob/main/README.md)) |
| `hcat:code` | uint32 | The 10-digit HCAT code indicating the hierarchy of the crop. The first 4, 6, 8 digits select increasingly specific crop groups. ([spec](https://github.com/fiboa/hcat-extension/blob/main/README.md)) |
| `id` | string | An identifier for the field. ([spec](https://github.com/fiboa/specification/blob/main/core/README.md)) |
| `bbox` | struct<xmin: double, ymin: double, xmax: double, ymax: double> | The bounding box of the field. Per-feature covering column (GeoParquet 1.1), in the source CRS. ([spec](https://github.com/fiboa/specification/blob/main/core/README.md)) |

Properties that are the same for every field are stored once, in the GeoParquet file's `collection` metadata rather than as columns (latest edition shown; a client reading only the table will not see them):

- `determination:datetime`: `2025-01-01T00:00:00Z`
- `crop:code_list`: `https://fiboa.org/code/ee/ee.csv`

## Access

Query the published files in place with DuckDB; nothing needs downloading first.

```sql
INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;
SELECT count(*) AS fields, round(sum("metrics:area") / 1e4) AS hectares
FROM read_parquet('https://data.source.coop/ftw/harmonized-field-data/ee/latest/ee.parquet');
-- fields | hectares
-- 163283 | 937722.0
```

## Provenance

This catalog is a mirror: the data is produced and licensed by [Põllumajanduse Registrite ja Informatsiooni Amet](http://data.europa.eu/88u/dataset/pria-pollud) and republished here as cloud-native GeoParquet and PMTiles by Fields of the World. Each edition was downloaded from the source and converted with the software named below:

- 2015: converted 2026-10-12 with fiboa-cli 0.21.0, vecorel-cli 0.4.0 from <https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/DRLL/EuroCropsV2/gpqtv202/ee_2015.parquet>
- 2016: converted 2026-10-13 with fiboa-cli 0.21.0, vecorel-cli 0.4.0 from <https://kls.pria.ee/geoserver/inspire_gsaa/wfs?service=WFS&version=2.0.0&request=GetFeature&typeName=inspire_gsaa:LU.GSAA.AGRICULTURAL_PARCELS_2016&propertyName=geom,pollu_id,taotlusaasta,pindala_ha,taotletud_kultuur,taotletud_maakasutus>
- 2017: converted 2026-10-13 with fiboa-cli 0.21.0, vecorel-cli 0.4.0 from <https://kls.pria.ee/geoserver/inspire_gsaa/wfs?service=WFS&version=2.0.0&request=GetFeature&typeName=inspire_gsaa:LU.GSAA.AGRICULTURAL_PARCELS_2017&propertyName=geom,pollu_id,taotlusaasta,pindala_ha,taotletud_kultuur,taotletud_maakasutus>
- 2018: converted 2026-10-13 with fiboa-cli 0.21.0, vecorel-cli 0.4.0 from <https://kls.pria.ee/geoserver/inspire_gsaa/wfs?service=WFS&version=2.0.0&request=GetFeature&typeName=inspire_gsaa:LU.GSAA.AGRICULTURAL_PARCELS_2018&propertyName=geom,pollu_id,taotlusaasta,pindala_ha,taotletud_kultuur,taotletud_maakasutus>
- 2019: converted 2026-10-13 with fiboa-cli 0.21.0, vecorel-cli 0.4.0 from <https://kls.pria.ee/geoserver/inspire_gsaa/wfs?service=WFS&version=2.0.0&request=GetFeature&typeName=inspire_gsaa:LU.GSAA.AGRICULTURAL_PARCELS_2019&propertyName=geom,pollu_id,taotlusaasta,pindala_ha,taotletud_kultuur,taotletud_maakasutus>
- 2020: converted 2026-10-13 with fiboa-cli 0.21.0, vecorel-cli 0.4.0 from <https://kls.pria.ee/geoserver/inspire_gsaa/wfs?service=WFS&version=2.0.0&request=GetFeature&typeName=inspire_gsaa:LU.GSAA.AGRICULTURAL_PARCELS_2020&propertyName=geom,pollu_id,taotlusaasta,pindala_ha,taotletud_kultuur,taotletud_maakasutus>
- 2021: converted 2026-10-13 with fiboa-cli 0.21.0, vecorel-cli 0.4.0 from <https://kls.pria.ee/geoserver/inspire_gsaa/wfs?service=WFS&version=2.0.0&request=GetFeature&typeName=inspire_gsaa:LU.GSAA.AGRICULTURAL_PARCELS_2021&propertyName=geom,pollu_id,taotlusaasta,pindala_ha,taotletud_kultuur,taotletud_maakasutus>
- 2022: converted 2026-10-13 with fiboa-cli 0.21.0, vecorel-cli 0.4.0 from <https://kls.pria.ee/geoserver/inspire_gsaa/wfs?service=WFS&version=2.0.0&request=GetFeature&typeName=inspire_gsaa:LU.GSAA.AGRICULTURAL_PARCELS_2022&propertyName=geom,pollu_id,taotlusaasta,pindala_ha,taotletud_kultuur,taotletud_maakasutus>
- 2023: converted 2026-10-13 with fiboa-cli 0.21.0, vecorel-cli 0.4.0 from <https://kls.pria.ee/geoserver/inspire_gsaa/wfs?service=WFS&version=2.0.0&request=GetFeature&typeName=inspire_gsaa:LU.GSAA.AGRICULTURAL_PARCELS_2023&propertyName=geom,pollu_id,taotlusaasta,pindala_ha,taotletud_kultuur,taotletud_maakasutus>
- 2024: converted 2026-10-13 with fiboa-cli 0.21.0, vecorel-cli 0.4.0 from <https://kls.pria.ee/geoserver/inspire_gsaa/wfs?service=WFS&version=2.0.0&request=GetFeature&typeName=inspire_gsaa:LU.GSAA.AGRICULTURAL_PARCELS_2024&propertyName=geom,pollu_id,taotlusaasta,pindala_ha,taotletud_kultuur,taotletud_maakasutus>
- 2025: converted 2026-12-05 with fiboa-cli 0.30.0+g58c3ab4f9555, vecorel-cli 0.4.4 from <https://kls.pria.ee/geoserver/inspire_gsaa/wfs?service=WFS&version=2.0.0&request=GetFeature&typeName=inspire_gsaa:LU.GSAA.AGRICULTURAL_PARCELS_2025&propertyName=geom,pollu_id,taotlusaasta,pindala_ha,taotletud_kultuur,taotletud_maakasutus>

The conversion is deterministic and lives in [fiboa-cli](https://github.com/fiboa/cli); changes to how a column is mapped are made there, not in this catalog.

## License

CC-BY-SA-3.0. Attribution: © Põllumajanduse Registrite ja Informatsiooni Amet The 2015 edition, which the source above does not offer, comes from Field boundaries for Estonia — EuroCrops V2 (Joint Research Centre, European Commission, converter `ec_ee`), under CC-BY-4.0; attribution: European Commission, Joint Research Centre — EuroCropsV2; its item carries those terms.
