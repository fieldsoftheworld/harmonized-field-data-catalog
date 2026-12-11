# Working in this repository

Developer and agent guide for `harmonized-field-data-catalog`. The published catalog has its own, separate guide at `catalog/AGENTS.md` (generated).

## The two boundaries

**`catalog/` is the published catalog.** Everything in it is synced 1:1 to `s3://ftw/harmonized-field-data/` by `tools/publish.py`, and nothing outside it ever is. Do not move a file into `catalog/` to make it publish, and do not widen the walk in `publish.py`. Data files are gitignored (`*.parquet`, `*.pmtiles`); locally they appear under `catalog/` only as symlinks into `staging/`, created by `catalogize.py` so the link gate can resolve them. They are uploaded from `staging/` by `tools/upload_data.py`, which is scoped by directory (`year=*`, `latest`) and suffix, plus one root file with `--root`: `harmonized-field-data.pmtiles`, the newest edition of every collection tiled by `tools/root_tiles.py`, whose facts (`root_tiles.json`, in git) catalogize turns into the root's `rel: pmtiles` link and README section (a link, not an asset: Portolan allows no assets on a catalog).

**Conversion logic lives in fiboa-cli.** This repository never transforms data. If a column is mapped wrongly, a source URL moved, a license string is off, or a year is missing, the fix goes to `fiboa_cli/datasets/<id>.py` in [fiboa/cli](https://github.com/fiboa/cli); this repository only chooses what to publish (`datasets.yaml`) and wraps the converter's output in Portolan metadata. The one exception is layout, not content: `build.py` turns `collection` and a single `determination:datetime` from the file's collection metadata into columns (`keep_collection_columns()`), so that every edition has them.

## Edit the generator, not the output

`tools/catalogize.py` writes every file under `catalog/<id>/` and the root documents (`tools/catalogize_parts.py` for a collection with `parts` in the manifest: one collection fed by several converters, each part edition an item with its own license). A hand edit there is overwritten on the next build. Change the template code, the manifest, `tools/field_descriptions.yaml` (specification wording for fiboa columns, each with its source), or the upstream facts (converter, data survey).

Every sentence in the generated documentation is one of three kinds, and stays that way:

- **attested** — copied from the converter, the fiboa data survey, or the specification, with the link;
- **derived** — measured from the files while generating; the query is printed and its output follows as comments;
- nothing else. When a column has no documented meaning the text says so instead of guessing.

## Build, check, publish

```bash
pixi run python tools/build.py <id>        # stage (fiboa convert, validate, tiles) → catalogize → thumbnail → catalogize
pixi run python tests/run_all.py           # manifest, links, publish contract, stac-check, rashid
pixi run rashid check catalog              # full pass incl. byte checks (CI runs --no-data)
pixi run python tools/upload_data.py <id> --confirm
pixi run python tools/root_tiles.py         # after the collections: one archive of every newest edition (hours)
pixi run python tools/upload_data.py --root --confirm
pixi run python tools/publish.py --confirm      # first runs tools/live_gate.py on the collections it uploads
pixi run rashid check catalog --live --live-base-url https://data.source.coop/ftw/harmonized-field-data
```

`publish.py --confirm` checks each collection whose metadata it uploads and refuses when the `file:size` of a data file (parquet, pmtiles) differs from the object in the bucket (`PTL-LIV-002`), or when the collection's partitions differ in schema (`PTL-DAT-014`) beyond the table in `docs/conformance.md`. Upload the data before the metadata. After uploading data without new metadata, run `pixi run python tools/live_gate.py <id>`. `--no-live-gate` skips the check; say why in the PR.

Look at every thumbnail you generate. `thumbnail.py`'s blank-probe gate only proves that some data landed in the frame.

## Rules that keep the gates honest

- `ACCEPTED` in `tests/test_conformance.py` is empty. Never add a rule there without a row in `docs/conformance.md` naming where it fires, why, and the tracking issue.
- `CI_LIGHT=1` (set in CI) lets `tests/test_links.py` skip hrefs to data files that are not in git; it skips nothing else and prints how many it skipped. Run the gates without it locally, with `staging/` populated.
- `stac-check` is advisory, `rashid` is the gate. Do not add a `self` link to the *tracked* `catalog.json` to silence stac-check — `tools/publish.py` already adds an absolute one to the root catalog it uploads (PORTO-CORE-081, since Portolan v0.2.0); keeping it out of the tracked tree is what lets the same files validate in the repository, a preview, and production.
- Pin `rashid` identically in `pyproject.toml` and `.github/workflows/ci.yml`.
- Commit metadata changes with the build that produced them; a collection whose `updated` or checksums disagree with the bucket is a conformance failure.

## Publishers and state

Two publishers exist in the Portolan world. This repository uses the template's stateless `tools/publish.py` (size + MD5 against the bucket listing), not `portolan push` and its `versions.json`. Content-type changes need `--force`, because a listing does not carry content types. Publishing never deletes: remove stale objects in the bucket deliberately. `tools/orphans.py` lists the objects the catalog neither publishes nor links; it only reads, and what it lists includes files put next to the catalog by hand.

## Pointing back at this repository

`catalog/catalog.json` carries `rel: vcs` and `rel: issues` links to this repository (absolute URLs). No `git:*` fields; the Portolan spec has not standardised them ([portolan-spec#145](https://github.com/portolan-sdi/portolan-spec/issues/145)).
