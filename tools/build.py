#!/usr/bin/env python3
"""Build one or more datasets end to end.

For every dataset (and every year in ``datasets.yaml``):

1. ``stage()`` fills ``staging/<id>/year=<year>/``: ``fiboa convert`` and
   ``fiboa validate`` (all conversion logic is fiboa-cli's; in between,
   ``keep_collection_columns()`` makes ``collection`` and a single
   ``determination:datetime`` columns, so all editions have them), PMTiles with
   ogr2ogr and tippecanoe, and the ``collection.json`` catalogize reads.
2. a row-count check against the neighbouring editions, which warns when a
   conversion quietly changed what it keeps (``--strict-row-counts`` to fail).
3. ``converter_meta.py`` dumps the converter's declared metadata.
4. ``catalogize.py`` writes ``catalog/<id>/`` and regenerates the root.
5. ``thumbnail.py`` renders the thumbnail when a chiitiler server is running
   (skipped with a warning otherwise), then catalogize registers it.
6. optionally ``upload_data.py`` sends the data files to the bucket.

    python tools/build.py nl                 # steps 1-4
    python tools/build.py nl --upload        # and upload the data
    python tools/build.py --all              # every dataset in the manifest
    python tools/build.py nl --year 2024     # one edition only

A collection with ``parts`` (``ch``) stages each part with its own converter as
``year=<Y>/<part>-<Y>.parquet`` beside ``<part>-<Y>.collection.json``, keeps
each part's converter metadata in ``converters/<part>.json``, and tiles the
newest edition of every part into one ``latest/<id>.pmtiles``. A part without
years is converted once into ``tmp/`` and filed under the most frequent year of
its ``determination:datetime``. The row-count check runs per part.

A dataset with ``hcat_names`` gets those HCAT names in ``hcat:name`` (fix_hcat_names),
for editions an older fiboa-cli spelled otherwise and that cannot be converted again.

A dataset with ``backfill`` converts the years its own source lacks with
another converter, filed like its own editions (``year=<Y>/<id>-<Y>.parquet``);
that converter's metadata goes to ``converters/<converter>.json``.

fiboa-cli is found through $FIBOA_CMD (default ``fiboa``) and the interpreter
that has it installed through $FIBOA_PYTHON (default ``python``). Set both to
e.g. ``pixi run -e dev --manifest-path ../cli/pyproject.toml fiboa`` to use a
checkout of fiboa-cli; the build then records the checkout's commit after the
version in ``processing:software`` (``0.30.0+g13b563f0a1b2``, ``.dirty`` with
uncommitted changes; ``+local`` for a copy installed from a directory), so it
is not mistaken for the release. Steps are idempotent: existing staging files are reused,
delete them to reconvert.
"""
from __future__ import annotations

import argparse
import functools
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

from common import (
    FILE_EXTENSION,
    PMTILES_TYPE,
    ROOT,
    STAGING_DIR,
    WEB_MAP_LINKS_EXTENSION,
    Dataset,
    Manifest,
    determination_years,
    file_facts,
    file_stem,
    parquet_row_count,
    read_json,
    staged_part_years,
    staging_converter_meta,
    staging_part_stac,
    staging_year_dir,
    write_json,
)

FIBOA_CMD = shlex.split(os.environ.get("FIBOA_CMD", "fiboa"))
FIBOA_PYTHON = shlex.split(os.environ.get("FIBOA_PYTHON", "python"))
CACHE_DIR = ROOT / "cache"


def run(cmd: list[str], **kwargs) -> None:
    print("$ " + " ".join(shlex.quote(c) for c in cmd), flush=True)
    subprocess.run(cmd, check=True, cwd=ROOT, **kwargs)


TIPPECANOE_OPTS = ["-zg", "--drop-densest-as-needed", "--extend-zooms-if-still-dropping"]


def convert(converter_id: str, parquet: Path, variant: str | None = None) -> None:
    parquet.parent.mkdir(parents=True, exist_ok=True)
    cmd = [*FIBOA_CMD, "convert", converter_id, "-c", str(CACHE_DIR), "-o", str(parquet)]
    if variant:
        cmd += ["--variant", variant]
    run(cmd)


def split_source_path(dataset_id: str) -> Path:
    return STAGING_DIR / dataset_id / "tmp" / f"{dataset_id}.parquet"


def split_source(dataset_id: str, command: str | None = None) -> Path:
    """The whole conversion of a ``split_by_year`` dataset, converted once per build.

    Written under another name and moved into place, so a crashed conversion is
    never reused. prepare() deletes it after a full build: a later rebuild of a
    year then converts again instead of splitting an old conversion.
    """
    full = split_source_path(dataset_id)
    if not full.exists():
        partial = full.with_suffix(".partial.parquet")
        partial.unlink(missing_ok=True)
        convert(command or dataset_id, partial)
        os.replace(partial, full)
    return full


def write_year_split(full: Path, year: str, years: list[str], target: Path) -> None:
    """Write the rows of ``full`` whose determination:datetime falls in ``year`` to ``target``.

    The years in the data must be exactly ``years`` (the manifest's list), so no row
    is left out unnoticed. pyarrow keeps the file's schema metadata (geo, fiboa
    collection), which fiboa validate needs.
    """
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    table = pq.read_table(full)
    if "determination:datetime" not in table.column_names:
        raise SystemExit(f"{full}: split_by_year needs a determination:datetime column")
    row_years = pc.year(table["determination:datetime"])
    if row_years.null_count:
        raise SystemExit(f"{full}: {row_years.null_count} rows have no determination:datetime")
    found = sorted(str(y) for y in pc.unique(row_years).to_pylist())
    if found != sorted(years):
        raise SystemExit(f"{full}: the data holds years {found}; datasets.yaml lists {sorted(years)}")
    part = table.filter(pc.equal(row_years, int(year)))
    # the file-level bbox in the geo metadata describes these rows, not the whole source
    metadata = dict(table.schema.metadata or {})
    if b"geo" in metadata and "bbox" in part.column_names:
        geo = json.loads(metadata[b"geo"])
        bbox = part["bbox"]
        extent = [pc.min(pc.struct_field(bbox, k)).as_py() for k in ("xmin", "ymin")]
        extent += [pc.max(pc.struct_field(bbox, k)).as_py() for k in ("xmax", "ymax")]
        geo["columns"][geo["primary_column"]]["bbox"] = extent
        metadata[b"geo"] = json.dumps(geo).encode()
    source = pq.ParquetFile(full)
    row_group = source.metadata.row_group(0).num_rows if source.metadata.num_row_groups else None
    compression = source.metadata.row_group(0).column(0).compression.lower() if row_group else "zstd"
    target.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(part.replace_schema_metadata(metadata), target, compression=compression, row_group_size=row_group)


# Columns every edition has, so that the editions of a dataset read together (a
# hive glob over year=*) find them in every file; see keep_collection_columns().
COLLECTION_KEY = "collection"
DETERMINATION_KEY = "determination:datetime"
# the level vecorel-cli writes zstd at (vecorel_cli/encoding/geoparquet.py)
VECOREL_ZSTD_LEVEL = 15


def collection_metadata(schema) -> dict:
    """The fiboa/vecorel collection metadata of a file (its ``collection`` key), or {}."""
    raw = (schema.metadata or {}).get(COLLECTION_KEY.encode())
    return json.loads(raw) if raw else {}


def collection_id(meta: dict) -> str:
    """The collection id fiboa-cli wrote: ``collection``, else the only key of ``schemas``."""
    cid = meta.get(COLLECTION_KEY)
    if isinstance(cid, str) and cid:
        return cid
    schemas = list(meta.get("schemas") or {})
    if len(schemas) == 1:
        return schemas[0]
    raise SystemExit(f"no collection id in the collection metadata: {sorted(meta)}")


def parse_determination(value):
    """A determination date from the collection metadata, in the type fiboa-cli writes the column in."""
    import datetime

    import pyarrow as pa

    if not isinstance(value, str):
        raise SystemExit(f"{DETERMINATION_KEY} in the collection metadata is not a date: {value!r}")
    moment = datetime.datetime.fromisoformat(value)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    return pa.scalar(moment, type=pa.timestamp("ms", tz="UTC"))


def missing_columns(schema) -> tuple[dict, dict]:
    """The constant columns a file lacks (name -> pyarrow scalar), and its collection metadata without them."""
    import pyarrow as pa

    meta = collection_metadata(schema)
    columns = {}
    if COLLECTION_KEY not in schema.names:
        columns[COLLECTION_KEY] = pa.scalar(collection_id(meta), type=pa.string())
    if DETERMINATION_KEY not in schema.names and meta.get(DETERMINATION_KEY) is not None:
        columns[DETERMINATION_KEY] = parse_determination(meta.pop(DETERMINATION_KEY))
    return columns, meta


def append_constant_columns(parquet: Path, columns: dict, meta: dict) -> None:
    """Rewrite ``parquet`` with ``columns`` appended and ``meta`` as its collection metadata.

    Row group by row group, so a large edition is not read into memory at once. The
    other schema metadata (geo, pandas), the compression and the row groups are kept.
    Written beside the file and moved into place, so a crash never leaves half a file.
    """
    import pyarrow as pa
    import pyarrow.parquet as pq

    source = pq.ParquetFile(parquet)
    # fiboa validate requires collection to be non-nullable, as fiboa-cli writes it
    fields = [pa.field(name, value.type, nullable=name != COLLECTION_KEY) for name, value in columns.items()]
    schema = source.schema_arrow
    for field in fields:
        schema = schema.append(field)
    schema = schema.with_metadata({**(schema.metadata or {}), COLLECTION_KEY.encode(): json.dumps(meta).encode()})
    groups = source.metadata.num_row_groups
    compression = source.metadata.row_group(0).column(0).compression.lower() if groups else "zstd"
    partial = parquet.with_name(parquet.name + ".partial")
    try:
        with pq.ParquetWriter(partial, schema, compression=compression, compression_level=compression_level(compression)) as writer:
            for i in range(groups):
                group = source.read_row_group(i)
                for field, value in zip(fields, columns.values()):
                    group = group.append_column(field, pa.repeat(value, group.num_rows))
                writer.write_table(group, row_group_size=max(group.num_rows, 1))
        os.replace(partial, parquet)
    finally:
        partial.unlink(missing_ok=True)


def compression_level(compression: str) -> int | None:
    """vecorel-cli's zstd level; a Parquet file does not record it, and pyarrow's default is ~20% larger."""
    return VECOREL_ZSTD_LEVEL if compression == "zstd" else None


def keep_collection_columns(parquet: Path) -> bool:
    """Give an edition ``collection`` and ``determination:datetime`` as columns; True if rewritten.

    vecorel-cli (under fiboa-cli) writes ``collection`` only to the collection
    metadata, and moves any column with one value for every row there too, so an
    edition with a single determination date has no ``determination:datetime``
    column while its neighbours do. ``collection`` becomes a column of the id
    fiboa-cli wrote (the converter's, also for parts and backfills); a single
    determination date becomes a column again and leaves the metadata. Other
    single values stay in the metadata as fiboa-cli wrote them.
    """
    import pyarrow.parquet as pq

    columns, meta = missing_columns(pq.read_schema(parquet))
    if not columns:
        return False
    print(f"{parquet.name}: adding the column(s) {', '.join(columns)}", flush=True)
    append_constant_columns(parquet, columns, meta)
    return True


HCAT_CODE, HCAT_NAME = "hcat:code", "hcat:name"


def fix_hcat_names(parquet: Path, names: dict[str, str]) -> int:
    """Set ``hcat:name`` to ``names[hcat:code]`` where it differs; the number of rows changed.

    For editions that an older fiboa-cli converted with a name HCAT spells otherwise
    and whose source is gone, so they cannot be converted again (``hcat_names`` in
    datasets.yaml). Rewritten row group by row group, like append_constant_columns(),
    keeping the schema, its metadata, the compression and the row groups; a file with
    nothing to change is not rewritten.
    """
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    source = pq.ParquetFile(parquet)
    schema = source.schema_arrow
    if not names or HCAT_CODE not in schema.names or HCAT_NAME not in schema.names:
        return 0
    codes = pa.array(list(names), pa.string())
    fixed = pa.array(list(names.values()), pa.string())

    def corrected(group):
        code = pc.cast(group[HCAT_CODE], pa.string())
        wanted = pc.take(fixed, pc.index_in(code, value_set=codes))
        change = pc.and_kleene(pc.is_valid(wanted), pc.not_equal(pc.fill_null(group[HCAT_NAME], ""), wanted))
        change = pc.fill_null(change, False)
        name = pc.if_else(change, wanted, group[HCAT_NAME]).cast(schema.field(HCAT_NAME).type)
        return group.set_column(group.schema.get_field_index(HCAT_NAME), schema.field(HCAT_NAME), name), pc.sum(change).as_py() or 0

    groups = source.metadata.num_row_groups
    if not sum(corrected(source.read_row_group(i, columns=[HCAT_CODE, HCAT_NAME]))[1] for i in range(groups)):
        return 0
    compression = source.metadata.row_group(0).column(0).compression.lower()
    partial = parquet.with_name(parquet.name + ".partial")
    changed = 0
    try:
        with pq.ParquetWriter(partial, schema, compression=compression, compression_level=compression_level(compression)) as writer:
            for i in range(groups):
                group, n = corrected(source.read_row_group(i))
                changed += n
                writer.write_table(group, row_group_size=max(group.num_rows, 1))
        os.replace(partial, parquet)
    finally:
        partial.unlink(missing_ok=True)
    print(f"{parquet.name}: hcat:name corrected in {changed:,} rows ({', '.join(f'{c} {n!r}' for c, n in names.items())})", flush=True)
    return changed


def finish_edition(parquet: Path, hcat_names: dict[str, str] | None = None) -> None:
    """What every staged edition passes after conversion: HCAT names, the shared columns, then ``fiboa validate``."""
    fix_hcat_names(parquet, hcat_names or {})
    keep_collection_columns(parquet)
    run([*FIBOA_CMD, "validate", "-n", "-1", str(parquet)])


def stage(
    dataset_id: str,
    year: str,
    has_variants: bool,
    latest: bool = True,
    converter_id: str | None = None,
    split_years: list[str] | None = None,
    command: str | None = None,
    hcat_names: dict[str, str] | None = None,
) -> None:
    """One edition, filed as <id>-<year> also when another converter backfills it.

    With ``split_years`` (a ``split_by_year`` dataset) the edition is that year's rows
    of the single conversion. ``command`` is the fiboa-cli command when it is not the
    converter id (the manifest's ``converter:``).
    """
    converter_id = converter_id or dataset_id
    command = command or converter_id
    out = staging_year_dir(dataset_id, year)
    out.mkdir(parents=True, exist_ok=True)
    # named after its STAC item, also when the year is only a label and not a converter variant
    stem = file_stem(dataset_id, year)
    parquet, pmtiles = out / f"{stem}.parquet", out / f"{stem}.pmtiles"

    if not parquet.exists():
        if split_years:
            write_year_split(split_source(dataset_id, command), year, split_years, parquet)
        else:
            convert(command, parquet, year if has_variants else None)
    finish_edition(parquet, hcat_names)

    # only the newest edition is rendered in the browser; tiles for older
    # editions would double the storage without ever being seen
    # tiled again when the edition changed since, e.g. by keep_collection_columns()
    if latest and (not pmtiles.exists() or pmtiles.stat().st_mtime < parquet.stat().st_mtime):
        make_pmtiles(parquet, pmtiles, dataset_id)
    describe(converter_id, parquet, pmtiles if pmtiles.exists() else None, out / "collection.json", layer=dataset_id)


def stage_part(dataset_id: str, part_id: str, year: str) -> None:
    """One edition of a part: a converter variant, staged as <part>-<year>."""
    parquet = staging_year_dir(dataset_id, year) / f"{file_stem(part_id, year)}.parquet"
    if not parquet.exists():
        convert(part_id, parquet, year)
    finish_edition(parquet)
    describe(part_id, parquet, None, staging_part_stac(dataset_id, part_id, year))


def stage_part_snapshot(dataset_id: str, part_id: str) -> None:
    """A part without variants: convert once, and file it under the year the data holds.

    The source is the part's current state, so its year is read from the file:
    the most frequent year of ``determination:datetime``. catalogize notes a
    file that holds other years too. A staged edition is reused; delete it to
    take a new snapshot.
    """
    years = staged_part_years(dataset_id, part_id)
    if not years:
        parquet = STAGING_DIR / dataset_id / "tmp" / f"{part_id}.parquet"
        if not parquet.exists():
            convert(part_id, parquet)
        counts = determination_years(parquet)
        if not counts:
            raise SystemExit(f"{part_id}: no determination:datetime in {parquet}, so no year to file it under")
        year = counts[0][0]
        target = staging_year_dir(dataset_id, year) / f"{file_stem(part_id, year)}.parquet"
        target.parent.mkdir(parents=True, exist_ok=True)
        print(f"{part_id}: {', '.join(f'{y}: {n:,}' for y, n in counts)} rows by year; filed under {year}", flush=True)
        os.replace(parquet, target)
        years = [year]
    for year in years:
        stage_part(dataset_id, part_id, year)


def stage_parts(ds: Dataset, only_year: str | None) -> None:
    for part in ds.parts.values():
        if part.years:
            for year in part.years:
                if only_year in (None, year):
                    stage_part(ds.id, part.id, year)
        elif only_year is None:
            stage_part_snapshot(ds.id, part.id)
        else:
            print(f"{part.id}: no years in the manifest, skipped with --year", flush=True)


def stage_parts_pmtiles(ds: Dataset) -> None:
    """One PMTiles for the collection, from the newest edition of every part.

    The editions are tiled as one layer named after the collection; the tiles'
    attribution names every part, since the map shows them together. Older
    editions get no tiles, as for any other collection.
    """
    latest = ds.latest_per_part()
    sources = [staging_year_dir(ds.id, y) / f"{file_stem(p, y)}.parquet" for p, y in latest.items()]
    pmtiles = STAGING_DIR / ds.id / "latest" / f"{ds.id}.pmtiles"
    if pmtiles.exists() and pmtiles.stat().st_mtime >= max(s.stat().st_mtime for s in sources):
        return
    attributions = []
    for part_id in latest:
        meta = read_json(staging_converter_meta(ds.id, part_id))
        attributions.append(meta.get("attribution") or meta.get("provider") or part_id)
    make_pmtiles(sources, pmtiles, ds.id, attribution="; ".join(attributions))


def ogr_geojsonseq(parquet: Path) -> list[str]:
    """ogr2ogr argv streaming ``parquet`` as GeoJSONSeq in lon/lat to stdout.

    Read through the SQLite dialect: GDAL 3.13's Parquet reader garbles the strings
    of a few features (empty id, invalid UTF-8) in some files, depending on column
    order and values (GloCAB: a timestamp column first, ids spatially shuffled), and
    fiboa-cli writes columns in set order, so any conversion can hit it. The SQLite
    dialect reads the same values without the corruption.
    """
    sql = f'SELECT * FROM "{parquet.stem}"'
    return ["ogr2ogr", "-t_srs", "EPSG:4326", "-f", "GeoJSONSeq", "/vsistdout/", str(parquet), "-dialect", "SQLite", "-sql", sql]


def make_pmtiles(sources: Path | list[Path], pmtiles: Path, layer: str, attribution: str | None = None) -> None:
    """Tile one or more GeoParquet files into one layer (ogr2ogr, one after another, into tippecanoe)."""
    sources = [sources] if isinstance(sources, Path) else sources
    pmtiles.parent.mkdir(parents=True, exist_ok=True)
    # tippecanoe refuses to overwrite a tileset, and stage() tiles again when the edition changed
    pmtiles.unlink(missing_ok=True)
    # tippecanoe ignores $TMPDIR and spills into /tmp, which is often a small partition
    tmp = ["-t", os.environ["TMPDIR"]] if os.environ.get("TMPDIR") else []
    extra = ["--attribution", attribution] if attribution else []
    tippecanoe = ["tippecanoe", *tmp, *TIPPECANOE_OPTS, "--projection=EPSG:4326", *extra, "-o", str(pmtiles), "-l", layer]
    print(f"$ {shlex.join(tippecanoe)}", flush=True)
    tiles = subprocess.Popen(tippecanoe, stdin=subprocess.PIPE)
    failed = 0
    for parquet in sources:
        ogr = ogr_geojsonseq(parquet)
        print(f"  <- {shlex.join(ogr)}", flush=True)
        failed = failed or subprocess.run(ogr, stdout=tiles.stdin).returncode
    tiles.stdin.close()
    if tiles.wait() != 0 or failed:
        pmtiles.unlink(missing_ok=True)
        raise subprocess.CalledProcessError(tiles.returncode or failed, tippecanoe)


def describe(dataset_id: str, parquet: Path, pmtiles: Path | None, stac_file: Path, layer: str | None = None) -> None:
    """The collection.json catalogize reads: fiboa's STAC with relative hrefs, sizes and checksums.

    ``dataset_id`` is the converter that wrote the file; ``layer`` the PMTiles layer, if not that.
    """
    newest = max(p.stat().st_mtime for p in (parquet, pmtiles) if p is not None)
    if stac_file.exists() and stac_file.stat().st_mtime >= newest:
        return
    run([*FIBOA_CMD, "create-stac-collection", str(parquet), "-o", str(stac_file)])
    data = read_json(stac_file)
    if data["id"] != dataset_id:
        stac_file.unlink()
        raise SystemExit(f"{parquet}: collection id {data['id']!r}, expected {dataset_id!r}")

    extensions = data.setdefault("stac_extensions", [])
    extensions += [e for e in (FILE_EXTENSION, WEB_MAP_LINKS_EXTENSION if pmtiles else None) if e and e not in extensions]
    title = data.get("title") or dataset_id
    asset = data["assets"]["data"]
    software = asset.get("processing:software") or {}
    if "fiboa-cli" in software:
        software["fiboa-cli"] = software_version(software["fiboa-cli"], fiboa_cli_source())
    asset.update({"href": f"./{parquet.name}", "title": f"{title} (GeoParquet)", **file_facts(parquet)})
    data["links"] = [link for link in data.get("links", []) if link.get("rel") != "pmtiles"]
    if pmtiles:
        href = f"./{pmtiles.name}"
        data["links"].append({"rel": "pmtiles", "href": href, "type": PMTILES_TYPE, "title": "Web map tiles", "pmtiles:layers": [layer or dataset_id]})
        data["assets"]["visual"] = {"href": href, "type": PMTILES_TYPE, "title": f"{title} (PMTiles)", "roles": ["visual"], **file_facts(pmtiles)}
    write_json(stac_file, data)


# an edition this far from its neighbour is reported; see check_row_counts
DEFAULT_ROW_COUNT_TOLERANCE = 0.25


def check_row_counts(dataset_id: str, years: list[str], tolerance: float, part_id: str | None = None) -> list[str]:
    """Report editions whose row count jumps against the preceding one.

    A conversion that quietly changes what it keeps still writes a valid file,
    so no other step notices: es_ga 2022 came out 75% larger than 2023 because
    Galicia had coded scrub as PR before it introduced MT, and that only showed
    up by comparing finished editions. Comparing neighbours catches it in
    seconds instead of after a whole backfill.

    This warns rather than fails, because genuine changes of the same size do
    happen (nl 2023 nearly doubled on a real BRP delineation change). A dataset
    that legitimately jumps sets row_count_tolerance in datasets.yaml.
    In a parts collection each part is its own series.
    """
    label = f"{dataset_id}/{part_id}" if part_id else dataset_id
    counts: list[tuple[str, int]] = []
    for year in years:
        parquet = staging_year_dir(dataset_id, year) / f"{file_stem(part_id or dataset_id, year)}.parquet"
        if parquet.exists():
            counts.append((year, parquet_row_count(parquet)))

    warnings = []
    for (prev_year, prev_rows), (year, rows) in zip(counts, counts[1:]):
        if prev_rows == 0:
            continue
        change = (rows - prev_rows) / prev_rows
        if abs(change) > tolerance:
            warnings.append(
                f"{label} {year}: {rows:,} rows vs {prev_rows:,} in {prev_year} "
                f"({change:+.0%}, tolerance +/-{tolerance:.0%})"
            )
    return warnings


@functools.cache
def fiboa_cli_source() -> dict:
    """The git commit of the fiboa-cli in use ({} for a release); see tools/fiboa_cli_source.py."""
    cmd = [*FIBOA_PYTHON, str(ROOT / "tools" / "fiboa_cli_source.py")]
    print("$ " + shlex.join(cmd), flush=True)
    return json.loads(subprocess.run(cmd, check=True, cwd=ROOT, capture_output=True, text=True).stdout)


def software_version(version: str, source: dict) -> str:
    """fiboa-cli's version, with the commit after it when the build is not a release.

    ``0.30.0+g13b563f0a1b2`` (a PEP 440 local version, as setuptools-scm writes
    them), ``.dirty`` added when the checkout has uncommitted changes. A clean
    checkout of the release's tag, and a version that already names its commit,
    stay as they are. A copy installed from a local directory, whose commit is
    not known, becomes ``0.30.0+local``.
    """
    if "+" in version:
        return version
    if source.get("local"):
        return f"{version}+local"
    commit = source.get("commit")
    if not commit:
        return version
    if not source.get("dirty") and {version, f"v{version}"} & set(source.get("tags", [])):
        return version
    return f"{version}+g{commit[:12]}" + (".dirty" if source.get("dirty") else "")


def converter_meta(converter_id: str, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        run([*FIBOA_PYTHON, str(ROOT / "tools" / "converter_meta.py"), converter_id], stdout=f)


def row_count_tolerance(ds: Dataset) -> float:
    return ds.row_count_tolerance if ds.row_count_tolerance is not None else DEFAULT_ROW_COUNT_TOLERANCE


def prepare(ds: Dataset, only_year: str | None, skip_convert: bool) -> list[str]:
    """Staging, row-count check and converter metadata; returns the row-count warnings."""
    if ds.is_parts:
        if not skip_convert:
            stage_parts(ds, only_year)
        for part_id in ds.parts:
            converter_meta(part_id, staging_converter_meta(ds.id, part_id))
        if not skip_convert:
            stage_parts_pmtiles(ds)
        editions = ds.editions()
        return [
            jump
            for part_id in ds.parts
            for jump in check_row_counts(
                ds.id, [y for p, y in editions if p == part_id], row_count_tolerance(ds), part_id
            )
        ]
    if not skip_convert:
        for year in [only_year] if only_year else ds.years:
            stage(
                ds.id,
                year,
                ds.has_variants,
                latest=(year == ds.years[-1]),
                converter_id=ds.converter(year),
                split_years=ds.years if ds.split_by_year else None,
                command=ds.command(year),
                hcat_names=ds.hcat_names,
            )
        if ds.split_by_year and not only_year:
            split_source_path(ds.id).unlink(missing_ok=True)
    # compare against the whole series, not just the years built now: a
    # single rebuilt edition is only suspicious next to its neighbours
    jumps = check_row_counts(ds.id, ds.years, row_count_tolerance(ds))
    converter_meta(ds.command(), staging_converter_meta(ds.id))
    for part_id in ds.backfill:
        converter_meta(part_id, staging_converter_meta(ds.id, part_id))
    return jumps


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("datasets", nargs="*", help="dataset ids from datasets.yaml")
    parser.add_argument("--all", action="store_true", help="build every dataset in the manifest")
    parser.add_argument("--year", help="build only this edition")
    parser.add_argument("--skip-convert", action="store_true", help="skip the staging step (staging must exist)")
    parser.add_argument("--skip-thumbnail", action="store_true", help="do not render a thumbnail")
    parser.add_argument("--upload", action="store_true", help="upload the data files afterwards (dry run without --confirm)")
    parser.add_argument("--confirm", action="store_true", help="with --upload: actually upload")
    parser.add_argument("--strict-row-counts", action="store_true", help="treat a row-count jump as a failure")
    args = parser.parse_args()

    manifest = Manifest.load()
    ids = list(manifest.datasets) if args.all else args.datasets
    if not ids:
        parser.error("name a dataset or pass --all")

    failures = []
    row_count_warnings = []
    for dataset_id in ids:
        ds = manifest.datasets.get(dataset_id)
        if ds is None:
            sys.exit(f"{dataset_id} is not in datasets.yaml")
        try:
            jumps = prepare(ds, args.year, args.skip_convert)
            for msg in jumps:
                print(f"row-count jump: {msg}", file=sys.stderr)
            row_count_warnings += jumps
            if jumps and args.strict_row_counts:
                raise SystemExit(f"{dataset_id}: row-count jump with --strict-row-counts")
            run([sys.executable, str(ROOT / "tools" / "catalogize.py"), dataset_id])
            if not args.skip_thumbnail:
                try:
                    cmd = [sys.executable, str(ROOT / "tools" / "thumbnail.py"), dataset_id]
                    if "zoom" in ds.thumbnail:
                        cmd += ["--zoom", str(ds.thumbnail["zoom"])]
                    if "center" in ds.thumbnail:
                        cmd += ["--center", ",".join(str(v) for v in ds.thumbnail["center"])]
                    if "rank" in ds.thumbnail:
                        cmd += ["--rank", str(ds.thumbnail["rank"])]
                    run(cmd)
                    run([sys.executable, str(ROOT / "tools" / "catalogize.py"), dataset_id])
                except subprocess.CalledProcessError:
                    print(f"warning: thumbnail for {dataset_id} not rendered (is chiitiler running?)", file=sys.stderr)
            if args.upload:
                cmd = [sys.executable, str(ROOT / "tools" / "upload_data.py"), dataset_id]
                if args.confirm:
                    cmd.append("--confirm")
                run(cmd)
        except subprocess.CalledProcessError as exc:
            print(f"FAILED {dataset_id}: {exc}", file=sys.stderr)
            failures.append(dataset_id)
            continue

    if row_count_warnings:
        print("\nrow-count jumps to check (set row_count_tolerance in datasets.yaml if real):", file=sys.stderr)
        for msg in row_count_warnings:
            print(f"  {msg}", file=sys.stderr)
    if failures:
        print("\nfailed: " + ", ".join(failures), file=sys.stderr)
        return 1
    print("\nall done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
