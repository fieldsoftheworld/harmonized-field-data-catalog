#!/usr/bin/env python3
"""Every staged edition has ``collection`` and ``determination:datetime`` as columns.

Checks build.keep_collection_columns() on tiny files (no fiboa-cli):

- ``collection`` is added as a column of the collection id from the metadata;
- a single determination date in the collection metadata becomes a column of
  fiboa-cli's type and leaves the metadata;
- a file that has both columns is not rewritten;
- other single values stay in the collection metadata;
- the geo metadata, compression (at vecorel-cli's zstd level) and row groups are kept;
- dates in the metadata in other ISO spellings are read, and a non-string fails;
- metadata without a collection id fails instead of guessing.

Run: python tests/test_keep_columns.py
"""
import importlib.util
import json
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

if not all(importlib.util.find_spec(m) for m in ("pyarrow", "yaml")):
    print("SKIP: pyarrow/yaml not installed; run in the pixi environment")
    raise SystemExit(0)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import pyarrow as pa  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402

import build  # noqa: E402

errors: list[str] = []
GEO = {"version": "1.1.0", "primary_column": "geometry", "columns": {"geometry": {"encoding": "WKB", "bbox": [0, 0, 1, 1]}}}
SCHEMAS = {"x": ["https://fiboa.org/specification/v0.3.0/schema.yaml"]}


def check(ok: bool, what: str) -> None:
    if not ok:
        errors.append(what)


def write(path: Path, collection: dict, columns: dict | None = None) -> Path:
    """Four rows in two row groups, with fiboa-like schema metadata."""
    data = {"id": ["a", "b", "c", "d"], "geometry": [b"\x00"] * 4, **(columns or {})}
    meta = {b"geo": json.dumps(GEO).encode(), b"collection": json.dumps(collection).encode()}
    pq.write_table(pa.table(data).replace_schema_metadata(meta), path, compression="zstd", row_group_size=2)
    return path


def collection_of(path: Path) -> dict:
    return json.loads(pq.read_schema(path).metadata[b"collection"])


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)

    # one determination date and the collection id only in the metadata, as vecorel-cli writes it
    meta = {"schemas": SCHEMAS, "collection": "x", "determination:datetime": "2025-01-01T00:00:00Z", "crop:code_list": "https://example.org/c.csv"}
    one_date = write(tmp / "one_date.parquet", meta)
    check(build.keep_collection_columns(one_date), "a file without the columns is rewritten")
    table = pq.read_table(one_date)
    check(table["collection"].to_pylist() == ["x"] * 4, f"collection column of the id, got {table['collection'].to_pylist()}")
    field = table.schema.field("collection")
    check(field.type == pa.string() and not field.nullable, "collection is a non-nullable string column, as fiboa validate requires")
    dates = table["determination:datetime"]
    check(dates.type == pa.timestamp("ms", tz="UTC"), f"determination:datetime as fiboa writes it, got {dates.type}")
    check(dates.to_pylist() == [datetime(2025, 1, 1, tzinfo=timezone.utc)] * 4, f"the date in every row, got {dates.to_pylist()}")
    got = collection_of(one_date)
    check("determination:datetime" not in got, "the date leaves the collection metadata")
    check(got.get("crop:code_list") == meta["crop:code_list"], "other single values stay in the collection metadata")
    check(got.get("collection") == "x" and got.get("schemas") == SCHEMAS, "collection id and schemas stay in the metadata")
    check(json.loads(pq.read_schema(one_date).metadata[b"geo"]) == GEO, "geo metadata kept")
    md = pq.ParquetFile(one_date).metadata
    check(md.num_row_groups == 2 and md.row_group(0).column(0).compression == "ZSTD", "row groups and compression kept")
    check(table["id"].to_pylist() == ["a", "b", "c", "d"], "rows kept in order")
    check(not list(tmp.glob("*.partial")), "no partial file left behind")
    check(not build.keep_collection_columns(one_date), "a second pass changes nothing")

    # both columns already there (dates that differ per row): left as it is
    both = write(tmp / "both.parquet", {"schemas": SCHEMAS, "collection": "x"}, {
        "collection": ["x"] * 4,
        "determination:datetime": pa.array([datetime(2024, m, 1, tzinfo=timezone.utc) for m in (1, 2, 3, 4)], pa.timestamp("ms", tz="UTC")),
    })
    before = both.read_bytes()
    check(not build.keep_collection_columns(both), "a file with both columns is not rewritten")
    check(both.read_bytes() == before, "a file with both columns is byte for byte the same")

    # no determination date anywhere: only collection is added, no empty date column
    undated = write(tmp / "undated.parquet", {"schemas": SCHEMAS, "collection": "x"})
    build.keep_collection_columns(undated)
    names = pq.read_schema(undated).names
    check("collection" in names and "determination:datetime" not in names, f"only collection added, got {names}")

    # an older layout: the id only as the key of schemas
    keyed = write(tmp / "keyed.parquet", {"schemas": {"part_a": SCHEMAS["x"]}})
    build.keep_collection_columns(keyed)
    check(set(pq.read_table(keyed)["collection"].to_pylist()) == {"part_a"}, "collection id from the only schemas key")

    # the date as vecorel-cli or another writer may spell it
    for value in ("2025-01-01T00:00:00Z", "2025-01-01T00:00:00+00:00", "2025-01-01T01:00:00+01:00", "2025-01-01"):
        got = build.parse_determination(value).as_py()
        check(got == datetime(2025, 1, 1, tzinfo=timezone.utc), f"{value!r} read as {got}")
    for bad in (2025, ["2025-01-01"]):
        try:
            build.parse_determination(bad)
            errors.append(f"a determination date that is not a string must fail: {bad!r}")
        except SystemExit:
            pass
    check(build.compression_level("zstd") == 15 and build.compression_level("snappy") is None, "zstd at vecorel-cli's level")

    for bad in ({"schemas": {"a": [], "b": []}}, {}):
        path = write(tmp / "bad.parquet", bad)
        try:
            build.keep_collection_columns(path)
            errors.append(f"metadata without a collection id must fail: {bad}")
        except SystemExit:
            pass

for e in errors:
    print(f"error  {e}")
if errors:
    raise SystemExit(1)
print("OK: every edition has collection and determination:datetime as columns")
