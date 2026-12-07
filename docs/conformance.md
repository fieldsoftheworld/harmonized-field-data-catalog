# Portolan Conformance

Conformance means passing [rashid](https://github.com/portolan-sdi/rashid),
not claiming to conform, so it runs in CI:

```bash
python3 tests/test_conformance.py
```

That gate fails on any error-severity finding whose rule is not listed below.
The list starts empty and it must never grow without a row here. A known
deviation with an issue number is a debt someone can pay off. A silently
widened allow-list is a false claim about what this catalog conforms to.

This file also records workarounds for the other validator CI runs. Those are
not conformance debts, because the catalog is correct and the validator is not.
They live here so nobody has to read CI code to find out why a gate skips
something.

## Accepted deviations

None. (`ACCEPTED` in `tests/test_conformance.py` only gates error-severity
findings; the warnings below are not blocking and need no waiver.)

## Notes on the current rashid run

- **Fan-out (`PTL-CAT-001`, warning, pre-existing since v0.1.2)**: the root
  catalog (79 children) and the `ch` (40) and `nl` (22) collections exceed
  the twenty-child guideline for subcatalog grouping (`PORTO-CORE-078`).
  Restructuring a flat catalog of this size into thematic subcatalogs is a
  user-visible change to every collection's URL and is explicitly a
  checkpoint in the migration guidance, not a Portolan v0.3.0 delta item.
  Left for a maintainer decision; tracked as a follow-up rather than fixed
  in the v0.3.0 migration.
- **Partition data checks are not run locally, by default**: every
  collection's `partition:glob` is an absolute `s3://` URL (already
  compliant with the v0.3.0 `PORTO-FMT-064` requirement). `rashid check
  catalog --no-data` (what CI runs) cannot list or read those partitions
  from a local relative tree, so a clean `--no-data` run says nothing
  about `PTL-DAT-*` checks on the data itself. `tests/test_conformance.py`
  stays on `--no-data` deliberately — reading every collection's live
  bytes on every push would be slow and depend on a third-party host.
  Every collection also carries a `storage:schemes` entry
  (`PORTO-FMT-066`): Source Cooperative's proxy is S3-compatible but is
  not AWS, so without it a client (rashid included) assumes the AWS S3
  hostname template and the listing comes back `403`, rather than a
  Portolan error — confirmed by temporarily removing the entry and
  re-running `rashid check --data` against two live collections, which
  then reported `PTL-DAT-000: listing the glob denied`. With the entry
  restored, the same run lists and reads the live partitions cleanly (0
  findings; traced with `rashid -vv --timings` to confirm the `http.list`
  and `http.range` calls actually happened against
  `data.source.coop`, not merely "no error because nothing ran"), and a
  glob rewritten to match no file reports a distinct
  `PTL-DAT-000: the glob matches none of the N object(s) listed under it`
  rather than failing silently. rashid's spatial-order check
  (`PTL-DAT-006`, incubating per 0.3.0) reports a finding only when a file
  fails the check — per its own source, "a validator's silence reads as a
  pass" — so a clean file produces no visible rule id, which is the
  expected shape of a passing result, not evidence the check didn't run.
  Full details, including the exact commands, are in the v0.3.0 migration
  PR. Checking every collection's live data on every push is still out of
  scope for CI; `rashid check <url> --live` (or `--live-base-url`) against
  the published catalog remains the full-coverage check, for after
  publication.

<!--
When you accept one, add a row and a section explaining it, like this:

| Rule | Where | Why accepted | Tracking |
|---|---|---|---|
| PTL-VIZ-001 | all thumbnails | WebP is not yet permitted; the size saving is 4x | portolan-spec#121 |

Then add the rule id to ACCEPTED in tests/test_conformance.py. Both, or
neither.
-->

## Partition schemas that differ by edition

rashid's `PTL-DAT-014` asks every partition of a collection to share one Parquet
schema. It reads the files in the bucket, so only a check with the data pass
sees it (`rashid check catalog --live --live-base-url
https://data.source.coop/ftw/harmonized-field-data`); the `--no-data` gate in CI
does not. Some editions cannot share a schema, because the source itself
changed between years, or because an edition comes from EuroCrops (a
`backfill` in `datasets.yaml`), which carries fewer columns than the national
converter. These are expected. Each edition's item lists its columns in
`table:columns`.

Read several editions with DuckDB's `union_by_name = true`. A column an edition
does not have is then NULL in that edition's rows:

```sql
INSTALL httpfs; LOAD httpfs;
CREATE SECRET sc (TYPE s3, PROVIDER config, ENDPOINT 'data.source.coop', URL_STYLE 'path', REGION 'us-west-2');

SELECT year, count(*) AS fields, count(typology) AS with_typology
FROM read_parquet('s3://ftw/harmonized-field-data/be_vlg/year=*/*.parquet',
                  hive_partitioning = true, union_by_name = true)
GROUP BY year ORDER BY year;
```

Without `union_by_name`, DuckDB takes the first file's columns: the query above
fails with `Referenced column "typology" not found`, and `SELECT *` drops the
columns the first edition does not have.

The tables list, per collection, the columns that differ and the editions in
the bucket that have them (measured from the partition footers on
2026-12-06). Add a row to the first table only for a difference the source or
a backfill causes, and to the second only for one the build tools cause, with
the years.

`tools/publish.py --confirm` runs `tools/live_gate.py`, which refuses to
publish on a `PTL-DAT-014` error unless every column it names is listed in
either table for that collection. The gate reads these tables; they are the
only list. It waives a listed column in every edition of the collection (the
years are not checked), and rashid reports no type change in a file whose
columns already differ.

<!-- partition-schemas:begin -->
| Collection | Columns | Editions with them | Cause |
|---|---|---|---|
| `be_vlg` | `block_id` | 2018– | backfill: EuroCrops 2008–2017 has no block id |
| `be_vlg` | `typology` | 2023– | source: added in 2023 (empty from 2025) |
| `bg` | `crop:name` | 2021, 2023– | source: the 2022 file has no crop names |
| `ch` | `crop:name` | all but `ch_zh` 2017 | source: empty for Zurich 2017, so vecorel-cli moved it to the metadata |
| `de_bb` | `flik` | 2026 | backfill: EuroCrops 2010–2023 has no field block id |
| `de_he` | `crop:code`, `crop:name`, `crop:name_en` | 2025 | source: crops from 2025 only |
| `de_nrw` | `flik`, `inspire:id` | 2026 | backfill: EuroCrops 2019–2023 has neither |
| `dk` | `crop:code`, `crop:name`, `hcat:code`, `hcat:name`, `hcat:name_en` | 2010– | source: 2008 and 2009 have no crops |
| `ee` | `land_use`, `parcel_id` | 2016– | backfill: EuroCrops 2015 has neither |
| `es` | `admin_municipality_code`, `admin_province_code`, `crop:name`, `cultivation_surface`, `irrigation_system` | 2025 | backfill: EuroCrops 2021–2023 has none of them |
| `es_cb` | `admin_municipality_code` | all but 2015 | source: not in the 2015 layer |
| `fr` | `crop:name`, `group_code`, `parcel_id` | 2017, 2019– | backfill: EuroCrops 2015, 2016 and 2018 has none of them |
| `hr` | `eligibility_coef` | 2012– | source: empty in 2011, so vecorel-cli moved it to the metadata |
| `hr` | `anc`, `natura2000_ok`, `rp`, `sanitary_protection_zone` | 2014– | source: empty or absent before 2014 (an empty one moved to the metadata) |
| `hr` | `anc_area`, `natura2000_pop`, `natura2000_povs`, `ot_nat`, `tvpv` | 2015– | source: added in 2015 |
| `hr` | `ot_nat_area` | 2016– | source: added in 2016 |
| `si` | `crop:name`, `crop:name_en` | 2020– | source: 2019 has crop codes only |

Until these editions are rebuilt, some differences come from the tools that
built them rather than from the source. vecorel-cli moves a column with one
value in every row into the file's collection metadata, so an edition with one
determination date lost `determination:datetime`; and vecorel-cli 0.2.18 and
later (fiboa-cli builds with 0.4) no longer write the `collection` column.
These rows go once fiboa-cli writes both as columns and the editions are
rebuilt with it; until then they are debt, not expected differences:

| Collection | Columns | Editions with them | Cause |
|---|---|---|---|
| `at` | `collection` | 2018–2024 | vecorel-cli 0.2.16 wrote it, 0.4 (2015–2017, 2025, 2026) does not |
| `at` | `determination:datetime` | 2018– | one value per edition in the EuroCrops backfill 2015–2017 |
| `cz` | `determination:datetime` | 2023– | one value per edition in 2019–2022 |
| `de_bb` | `determination:datetime` | 2026 | one value per edition in the EuroCrops backfill |
| `de_nrw` | `determination:datetime` | 2026 | one value per edition in the EuroCrops backfill |
| `de_sh` | `determination:datetime` | 2023, 2025 | one value in 2024 and 2026 |
| `es_cb` | `metrics:area` | 2010–2014, 2016, 2020, 2023 | no area in the other layers; fiboa-cli measures a missing area since fiboa/cli#323, after these builds |
| `es_cl` | `metrics:area` | 2026 | no area in the source; fiboa-cli measures a missing area since fiboa/cli#323, after the 2025 build |
| `es_ib` | `determination:datetime` | 2026 | one value per edition in 2022–2025 |
| `hr` | `collection` | 2011–2023 | vecorel-cli 0.2.16 wrote it, 0.4 (2024) does not |
| `ie` | `collection` | 2022–2024 | vecorel-cli 0.2.16 wrote it, 0.4 (2025, uploaded with new-editions-202612) does not |
<!-- partition-schemas:end -->

## Validator workarounds

### Data hrefs are not checked in CI

`tests/test_links.py` resolves every relative href against the working tree. Data
files (`*.parquet`, `*.pmtiles`) are gitignored, so a clean checkout in CI has the
metadata but not the bytes. With `CI_LIGHT=1` (set in `.github/workflows/ci.yml`)
the gate skips hrefs with those two suffixes, counts them, and prints the count.
Everything else is still checked. Run the gates locally without `CI_LIGHT`, with
`staging/` populated, before publishing.
