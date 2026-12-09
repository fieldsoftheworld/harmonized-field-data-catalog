#!/usr/bin/env python3
"""build.make_pmtiles() replaces a stale tileset.

stage() tiles the newest edition again when its parquet is newer than the tiles
(e.g. after keep_collection_columns() or fix_hcat_names()), but tippecanoe exits
with "already exists" when the output file is there. Checked with stand-ins for
tippecanoe and ogr2ogr that behave that way (no GDAL or tippecanoe needed).

Run: python tests/test_pmtiles_retile.py
"""
import importlib.util
import sys
import tempfile
from pathlib import Path

if not all(importlib.util.find_spec(m) for m in ("pyarrow", "yaml")):
    print("SKIP: pyarrow/yaml not installed; run in the pixi environment")
    raise SystemExit(0)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import build  # noqa: E402

errors: list[str] = []


class FakeTippecanoe:
    """Refuses an existing output file, as tippecanoe does; otherwise writes it."""

    def __init__(self, cmd, stdin=None):
        self.output = Path(cmd[cmd.index("-o") + 1])
        self.stdin = open("/dev/null", "wb")
        self.returncode = 1 if self.output.exists() else 0

    def wait(self):
        if self.returncode == 0:
            self.output.write_bytes(b"new tiles")
        return self.returncode


class FakeRun:
    returncode = 0


build.subprocess.Popen = FakeTippecanoe
build.subprocess.run = lambda cmd, stdout=None: FakeRun()

with tempfile.TemporaryDirectory() as tmp:
    pmtiles = Path(tmp) / "x-2026.pmtiles"
    pmtiles.write_bytes(b"stale tiles")
    try:
        build.make_pmtiles(Path(tmp) / "x-2026.parquet", pmtiles, "x")
    except Exception as exc:  # noqa: BLE001
        errors.append(f"a stale tileset makes tiling fail: {exc!r}")
    if not pmtiles.exists() or pmtiles.read_bytes() != b"new tiles":
        errors.append("the stale tileset is not replaced")

if errors:
    for e in errors:
        print(f"FAIL  {e}")
    raise SystemExit(1)
print("OK: a stale tileset is tiled again")
