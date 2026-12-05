#!/usr/bin/env python3
"""The collection text and dates describe every edition, not only the newest.

Stages a three-edition ``xx`` in a temp tree without fiboa-cli (tests/fixtures.py
writes what build.py would leave), where the editions differ the way real ones
do (pt, #67): an older edition rebuilt after the newest, a CRS that changed
between editions, PMTiles for the newest edition only, and a converter version
that changed. Then checks:

- `updated` is the newest change to any edition;
- the collection description, README, AGENTS.md and llms.txt name each
  edition's CRS, and a single CRS is still named as one;
- an item promises PMTiles only when its edition has them;
- the README names every software version and, in the provenance, which
  edition each converted.

Needs duckdb with the spatial extension, so it SKIPs where that is missing.

Run: python tests/test_editions.py
"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

if not all(importlib.util.find_spec(m) for m in ("duckdb", "requests")):
    print("SKIP: duckdb/requests not installed; run in the pixi environment")
    raise SystemExit(0)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fixtures import converter_meta, point_tooling_at, write_parquet, write_staged_stac  # noqa: E402

import catalogize  # noqa: E402
import common  # noqa: E402
from common import PMTILES_TYPE, Manifest, file_facts, read_json, write_json  # noqa: E402

errors: list[str] = []


def check(ok: bool, what: str) -> None:
    if not ok:
        errors.append(what)


YEARS = ["2021", "2022", "2023"]
REBUILT = 1893456000  # 2030-01-01, the 2021 edition rebuilt after the others


def stage(tmp: Path, crs: dict[str, str], software: dict[str, dict]) -> None:
    """Stage the editions of ``xx`` as build.py would, the newest with PMTiles."""
    staging = tmp / "staging" / "xx"
    if staging.exists():
        shutil.rmtree(staging)
    provider = {"name": "Xx agency", "roles": ["producer", "licensor"], "url": "https://example.org/xx"}
    for i, year in enumerate(YEARS):
        ydir = staging / f"year={year}"
        parquet = write_parquet(ydir / f"xx-{year}.parquet", 5.0, [int(year)] * (3 + i))
        stac_file = ydir / "collection.json"
        write_staged_stac(stac_file, "xx", parquet, "CC-BY-4.0", provider)
        stac = read_json(stac_file)
        stac["assets"]["data"]["processing:software"] = software[year]
        if year == YEARS[-1]:
            pmtiles = ydir / f"xx-{year}.pmtiles"
            pmtiles.write_bytes(b"PMTiles" + bytes(120))
            stac["assets"]["visual"] = {"href": f"./{pmtiles.name}", "type": PMTILES_TYPE, "roles": ["visual"], **file_facts(pmtiles)}
        write_json(stac_file, stac)
    write_json(staging / "converter.json", converter_meta("xx", "Xx", "Xx agency <https://example.org/xx>", "Xx agency", "CC-BY-4.0"))
    os.utime(staging / "year=2021" / "xx-2021.parquet", (REBUILT, REBUILT))
    # the CRS is read from the files; the fixture writes lon/lat only
    catalogize.parquet_crs = lambda path: crs[path.parent.name.removeprefix("year=")]


def run(tmp: Path, manifest: Manifest) -> tuple[dict, dict, str, str, str]:
    catalogize.catalogize("xx", manifest)
    cdir = tmp / "catalog" / "xx"
    items = {p.parent.name: json.loads(p.read_text()) for p in cdir.glob("year=*/*.json")}
    docs = [(cdir / name).read_text() for name in ("README.md", "AGENTS.md", "llms.txt")]
    return json.loads((cdir / "collection.json").read_text()), items, *docs


tmp = Path(tempfile.mkdtemp())
try:
    point_tooling_at(tmp, catalogize)
    real = common.Manifest.load()
    manifest_path = tmp / "datasets.yaml"
    manifest_path.write_text(json.dumps({
        "catalog": real.catalog,
        "host": real.host,
        "datasets": {"xx": {"years": YEARS, "boundaries": "declared", "keywords": ["Xx"]}},
    }))
    manifest = Manifest.load(manifest_path)
    catalogize.survey_text = lambda dataset_id: (None, None)
    (tmp / "catalog" / "xx").mkdir(parents=True)
    (tmp / "catalog" / "xx" / "thumbnail.jpg").write_bytes(b"\xff\xd8\xff\xd9")

    # -- editions that differ
    old, new = {"fiboa-cli": "0.29.0", "vecorel-cli": "0.4.0"}, {"fiboa-cli": "0.30.0", "vecorel-cli": "0.4.1"}
    crs = {"2021": "EPSG:4326", "2022": "EPSG:4326", "2023": "EPSG:3763"}
    stage(tmp, crs, {"2021": new, "2022": old, "2023": new})
    coll, items, readme, agents, llms = run(tmp, manifest)

    check(coll["updated"] == "2030-01-01T00:00:00Z", f"updated is not the newest change to any edition: {coll['updated']}")

    per_edition = "EPSG:4326 in 2021 and 2022, EPSG:3763 in 2023"
    check(f"Geometries are kept in the source CRS: {per_edition}." in coll["description"], "the collection description does not name every edition's CRS")
    check(f"- **Coordinate reference system:** {per_edition} (as published" in readme, "the README does not name every edition's CRS")
    check(f"- **The CRS differs between editions:** {per_edition}." in agents, "AGENTS.md does not name every edition's CRS")
    check("CRS is EPSG:3763" not in agents, "AGENTS.md still states one CRS")
    check("always_xy := true" in agents.split("## Quirks")[1].split("\n- **`metrics:area`")[0], "the CRS quirk does not say to pass always_xy to ST_Transform")
    check(f"- CRS {per_edition};" in llms, "llms.txt does not name every edition's CRS")
    check(coll.get("summaries", {}).get("proj:code") == ["EPSG:3763", "EPSG:4326"], f"summaries: {coll.get('summaries')}")

    for year in ("2021", "2022"):
        description = items[f"year={year}"]["properties"]["description"]
        check("PMTiles" not in description, f"the {year} item promises PMTiles it does not have: {description}")
        check("visual" not in items[f"year={year}"]["assets"], f"the {year} item has a visual asset")
    check("fields) and its PMTiles." in items["year=2023"]["properties"]["description"], "the 2023 item does not mention its PMTiles")

    check("- **Converted with:** fiboa-cli 0.30.0 and 0.29.0, vecorel-cli 0.4.1 and 0.4.0 (" in readme, "the README does not name every software version")
    check("- 2022: converted " in readme and " with fiboa-cli 0.29.0, vecorel-cli 0.4.0 from " in readme, "the provenance does not say which software converted the 2022 edition")
    check(" with fiboa-cli 0.30.0, vecorel-cli 0.4.1 from " in readme, "the provenance does not say which software converted the newest editions")

    # -- editions that agree: one CRS, one version, as before
    stage(tmp, {y: "EPSG:3763" for y in YEARS}, {y: new for y in YEARS})
    coll, items, readme, agents, llms = run(tmp, manifest)
    check("Geometries are kept in the source CRS (EPSG:3763)." in coll["description"], "one CRS is not named as one")
    check("- **CRS is EPSG:3763, not WGS84.**" in agents, "AGENTS.md does not state the single CRS")
    check("ST_Transform(geometry, <source CRS>, <target CRS>, always_xy := true)" in agents, "the single-CRS quirk does not say to pass always_xy")
    check("- CRS EPSG:3763;" in llms, "llms.txt does not state the single CRS")
    check("- **Converted with:** fiboa-cli 0.30.0, vecorel-cli 0.4.1 (" in readme, "one software version is not named as one")
    edition_lines = [line for line in readme.splitlines() if line.startswith(tuple(f"- {y}: converted" for y in YEARS))]
    check(len(edition_lines) == 3 and not any(" with " in line for line in edition_lines), f"the provenance repeats a version every edition shares: {edition_lines}")

    # lon/lat is WGS84, and a file without a CRS is not "CRS is None"
    stage(tmp, {y: "EPSG:4326" for y in YEARS}, {y: new for y in YEARS})
    _, _, _, agents, _ = run(tmp, manifest)
    check("- **CRS is EPSG:4326 (lon/lat in degrees).**" in agents and "not WGS84" not in agents, "AGENTS.md calls EPSG:4326 not WGS84")
    check("always_xy := true" in agents.split("(lon/lat in degrees).**")[1].split("\n")[0], "the EPSG:4326 quirk does not say to pass always_xy")
    stage(tmp, {y: None for y in YEARS}, {y: new for y in YEARS})
    _, _, _, agents, _ = run(tmp, manifest)
    # parquet_crs gives None for a custom CRS too, so the text may not claim there is none
    check("CRS is None" not in agents and "- **The CRS has no EPSG or other authority code.**" in agents and "a custom CRS, or none at all" in agents, "AGENTS.md writes a CRS without a code as None, or as missing")

    # a parts collection names each part's editions, also those without a code
    def edition(part_id, year, crs):
        return SimpleNamespace(part_id=part_id, year=year, crs=crs)

    parts = [edition("ch_aa", "2026", "EPSG:2056"), edition("ch_bb", "2024", "EPSG:4326"), edition("ch_bb", "2025", None)]
    quirk = catalogize.crs_quirk(parts)
    check(quirk.startswith("- **The CRS differs between editions:** EPSG:2056 in ch_aa 2026, EPSG:4326 in ch_bb 2024, a CRS without an authority code in ch_bb 2025."), f"parts CRS quirk: {quirk}")
    check(catalogize.crs_quirk(parts[:1]).startswith("- **CRS is EPSG:2056, not WGS84.**"), "one part's CRS")
finally:
    if not os.environ.get("KEEP_TMP"):
        shutil.rmtree(tmp, ignore_errors=True)
    else:
        print(f"kept {tmp}")

if errors:
    print("\n".join(f"error  {e}" for e in errors))
    raise SystemExit(1)
print("OK: the collection text and dates describe every edition")
