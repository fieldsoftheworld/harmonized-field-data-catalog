#!/usr/bin/env python3
"""orphans.py lists what the catalog neither publishes nor links, and nothing it does.

No network, no AWS, no credentials: the catalog, manifest and listing are fakes.

Run: python3 tests/test_orphans.py
"""
import io
import json
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import orphans  # noqa: E402

errors: list[str] = []


def check(condition: bool, message: str) -> None:
    if not condition:
        errors.append(message)


CONFIG = {
    "write_prefix": "s3://a-bucket/a/prefix",
    "public_base": "https://data.example.org/a/prefix",
    "publish_dir": "catalog",
}
MANIFEST = SimpleNamespace(datasets={
    "lu": SimpleNamespace(id="lu", parts={}),
    "ch": SimpleNamespace(id="ch", parts={"ch_ag": None}),
})
EXPECTED = [
    "a/prefix/catalog.json",                     # published from catalog/
    "a/prefix/lu/collection.json",
    "a/prefix/lu/year=2025/lu-2025.json",
    "a/prefix/lu/year=2025/lu-2025.parquet",     # a relative href
    "a/prefix/lu/latest/lu.pmtiles",             # a relative href that climbs
    "a/prefix/lu/latest/lu.parquet",             # an absolute href under public_base
    "a/prefix/ch/latest/ch_ag.parquet",          # a part's newest edition, named without a link
]
STALE = [
    "a/prefix/lu/year=2024/lu-2024.pmtiles",     # tiles of an edition that is no longer the newest
    "a/prefix/ch/latest/ch_zz.parquet",          # a part that left the collection
]

with tempfile.TemporaryDirectory() as tmp:
    catalog = Path(tmp) / "catalog"
    (catalog / "lu/year=2025").mkdir(parents=True)
    (catalog / "catalog.json").write_text("{}")
    (catalog / "lu/collection.json").write_text(json.dumps({
        "assets": {"data": {"href": "https://data.example.org/a/prefix/lu/latest/lu.parquet"}},
        "links": [{"rel": "license", "href": "https://example.org/elsewhere/lu-2024.pmtiles"}],
    }))
    (catalog / "lu/year=2025/lu-2025.json").write_text(json.dumps({
        "assets": {"data": {"href": "./lu-2025.parquet"}, "visual": {"href": "../latest/lu.pmtiles"}},
    }))

    expected = orphans.expected_keys(CONFIG, MANIFEST, Path(tmp))
    for key in EXPECTED:
        check(key in expected, f"expected: {key}")
    for key in STALE:
        check(key not in expected, f"not expected: {key}")

    index = {key: (1_000_000, '"x"') for key in EXPECTED + STALE}
    saved = (orphans.load_config, orphans.remote_index, orphans.Manifest, orphans.expected_keys)
    orphans.load_config = lambda *a, **k: CONFIG
    orphans.Manifest = SimpleNamespace(load=lambda: MANIFEST)
    orphans.expected_keys = lambda config, manifest: expected
    try:
        orphans.remote_index = lambda *a, **k: index
        out = io.StringIO()
        with redirect_stdout(out):
            code = orphans.main()
        report = out.getvalue()
        check(code == 0, f"the listing exits 0, not {code}")
        check("9 object(s)" in report and "2 neither published nor linked" in report, f"counts:\n{report}")
        for key in STALE:
            check(key in report, f"listed: {key}")
        for key in EXPECTED:
            check(f"  {key}\n" not in report, f"not listed: {key}")

        orphans.remote_index = lambda *a, **k: {}
        with redirect_stdout(io.StringIO()):
            check(orphans.main() == 1, "an unreadable bucket is an error, not an empty list")
    finally:
        orphans.load_config, orphans.remote_index, orphans.Manifest, orphans.expected_keys = saved

if errors:
    print("\n".join(f"error  {e}" for e in errors))
    raise SystemExit(1)
print("OK: orphans lists the objects the catalog neither publishes nor links")
