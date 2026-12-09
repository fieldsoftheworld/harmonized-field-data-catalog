#!/usr/bin/env python3
"""``hcat_names`` in datasets.yaml corrects hcat:name in staged editions.

Checks build.fix_hcat_names() on tiny files (no fiboa-cli):

- hcat:name becomes the manifest's name in the rows with that hcat:code, and only there;
- the schema, its metadata, compression and row groups are kept;
- a file with nothing to change, or without HCAT columns, is not rewritten;
- the manifest reads cz's entry, with the code as a string.

Run: python tests/test_hcat_names.py
"""
import importlib.util
import json
import sys
import tempfile
from pathlib import Path

if not all(importlib.util.find_spec(m) for m in ("pyarrow", "yaml")):
    print("SKIP: pyarrow/yaml not installed; run in the pixi environment")
    raise SystemExit(0)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import pyarrow as pa  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402

import build  # noqa: E402
from common import Manifest  # noqa: E402

errors: list[str] = []
META = {b"geo": json.dumps({"version": "1.1.0", "primary_column": "geometry"}).encode(), b"collection": b'{"collection": "cz"}'}
PARSLY = {"3301061227": "parsly"}


def check(ok: bool, what: str) -> None:
    if not ok:
        errors.append(what)


def write(path: Path, columns: dict) -> Path:
    """Four rows in two row groups, hcat:code as uint32 like the cz editions."""
    data = {"id": ["a", "b", "c", "d"], **columns}
    table = pa.table(data)
    if "hcat:code" in data:
        table = table.set_column(table.schema.get_field_index("hcat:code"), "hcat:code", pa.array(data["hcat:code"], pa.uint32()))
    pq.write_table(table.replace_schema_metadata(META), path, compression="zstd", row_group_size=2)
    return path


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)

    f = write(tmp / "cz.parquet", {
        "hcat:code": [3301061227, 3301010300, None, 3301061227],
        "hcat:name": ["parsley", "rye", None, "parsley"],
        "hcat:name_en": ["Parsley", "Rye", None, "Petroselinum"],
    })
    check(build.fix_hcat_names(f, PARSLY) == 2, "two rows corrected")
    table = pq.read_table(f)
    check(table["hcat:name"].to_pylist() == ["parsly", "rye", None, "parsly"], f"only the parsley rows change, got {table['hcat:name'].to_pylist()}")
    check(table["hcat:name_en"].to_pylist() == ["Parsley", "Rye", None, "Petroselinum"], "hcat:name_en is kept")
    check(table.schema.field("hcat:code").type == pa.uint32(), "hcat:code keeps its type")
    check(pq.read_schema(f).metadata == META, "schema metadata kept")
    md = pq.ParquetFile(f).metadata
    check(md.num_row_groups == 2 and md.row_group(0).column(0).compression == "ZSTD", "row groups and compression kept")
    check(not list(tmp.glob("*.partial")), "no partial file left behind")

    mtime = f.stat().st_mtime_ns
    check(build.fix_hcat_names(f, PARSLY) == 0 and f.stat().st_mtime_ns == mtime, "a second pass does not rewrite the file")

    plain = write(tmp / "plain.parquet", {"crop:code": ["1", "2", "3", "4"]})
    mtime = plain.stat().st_mtime_ns
    check(build.fix_hcat_names(plain, PARSLY) == 0 and plain.stat().st_mtime_ns == mtime, "a file without HCAT columns is left alone")
    check(build.fix_hcat_names(f, {}) == 0, "no names, no change")

check(Manifest.load().datasets["cz"].hcat_names == PARSLY, "datasets.yaml gives cz's parsly as a string code")
check(Manifest.load().datasets["at"].hcat_names == {}, "other datasets have none")

if errors:
    for e in errors:
        print(f"FAIL  {e}")
    raise SystemExit(1)
print("OK: hcat_names corrects hcat:name by code and keeps everything else")
