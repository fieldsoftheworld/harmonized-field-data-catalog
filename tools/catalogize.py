#!/usr/bin/env python3
"""Generate the published metadata for one dataset (or the catalog root).

Input is what ``build.py`` staged in ``staging/<id>/year=<Y>/`` — the
GeoParquet, the PMTiles and a ``collection.json`` with relative links — plus
``staging/<id>/converter.json`` (``converter_meta.py``) and the manifest
``datasets.yaml``. Output is everything under ``catalog/<id>/``:

    collection.json          one collection per dataset, partitioned by year
    year=<Y>/<id>-<Y>.json   one item per year, beside its data files
    styles/*.json            MapLibre styles chosen from the data
    README.md, AGENTS.md, llms.txt

and, with ``--root``, the catalog root (``catalog.json``, README, AGENTS, llms).
A collection with ``parts`` in the manifest is written by ``catalogize_parts.py``.

Every sentence written here is either copied from the converter / the fiboa
data survey / the specification (attested), or measured from the files
(derived, with the query in AGENTS.md). Nothing is guessed.

    python tools/catalogize.py nl          # one dataset
    python tools/catalogize.py --root      # the catalog root from all collections
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import os
import re
import shutil
import sys
from pathlib import Path

import requests
import yaml

from common import (
    BOUNDARIES,
    CATALOG_DIR,
    FILE_EXTENSION,
    PARQUET_TYPE,
    PARTITION_EXTENSION,
    PARTITION_KEY,
    PMTILES_TYPE,
    PORTOLAN_EXTENSION,
    PROCESSING_EXTENSION,
    PROJECTION_EXTENSION,
    ROOT,
    ROOT_TILES,
    ROOT_TILES_FACTS,
    ROOT_TILES_LAYER,
    STAGING_DIR,
    STORAGE_EXTENSION,
    STYLE_TYPE,
    TABLE_EXTENSION,
    TOOLS_DIR,
    WEB_MAP_LINKS_EXTENSION,
    Dataset,
    Manifest,
    catalog_year_dir,
    storage_schemes,
    column_stats,
    duckdb_connect,
    duckdb_s3_setup,
    glob_base,
    file_stem,
    fmt_bytes,
    fmt_int,
    hcat_crops,
    hcat_unmapped,
    parquet_collection_properties,
    parquet_crs,
    parse_link_str,
    partition_dir,
    publish_config,
    quote,
    read_json,
    staging_converter_meta,
    staging_part_stac,
    staging_year_dir,
    write_json,
    write_text,
)
from styles import field_size_style, hcat_style, outline_style, write_style

FIELD_DESCRIPTIONS = yaml.safe_load((TOOLS_DIR / "field_descriptions.yaml").read_text())
DATA_SURVEY_RAW = "https://raw.githubusercontent.com/fiboa/data-survey/main/data/{base}.md"
DATA_SURVEY_PAGE = "https://github.com/fiboa/data-survey/blob/main/data/{base}.md"
FIBOA_CLI_REPO = "https://github.com/fiboa/cli"
FIBOA_SPEC = "https://github.com/fiboa/specification"
CACHE_DIR = ROOT / "cache" / "data-survey"


# --- inputs -----------------------------------------------------------------------


class YearInput:
    def __init__(self, dataset_id: str, year: str, part_id: str | None = None):
        self.year = year
        self.part_id = part_id
        self.dir = staging_year_dir(dataset_id, year)
        self.stac_path = staging_part_stac(dataset_id, part_id, year) if part_id else self.dir / "collection.json"
        if not self.stac_path.exists():
            sys.exit(f"missing {self.stac_path}: run `tools/build.py {dataset_id} --year {year}` first")
        self.stac = read_json(self.stac_path)
        self.data_asset = self.stac["assets"]["data"]
        self.visual_asset = self.stac["assets"].get("visual")
        # staged files are named <id>[-<variant>]; take the names the record holds
        self.parquet = self.dir / Path(self.data_asset["href"]).name
        self.pmtiles = self.dir / Path(self.visual_asset["href"]).name if self.visual_asset else None
        if not self.parquet.exists():
            sys.exit(f"missing {self.parquet}")
        self._check_sizes()
        self.row_count = self.data_asset.get("table:row_count")
        self.bbox = self.stac["extent"]["spatial"]["bbox"][0]
        self.interval = self.stac["extent"]["temporal"]["interval"][0]
        self.crs = parquet_crs(self.parquet)
        self.collection_props = parquet_collection_properties(self.parquet)


    def _check_sizes(self):
        """Refuse to describe a file with a size staging recorded earlier.

        file:size and file:checksum are derived facts, but they are copied from
        the staging collection.json rather than measured here. Anything that
        rewrites a parquet after that file is written — the Hilbert re-sort, the
        bbox covering fix — leaves the record behind, and every catalogize since
        repeats it. jp's four editions were published 300 bytes larger than the
        metadata said for a week that way, which only the live byte check saw.
        """
        for role, path in (("data", self.parquet), ("visual", self.pmtiles)):
            asset = self.data_asset if role == "data" else self.visual_asset
            if asset is None or path is None or not path.exists():
                continue
            actual, recorded = path.stat().st_size, asset.get("file:size")
            if recorded is not None and actual != recorded:
                sys.exit(
                    f"{path}: {actual} bytes, but {self.stac_path} records {recorded}. "
                    "The file changed after it was published; re-run `tools/build.py` "
                    "for this edition so the record matches what it describes."
                )


def load_converter_meta(dataset_id: str, part_id: str | None = None) -> dict:
    path = staging_converter_meta(dataset_id, part_id)
    if not path.exists():
        sys.exit(f"missing {path}: run tools/build.py (it calls converter_meta.py)")
    return read_json(path)


def survey_text(dataset_id: str) -> tuple[str | None, str | None]:
    """(survey page URL, markdown) of the dataset's fiboa/data-survey entry. Cached under cache/."""
    base = dataset_id.replace("_", "-").upper()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cached = CACHE_DIR / f"{base}.md"
    text = None
    if cached.exists():
        text = cached.read_text(encoding="utf-8")
    else:
        try:
            r = requests.get(DATA_SURVEY_RAW.format(base=base), timeout=30)
            if r.ok:
                text = r.text
                cached.write_text(text, encoding="utf-8")
        except requests.RequestException:
            text = None
    if text is None:
        return None, None
    return DATA_SURVEY_PAGE.format(base=base), text


def survey_overview(text: str, survey_url: str) -> str | None:
    """The survey's ``## Overview`` section as one paragraph per blank line, links made absolute."""
    m = re.search(r"^## Overview\s*\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    if not m:
        return None
    paragraphs = [" ".join(p.split()) for p in m.group(1).strip().split("\n\n") if p.strip()]
    base = survey_url.rsplit("/", 1)[0]
    return re.sub(r"\]\((?!https?://)([^)]+\.md)\)", rf"]({base}/\1)", "\n\n".join(paragraphs))


def data_survey(dataset_id: str) -> tuple[str | None, dict[str, str]]:
    """(survey page URL, {source column: description}) from fiboa/data-survey.

    The survey's property tables describe the *source* columns; they are mapped
    to fiboa names through the converter's ``columns``.
    """
    url, text = survey_text(dataset_id)
    if text is None:
        return None, {}
    return url, survey_properties(text)


def survey_properties(text: str) -> dict[str, str]:
    props: dict[str, str] = {}
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 4 and cells[0] and not cells[0].startswith("-") and cells[0] != "Property":
            name = cells[0].strip("`")
            desc = cells[-1]
            if desc and name not in props:
                props[name] = desc
    return props


def hcat_table(meta: dict) -> str:
    """` (`<csv>`)` naming the converter's HCAT mapping table, or "" when it doesn't name one.

    fiboa-cli calls it ``hcat_mapping_csv``; converter metadata written before it was recorded
    has only the older ``ec_mapping_csv``.
    """
    csv = meta.get("hcat_mapping_csv") or meta.get("ec_mapping_csv")
    return f" (`{csv}`)" if csv else ""


def reverse_columns(meta: dict) -> dict[str, str]:
    """fiboa column -> source column, from the converter's ``columns`` (whose
    values may be a list when one source column feeds several properties)."""
    out: dict[str, str] = {}
    for src, dst in (meta.get("columns") or {}).items():
        for name in (dst if isinstance(dst, (list, tuple)) else [dst]):
            out[name] = src
    return out


def describe_columns(table_columns: list[dict], meta: dict, survey_props: dict[str, str]) -> list[dict]:
    """table:columns with a description for every column we can attest."""
    spec = FIELD_DESCRIPTIONS["columns"]
    sources = FIELD_DESCRIPTIONS["sources"]
    reverse = reverse_columns(meta)
    out = []
    for col in table_columns:
        name = col["name"]
        entry = dict(col)
        if name in spec:
            src = sources[spec[name]["source"]]
            entry["description"] = f"{spec[name]['description']} ([spec]({src}))"
        else:
            source_name = reverse.get(name, name)
            desc = survey_props.get(source_name) or survey_props.get(name)
            if desc:
                entry["description"] = (
                    f"{desc} (source column `{source_name}`, per the fiboa data survey)"
                    if source_name != name
                    else f"{desc} (per the fiboa data survey)"
                )
            else:
                entry["description"] = (
                    f"Carried over from the source column `{source_name}`; the publisher documents no meaning for it."
                    if source_name != name
                    else "Source-specific column; the publisher documents no meaning for it."
                )
        out.append(entry)
    return out


# --- builders -----------------------------------------------------------------------


def bbox_union(boxes: list[list[float]]) -> list[float]:
    return [
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    ]


def bbox_polygon(b: list[float]) -> dict:
    return {
        "type": "Polygon",
        "coordinates": [[[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]], [b[0], b[1]]]],
    }


def year_interval(year: str, interval: list) -> tuple[str, str]:
    """Item interval: the data's own determination range when present, else the year."""
    start, end = interval if interval else (None, None)
    if start and end:
        return start, end
    return f"{year}-01-01T00:00:00Z", f"{year}-12-31T23:59:59Z"


def iso_mtime(path: Path) -> str:
    return dt.datetime.fromtimestamp(path.stat().st_mtime, dt.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def newest_mtime(years: list[YearInput]) -> str:
    """When any edition's file last changed: rebuilding an older edition updates the collection too."""
    return max(iso_mtime(y.parquet) for y in years)


NO_CRS_CODE = "a CRS without an authority code"
TRANSFORM = "`ST_Transform(geometry, <source CRS>, <target CRS>, always_xy := true)` (without `always_xy`, DuckDB reads EPSG:4326 as lat/lon)"


def edition_label(y: YearInput) -> str:
    """How the CRS text names an edition: its year, and in a parts collection its converter."""
    return f"{y.part_id} {y.year}" if y.part_id else y.year


def crs_groups(years: list[YearInput]) -> dict[str | None, list[str]]:
    """{CRS: the editions in it}, in the order the CRSs first appear."""
    groups: dict[str | None, list[str]] = {}
    for y in years:
        groups.setdefault(y.crs, []).append(edition_label(y))
    return groups


def and_list(values: list[str]) -> str:
    return values[0] if len(values) == 1 else ", ".join(values[:-1]) + " and " + values[-1]


def crs_text(years: list[YearInput]) -> str:
    """The CRS of the editions: one code when they share it, else each code with its editions.

    None is what parquet_crs reports for a CRS the GeoParquet metadata gives
    without an authority code (a custom PROJJSON) or not at all."""
    groups = crs_groups(years)
    if len(groups) == 1:
        return next(iter(groups)) or NO_CRS_CODE
    return ", ".join(f"{crs or NO_CRS_CODE} in {and_list(ys)}" for crs, ys in groups.items())


def crs_in_parentheses(years: list[YearInput]) -> str:
    """' (EPSG:3035)' for one CRS, ': EPSG:4326 in 2021, EPSG:3763 in 2023' for several."""
    return f" ({crs_text(years)})" if len(crs_groups(years)) == 1 else f": {crs_text(years)}"


def crs_quirk(years: list[YearInput]) -> str:
    """The AGENTS.md warning about the CRS, naming every edition's."""
    groups = crs_groups(years)
    if len(groups) > 1:
        wgs84 = "" if "EPSG:4326" in groups else ", none of them WGS84"
        return (
            f"- **The CRS differs between editions{wgs84}:** {crs_text(years)}. `ST_Area`/`ST_Distance` return units of "
            f"each edition's CRS; transform each to one CRS with {TRANSFORM} before combining editions in one geometry operation, or use `metrics:area`."
        )
    crs = next(iter(groups))
    if crs is None:
        return (
            "- **The CRS has no EPSG or other authority code.** The GeoParquet `geo` metadata gives none (a custom CRS, or none at all); "
            "read the CRS there before assuming units, or use `metrics:area`."
        )
    if crs == "EPSG:4326":
        return f"- **CRS is EPSG:4326 (lon/lat in degrees).** `ST_Area`/`ST_Distance` return square degrees and degrees; transform to a metric CRS with {TRANSFORM}, or use `metrics:area`."
    return f"- **CRS is {crs}, not WGS84.** `ST_Area`/`ST_Distance` return units of that CRS; transform with {TRANSFORM} if you need lon/lat, or use `metrics:area`."


def software_text(years: list[YearInput]) -> str:
    """The tools and versions that converted the editions, every version a tool had."""
    versions: dict[str, list[str]] = {}
    for y in years:
        for tool, version in y.data_asset.get("processing:software", {}).items():
            if version not in versions.setdefault(tool, []):
                versions[tool].append(version)
    return ", ".join(f"{tool} {' and '.join(vs)}" for tool, vs in versions.items()) or "fiboa-cli"


def link_data_file(src: Path, dst: Path) -> None:
    """Symlink a staged data file into catalog/ so local gates can resolve it.

    The symlink is gitignored (``*.parquet``/``*.pmtiles``); uploads come from
    staging/ through upload_data.py, never from catalog/.
    """
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_symlink() or dst.exists():
        dst.unlink()
    dst.symlink_to(os.path.relpath(src, dst.parent))


def copy_latest(src: Path, dst: Path) -> None:
    """The byte-identical ``latest/`` copy of an edition in staging/ (a hard link)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() or dst.is_symlink():
        dst.unlink()
    os.link(src, dst)


def union_columns(items: list[dict]) -> list[dict]:
    """Every column any edition carries, the newest edition's first.

    The collection's asset is the glob over all editions, so it describes their
    union: where an older edition carries a column the newest one collapsed into
    constant metadata, reading them together needs union_by_name.
    """
    out, seen = [], set()
    for item in reversed(items):
        for column in item["properties"]["table:columns"]:
            if column["name"] not in seen:
                seen.add(column["name"])
                out.append(column)
    return out


def build_items(ds: Dataset, meta: dict, years: list[YearInput], public_base: str, survey_props: dict[str, str], backfill: dict[str, dict] | None = None) -> list[dict]:
    items = []
    for y in years:
        tiles = " and its PMTiles" if y.visual_asset else ""
        description = (
            f"Field boundaries of the {y.year} edition of this dataset, one GeoParquet file "
            f"(`{y.parquet.name}`, {fmt_int(y.row_count)} fields){tiles}. "
            f"Partition `{PARTITION_KEY}={y.year}` of the collection's hive layout."
        )
        converter_id = ds.converter(y.year)
        if converter_id == ds.id:
            items.append(build_item(ds.id, file_stem(ds.id, y.year), meta, y, survey_props, description))
        else:
            items.append(backfill_item(ds, meta, (backfill or {})[converter_id], y, survey_props, description))
    return items


def backfill_item(ds: Dataset, meta: dict, part_meta: dict, y: YearInput, survey_props: dict[str, str], description: str) -> dict:
    """An edition another converter supplies: it carries that source's terms, as a part's item does."""
    # imported here: catalogize_parts builds on this module
    from catalogize_parts import converter_url, part_license, part_providers

    part_id = part_meta["cli_id"]
    description += (
        f" The dataset's own source has no {y.year} edition; this one is {part_meta['title']}, converted with "
        f"`{part_id}`. The terms are that source's own: see `license`, `attribution` and `providers` on this item."
    )
    notes = ds.backfill[part_id].notes
    if notes:
        description += f" {notes}"
    item = build_item(ds.id, file_stem(ds.id, y.year), meta, y, survey_props, description)
    props = item["properties"]
    props["license"], license_links = part_license(y)
    if part_meta.get("attribution"):
        props["attribution"] = part_meta["attribution"]
    props["providers"] = part_providers(y.stac, part_meta)
    item["links"] += [dict(link) for link in license_links]
    _, via = parse_link_str(part_meta.get("provider"))
    if via:
        item["links"].append({"rel": "via", "href": via, "type": "text/html", "title": "Original source (publisher page)"})
    item["links"].append({"rel": "related", "href": converter_url(part_id), "type": "text/html", "title": "Converter source code (fiboa-cli)"})
    return item


def backfill_text(ds: Dataset, backfill: dict[str, dict] | None) -> str:
    """Which editions other sources supply, and on what terms; '' when none do."""
    out = []
    for part_id, part in ds.backfill.items():
        part_meta = (backfill or {})[part_id]
        name, _ = parse_link_str(part_meta.get("provider"))
        years = ", ".join(part.years[:-1]) + " and " + part.years[-1] if len(part.years) > 1 else part.years[0]
        terms = part_meta.get("license") or "its own license"
        attribution = f"; attribution: {part_meta['attribution']}" if part_meta.get("attribution") else ""
        out.append(
            f"The {years} edition{'s' if len(part.years) > 1 else ''}, which the source above does not offer, "
            f"come{'' if len(part.years) > 1 else 's'} from {part_meta['title']} ({name or part_id}, converter `{part_id}`), "
            f"under {terms}{attribution}; {'their items carry' if len(part.years) > 1 else 'its item carries'} those terms."
        )
    return " ".join(out)


def build_item(collection_id: str, stem: str, meta: dict, y: YearInput, survey_props: dict[str, str], description: str) -> dict:
    # every edition describes its own file: a column that is constant in one
    # edition collapses into the collection metadata and is not a column there
    table_columns = describe_columns(y.data_asset.get("table:columns", []), meta, survey_props)
    start, end = year_interval(y.year, y.interval)
    parquet_name = y.parquet.name
    pmtiles_name = y.pmtiles.name if y.pmtiles else None
    item = {
        "type": "Feature",
        "stac_version": "1.1.0",
        "stac_extensions": [FILE_EXTENSION, TABLE_EXTENSION, PROJECTION_EXTENSION, PROCESSING_EXTENSION],
        "id": stem,
        "geometry": bbox_polygon(y.bbox),
        "bbox": y.bbox,
        "properties": {
            "title": f"{meta['short_name']} — {y.year}",
            "description": description,
            "datetime": None,
            "start_datetime": start,
            "end_datetime": end,
            PARTITION_KEY: int(y.year),
            "proj:code": y.crs,
            "table:columns": table_columns,
            "table:primary_geometry": "geometry",
            "table:row_count": y.row_count,
            "processing:software": y.data_asset.get("processing:software", {}),
        },
        "collection": collection_id,
        "assets": {
            "data": {
                "href": f"./{parquet_name}",
                "type": PARQUET_TYPE,
                "title": f"{meta['short_name']} {y.year} (GeoParquet)",
                "description": item_data_description(meta, y),
                "roles": ["data"],
                "file:size": y.data_asset["file:size"],
                "file:checksum": y.data_asset["file:checksum"],
                "proj:code": y.crs,
            },
        },
        "links": [
            {"rel": "root", "href": "../../catalog.json", "type": "application/json"},
            {"rel": "parent", "href": "../collection.json", "type": "application/json"},
            {"rel": "collection", "href": "../collection.json", "type": "application/json"},
        ],
    }
    if y.visual_asset:
        item["assets"]["visual"] = {
            "href": f"./{pmtiles_name}",
            "type": PMTILES_TYPE,
            "title": f"{meta['short_name']} {y.year} (PMTiles)",
            "description": item_visual_description(meta, y),
            "roles": ["visual"],
            "file:size": y.visual_asset["file:size"],
            "file:checksum": y.visual_asset["file:checksum"],
        }
    return item


def item_data_description(meta: dict, y: YearInput) -> str:
    """Description for an item's ``data`` asset (PORTO-CORE-088)."""
    return (
        f"GeoParquet file for the {y.year} edition of {meta['short_name']}, partition "
        f"`{PARTITION_KEY}={y.year}` of the collection. Converted with fiboa-cli into the fiboa schema."
    )


def item_visual_description(meta: dict, y: YearInput) -> str:
    """Description for an item's ``visual`` (PMTiles) asset (PORTO-CORE-088, PORTO-FMT-062)."""
    return f"PMTiles vector tiles of the {y.year} edition of {meta['short_name']}, generated from this item's `data` asset."


def license_fields(base: dict) -> tuple[str, list[dict]]:
    """(license, license links) — SPDX id, or 'other' with a link to the terms."""
    lic = base.get("license") or "other"
    links = [link for link in base.get("links", []) if link.get("rel") == "license"]
    for link in links:
        link.setdefault("type", "text/html")
    if lic != "other":
        if not re.match(r"^[A-Za-z0-9.+-]+$", lic):
            lic = "other"
        else:
            lic = lic.upper() if lic.lower().startswith(("cc", "dl-de")) else lic
    return lic, links


PROVENANCE = {
    "declared": "\n\nBoundaries are declared: they come from farmers' subsidy applications, or from the "
    "parcel register built on those declarations.",
    "mapped": "\n\nBoundaries are mapped: an authority delineated them from imagery or survey, with no "
    "farmer's declaration behind them.",
    "inferred": "\n\nBoundaries are inferred: a model derived them from satellite imagery, so they are an "
    "estimate of where fields are, not a record of what anyone declared or surveyed.",
}


def thumbnail_asset(ds: Dataset) -> dict | None:
    thumb = CATALOG_DIR / ds.id / "thumbnail.jpg"
    if not thumb.exists():
        return None
    digest = hashlib.sha256(thumb.read_bytes()).hexdigest()
    # Thumbnails rendered before ~2026-09 carry the Carto basemap; since then
    # it is opt-in (their keyless tiles gained a watermark), so a collection
    # that declares basemap: none in the manifest must not claim one here.
    basemap = ds.thumbnail.get("basemap", "carto")
    title = (
        "Preview of the collection's default style."
        if basemap in (None, "none")
        else "Preview of the default style over a light basemap. © OpenStreetMap contributors © CARTO."
    )
    description = (
        "Static JPEG image rendered from the collection's default style, with no basemap."
        if basemap in (None, "none")
        else "Static JPEG image rendered from the collection's default style over a light OpenStreetMap/CARTO basemap."
    )
    return {
        "href": "./thumbnail.jpg",
        "type": "image/jpeg",
        "title": title,
        "description": description,
        "roles": ["thumbnail"],
        "file:size": thumb.stat().st_size,
        "file:checksum": "1220" + digest,
    }


def build_collection(
    ds: Dataset,
    meta: dict,
    years: list[YearInput],
    items: list[dict],
    manifest: Manifest,
    public_base: str,
    human_base: str,
    table_columns: list[dict],
    style_assets: dict,
    survey_url: str | None,
    backfill: dict[str, dict] | None = None,
) -> dict:
    latest = years[-1]
    base = latest.stac
    lic, license_links = license_fields(base)
    provider_name, provider_url = parse_link_str(meta.get("provider"))
    via = ds.via or provider_url
    config = publish_config()
    glob = f"{glob_base(config)}/{ds.id}/{PARTITION_KEY}=*/*.parquet"
    year_list = ", ".join(y.year for y in years)
    collection_url = f"{human_base}/{ds.id}"

    access = (
        f"\n\nThis collection holds {len(years)} edition{'s' if len(years) != 1 else ''} "
        f"({year_list}), one GeoParquet file per year under `{PARTITION_KEY}=<year>/` (hive layout). "
        f"Read them all at once with the partition glob `{glob}` (S3 through the Source Cooperative proxy, "
        f"endpoint `{config.get('endpoint_url')}`; plain https cannot expand `*`); the `data` asset is a copy of the "
        f"latest edition ({latest.year}). Geometries are kept in the source CRS{crs_in_parentheses(years)}. "
        f"Converted with [fiboa-cli]({FIBOA_CLI_REPO}) into the [fiboa]({FIBOA_SPEC}) schema; "
        f"tested queries are in the collection's [AGENTS.md]({collection_url}/AGENTS.md)."
    )

    provenance = PROVENANCE[ds.boundaries]

    providers = list(base.get("providers") or [])
    if not providers and provider_name:
        providers = [{"name": provider_name, "roles": ["producer", "licensor"], **({"url": provider_url} if provider_url else {})}]
    for y in years:
        if ds.converter(y.year) != ds.id:
            from catalogize_parts import part_providers

            for provider in part_providers(y.stac, (backfill or {})[ds.converter(y.year)]):
                if provider.get("name") not in {known.get("name") for known in providers}:
                    providers.append(provider)
    host = dict(manifest.host)
    providers.append(host)

    collection = {
        "type": "Collection",
        "stac_version": "1.1.0",
        "stac_extensions": [
            PORTOLAN_EXTENSION,
            FILE_EXTENSION,
            TABLE_EXTENSION,
            PROJECTION_EXTENSION,
            PROCESSING_EXTENSION,
            WEB_MAP_LINKS_EXTENSION,
            PARTITION_EXTENSION,
            STORAGE_EXTENSION,
        ],
        "id": ds.id,
        "title": meta["title"],
        "description": meta["description"] + access + (f"\n\n{text}" if (text := backfill_text(ds, backfill)) else "") + provenance,
        "boundaries": ds.boundaries,
        "keywords": sorted(set(["field boundaries", "agriculture", "fiboa", *ds.keywords])),
        "license": lic,
        "providers": providers,
        "extent": {
            "spatial": {"bbox": [bbox_union([y.bbox for y in years])]},
            "temporal": {
                "interval": [
                    [
                        min(year_interval(y.year, y.interval)[0] for y in years),
                        max(year_interval(y.year, y.interval)[1] for y in years),
                    ]
                ]
            },
        },
        # STAC rejects an empty summary, and a collection whose editions carry no
        # CRS (us_usda_cropland) has nothing to summarize, so leave it out.
        **({"summaries": {"proj:code": crs_values}} if (crs_values := sorted({y.crs for y in years if y.crs})) else {}),
        "table:columns": table_columns,
        "table:primary_geometry": "geometry",
        "table:row_count": latest.row_count,
        "partition:scheme": "hive",
        "partition:strategy": "temporal",
        "partition:keys": [
            {
                "name": PARTITION_KEY,
                "type": "int32",
                "description": "The year the boundaries represent (the season, declaration or snapshot year). Not a column in the files; DuckDB adds it with hive_partitioning=true. Expand the glob through S3 (endpoint data.source.coop, path style); plain https has no listing.",
            }
        ],
        "partition:file_count": len(years),
        "partition:glob": glob,
        "storage:schemes": storage_schemes(config),
        "assets": {
            "data": {
                "href": f"./latest/{ds.id}.parquet",
                "type": PARQUET_TYPE,
                "title": f"{meta['short_name']} — latest edition ({latest.year}) (GeoParquet)",
                "description": f"Byte-identical copy of `{partition_dir(latest.year)}/{latest.parquet.name}`, kept at a stable path so `*/latest/*.parquet` selects the newest edition of every collection.",
                "roles": ["data"],
                "file:size": latest.data_asset["file:size"],
                "file:checksum": latest.data_asset["file:checksum"],
                "proj:code": latest.crs,
                # the processing extension the collection declares needs a field of its own
                "processing:software": latest.data_asset.get("processing:software", {}),
            },
            **style_assets,
        },
        "links": [
            {"rel": "root", "href": "../catalog.json", "type": "application/json"},
            {"rel": "parent", "href": "../catalog.json", "type": "application/json"},
            *license_links,
            {"rel": "agents", "href": "./AGENTS.md", "type": "text/markdown", "title": "Guidance for AI agents"},
            {"rel": "describedby", "href": "./README.md", "type": "text/markdown", "title": "Human-readable documentation"},
            {"rel": "llms", "href": "./llms.txt", "type": "text/markdown", "title": "Agent/LLM usage guide"},
        ],
        "updated": newest_mtime(years),
    }
    for key in ("fiboa_version", "vecorel_version", "vecorel_extensions"):
        if key in base:
            collection[key] = base[key]
    if meta.get("attribution"):
        collection["attribution"] = meta["attribution"]

    if latest.visual_asset:
        pm = f"./{partition_dir(latest.year)}/{latest.pmtiles.name}"
        collection["assets"]["visual"] = {
            "href": pm,
            "type": PMTILES_TYPE,
            "title": f"{meta['short_name']} — latest edition ({latest.year}) (PMTiles)",
            "description": (
                f"PMTiles vector tiles of the {latest.year} edition, for rendering this collection's styles "
                f"(`styles/`) in a web map. The underlying GeoParquet is the `data` asset and `partition:glob`."
            ),
            "roles": ["visual"],
            "file:size": latest.visual_asset["file:size"],
            "file:checksum": latest.visual_asset["file:checksum"],
        }
        collection["links"].append(
            {"rel": "pmtiles", "href": pm, "type": PMTILES_TYPE, "title": "Web map tiles", "pmtiles:layers": [ds.id]}
        )

    thumbnail = thumbnail_asset(ds)
    if thumbnail:
        collection["assets"]["thumbnail"] = thumbnail

    if via:
        collection["links"].append({"rel": "via", "href": via, "type": "text/html", "title": "Original source (publisher page)"})
    if survey_url:
        collection["links"].append({"rel": "related", "href": survey_url, "type": "text/html", "title": "fiboa data survey entry for this source"})
    collection["links"].append({"rel": "related", "href": f"{FIBOA_CLI_REPO}/blob/main/fiboa_cli/datasets/{meta['cli_id']}.py", "type": "text/html", "title": "Converter source code (fiboa-cli)"})
    for y, item in zip(years, items):
        collection["links"].append(
            {
                "rel": "item",
                "href": f"./{partition_dir(y.year)}/{file_stem(ds.id, y.year)}.json",
                "type": "application/geo+json",
                "title": item["properties"]["title"],
            }
        )
    return collection


def build_styles(ds: Dataset, meta: dict, latest: YearInput) -> tuple[dict, dict]:
    """Write styles/, return (style assets, facts used for the docs)."""
    if not latest.visual_asset:
        return {}, {}
    pm_rel = f"../{partition_dir(latest.year)}/{latest.pmtiles.name}"
    return write_styles(ds, meta["short_name"], latest.parquet, pm_rel)


def write_styles(ds: Dataset, title: str, source: Path | str, pm_rel: str) -> tuple[dict, dict]:
    """Styles for the tiles at ``pm_rel`` (layer ``ds.id``), classed on ``source`` (a file or a glob)."""
    styles_dir = CATALOG_DIR / ds.id / "styles"
    if styles_dir.exists():
        shutil.rmtree(styles_dir)
    assets: dict = {}
    facts: dict = {}

    crops = hcat_crops(source)
    hcat = hcat_style(crops, ds.id, pm_rel, title)
    area = column_stats(source, "metrics:area")

    default_key = None
    if hcat:
        style, legend = hcat
        write_style(styles_dir / "hcat-crops.json", style)
        assets["style-hcat-crops"] = {
            "href": "./styles/hcat-crops.json",
            "type": STYLE_TYPE,
            "title": "Crops (HCAT)",
            "roles": ["style"],
            "description": style["metadata"]["description"],
        }
        facts["hcat_legend"] = legend
        default_key = "style-hcat-crops"
    if area and area["count"]:
        style = field_size_style(area, ds.id, pm_rel, title)
        write_style(styles_dir / "field-size.json", style)
        assets["style-field-size"] = {
            "href": "./styles/field-size.json",
            "type": STYLE_TYPE,
            "title": "Field size (ha)",
            "roles": ["style"],
            "description": style["metadata"]["description"],
        }
        facts["area"] = area
        default_key = default_key or "style-field-size"
    style = outline_style(ds.id, ds.id, pm_rel, title)
    write_style(styles_dir / "outline.json", style)
    assets["style-outline"] = {
        "href": "./styles/outline.json",
        "type": STYLE_TYPE,
        "title": "Field boundaries",
        "roles": ["style"],
        "description": style["metadata"]["description"],
    }
    default_key = default_key or "style-outline"
    assets[default_key]["roles"] = ["style", "default"]

    for key, asset in assets.items():
        path = styles_dir / Path(asset["href"]).name
        asset["file:size"] = path.stat().st_size
        asset["file:checksum"] = "1220" + hashlib.sha256(path.read_bytes()).hexdigest()
    return assets, facts


# --- documentation ---------------------------------------------------------------------


def query(sql: str) -> tuple[list[str], list[tuple]]:
    """Run a DuckDB query; its column names and rows."""
    con = duckdb_connect()
    rel = con.execute(sql)
    return [d[0] for d in rel.description], rel.fetchall()


def render(cols: list[str], rows: list[tuple]) -> str:
    """A compact text rendering of a query result."""
    lines = [" | ".join(cols)]
    for row in rows[:8]:
        lines.append(" | ".join(str(v) for v in row))
    if len(rows) > 8:
        lines.append(f"... {len(rows) - 8} more rows")
    return "\n".join(lines)


def localize(sql: str, public_base: str) -> str:
    """Point a published-URL query at staging/ so it can be run before upload."""
    # Resolve against catalog/, where only fully catalogized datasets have their
    # data symlinked, so a conversion in progress in staging/ cannot leak in.
    config = publish_config()
    sql = sql.replace(public_base, CATALOG_DIR.as_posix()).replace(glob_base(config), CATALOG_DIR.as_posix())
    return "\n".join(line for line in sql.splitlines() if not line.startswith("CREATE SECRET"))


REMOTE = False  # --remote: run embedded queries against the published bucket


def md_query(sql: str, public_base: str, run: str | None = None, collections: list[str] | None = None) -> str:
    """A fenced SQL block followed by the result it produced locally.

    `run` is the SQL to execute when it differs from the one shown. A recipe whose result is
    empty is not shipped: the reader would take a query that returns nothing for a broken one.
    With `collections`, its `collection` column must list exactly those collections.
    """
    cols, rows = query(run or (sql if REMOTE else localize(sql, public_base)))
    if not rows:
        raise RuntimeError(f"query returned no rows:\n{sql}")
    if collections is not None:
        at = cols.index("collection")
        found = {row[at] for row in rows}
        missing, extra = sorted(set(collections) - found), sorted(found - set(collections))
        if missing or extra:
            raise RuntimeError(
                f"query lists {len(found)} of {len(collections)} collections"
                + (f"; missing: {', '.join(missing)}" if missing else "")
                + (f"; not in the catalog: {', '.join(extra)}" if extra else "")
            )
    commented = "\n".join(f"-- {line}" for line in render(cols, rows).splitlines())
    return f"```sql\n{sql.strip()}\n{commented}\n```"


def every_collection(ids: list[str], pattern: str, config: dict) -> str:
    """A DuckDB list of one glob per collection: its data in catalog/ where it is linked there,
    the bucket otherwise. A query over the catalog's glob then sees every collection, also in a
    checkout that has the data of only some of them (with --remote, the bucket for all)."""
    def source(cid: str) -> str:
        local = CATALOG_DIR / cid
        found = list(local.glob(pattern))
        # a link left from an earlier layout points nowhere, and DuckDB does not see it
        if not REMOTE and found and all(f.exists() for f in found):
            return f"{local.as_posix()}/{pattern}"
        return f"{glob_base(config)}/{cid}/{pattern}"
    return "[" + ", ".join(quote(source(cid)) for cid in ids) + "]"


def field_point(path: Path, crs: str, bbox: list[float]) -> tuple[float, float]:
    """(lon, lat) of a point inside the field nearest the centre of `bbox` (lon/lat).

    The centre of a bounding box can fall where there are no fields (a city, a lake, the
    sea), so the point query starts from a real field instead."""
    cx, cy = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
    centre = f"ST_Transform(ST_Point({cx}, {cy}), 'EPSG:4326', '{crs}', always_xy := true)"
    row = query(
        f"SELECT ST_X(p), ST_Y(p) FROM (SELECT ST_Transform(ST_PointOnSurface(geometry), '{crs}', 'EPSG:4326', always_xy := true) AS p\n"
        f"FROM read_parquet({quote(path)}) WHERE geometry IS NOT NULL\n"
        f"ORDER BY ST_Distance(ST_Centroid(geometry), {centre}) LIMIT 1)"
    )[1]
    if not row:
        raise RuntimeError(f"no field with a geometry in {path}")
    return row[0][0], row[0][1]


def point_recipe(path: Path, url: str, crs: str, bbox: list[float], has_area: bool) -> tuple[str, str]:
    """The sentence and SQL of the "fields around a point" recipe for one file.

    The point is given in lon/lat (`always_xy`, whatever the axis order of EPSG:4326) and
    transformed into the data's CRS. The radius is 500 m, or 0.005° where that CRS is in
    degrees: a buffer is in the units of the CRS."""
    import pyproj

    lon, lat = field_point(path, crs, bbox)
    geographic = pyproj.CRS.from_user_input(crs).is_geographic
    radius, within = ("0.005", "about 500 m (0.005°; the CRS is in degrees)") if geographic else ("500", "500 m")
    sel = 'id, round("metrics:area") AS m2' if has_area else "id"
    sql = (
        f"INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;\nSELECT {sel}\nFROM read_parquet('{url}')\n"
        f"WHERE ST_Intersects(geometry, ST_Buffer(ST_Transform(ST_Point({lon:.4f}, {lat:.4f}), 'EPSG:4326', '{crs}', always_xy := true), {radius}))\nLIMIT 5;"
    )
    return f"Fields within {within} of a point given in lon/lat, transforming the point into the data's CRS instead of the data into WGS84:", sql


def collection_docs(
    ds: Dataset,
    meta: dict,
    years: list[YearInput],
    collection: dict,
    manifest: Manifest,
    public_base: str,
    human_base: str,
    survey_url: str | None,
    style_facts: dict,
    backfill: dict[str, dict] | None = None,
) -> None:
    latest = years[-1]
    filled = backfill_text(ds, backfill)
    cdir = CATALOG_DIR / ds.id
    config = publish_config()
    provider_name, provider_url = parse_link_str(meta.get("provider"))
    prov_md = f"[{provider_name}]({provider_url})" if provider_url else (provider_name or "—")
    lic = collection["license"]
    lic_links = [link for link in collection["links"] if link["rel"] == "license"]
    lic_md = lic if lic != "other" else (f"other — [{lic_links[0].get('title') or 'license terms'}]({lic_links[0]['href']})" if lic_links else "other")
    if meta.get("license") and lic == "other":
        lic_md += f" (converter: `{meta['license']}`)"
    glob = collection["partition:glob"]
    latest_url = f"{public_base}/{ds.id}/latest/{ds.id}.parquet"
    columns = collection["table:columns"]  # the union over the editions
    # the queries below read the latest edition, so they ask what it carries:
    # a column an older edition has is not there to select
    latest_columns = {c["name"] for c in latest.data_asset.get("table:columns", [])}
    has_area = "metrics:area" in latest_columns
    hcat_cols = "hcat:code" in latest_columns
    software_md = software_text(years)
    # the provenance names each edition's software only when the editions differ
    per_edition = len({tuple(y.data_asset.get("processing:software", {}).items()) for y in years}) > 1

    # -- README.md
    lines = [f"# {meta['title']}", "", meta["description"], ""]
    lines += [
        f"- **Source data provider:** {prov_md}",
        f"- **License:** {lic_md}",
        f"- **Editions:** {', '.join(y.year for y in years)} (one GeoParquet per year)",
        f"- **Fields in the latest edition ({latest.year}):** {fmt_int(latest.row_count)}",
        f"- **Coordinate reference system:** {crs_text(years)} (as published by the source; not reprojected)",
        f"- **Converted with:** {software_md} ([converter]({FIBOA_CLI_REPO}/blob/main/fiboa_cli/datasets/{meta['cli_id']}.py))",
    ]
    if survey_url:
        lines.append(f"- **Data survey:** [{Path(survey_url).name}]({survey_url})")
    lines += ["", f"Browse this collection in the [data browser](https://browser.portolan-sdi.org/#/external/{public_base.removeprefix('https://')}/{ds.id}/collection.json), or start from the [AGENTS.md]({human_base}/{ds.id}/AGENTS.md) for tested queries.", ""]
    lines += ["## Files", "", "| Year | Fields | GeoParquet | PMTiles | STAC item |", "|---|---:|---|---|---|"]
    for y in years:
        stem = file_stem(ds.id, y.year)
        base = f"{public_base}/{ds.id}/{partition_dir(y.year)}"
        pm = f"[{fmt_bytes(y.visual_asset['file:size'])}]({base}/{y.pmtiles.name})" if y.visual_asset else "—"
        lines.append(f"| {y.year} | {fmt_int(y.row_count)} | [{fmt_bytes(y.data_asset['file:size'])}]({base}/{y.parquet.name}) | {pm} | [{stem}.json]({base}/{stem}.json) |")
    lines += ["", f"The latest edition is also available at a stable path: [{ds.id}/latest/{ds.id}.parquet]({latest_url}). All editions together through the S3 glob `{glob}` (see the [AGENTS.md]({human_base}/{ds.id}/AGENTS.md) for the DuckDB setup; plain https cannot expand `*`).", ""]
    if ds.notes:
        lines += [ds.notes, ""]
    if filled:
        lines += [filled, ""]
    lines += ["## Columns", "", "| Column | Type | Description |", "|---|---|---|"]
    in_latest = {c["name"] for c in latest.data_asset.get("table:columns", [])}
    for c in columns:
        note = "" if c["name"] in in_latest else f" *(not a column in the {latest.year} edition)*"
        lines.append(f"| `{c['name']}` | {c['type']} | {c.get('description', '')}{note} |")
    if latest.collection_props:
        lines += ["", "Properties that are the same for every field are stored once, in the GeoParquet file's `collection` metadata rather than as columns (latest edition shown; a client reading only the table will not see them):", ""]
        for k, v in latest.collection_props.items():
            lines.append(f"- `{k}`: `{v}`")
    lines += ["", "## Access", "", "Query the published files in place with DuckDB; nothing needs downloading first.", ""]
    q1 = f"INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;\nSELECT count(*) AS fields, round(sum(\"metrics:area\") / 1e4) AS hectares\nFROM read_parquet('{latest_url}');" if has_area else f"INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs;\nSELECT count(*) AS fields FROM read_parquet('{latest_url}');"
    lines += [md_query(q1, public_base), ""]
    lines += ["## Provenance", ""]
    lines.append(f"This catalog is a mirror: the data is produced and licensed by {prov_md} and republished here as cloud-native GeoParquet and PMTiles by {manifest.host['name']}. Each edition was downloaded from the source and converted with {'the software named below' if per_edition else software_md}:")
    lines.append("")
    for y in years:
        year_meta = meta if ds.converter(y.year) == ds.id else (backfill or {})[ds.converter(y.year)]
        urls = year_meta.get("sources", {}).get(y.year) or year_meta.get("sources", {}).get("") or []
        with_software = f" with {software_text([y])}" if per_edition else ""
        lines.append(f"- {y.year}: converted {iso_mtime(y.parquet)[:10]}{with_software} from " + (", ".join(f"<{u}>" for u in urls) if urls else "a manually obtained file"))
    lines += ["", "The conversion is deterministic and lives in [fiboa-cli]({0}); changes to how a column is mapped are made there, not in this catalog.".format(FIBOA_CLI_REPO), "", "## License", "", f"{lic_md}. " + (f"Attribution: {meta['attribution']}" if meta.get("attribution") else f"Attribute the data to {provider_name or 'the source data provider'}.") + (f" {filled}" if filled else "")]
    write_text(cdir / "README.md", "\n".join(lines))

    # -- AGENTS.md
    a = [f"# Agent guidance — {meta['title']}", ""]
    a.append(f"{meta['short_name']} field boundaries in the [fiboa]({FIBOA_SPEC}) schema, {len(years)} edition{'s' if len(years) != 1 else ''} ({', '.join(y.year for y in years)}). Every claim below is quoted from the source, the converter, or measured from the published files; each query was run before it was written down, and its output follows it as comments.")
    a += ["", "## Access", ""]
    a.append(f"- Latest edition, stable path: `{latest_url}`")
    a.append(f"- One edition: `{public_base}/{ds.id}/{PARTITION_KEY}=<year>/<file>.parquet`, e.g. `{public_base}/{ds.id}/{partition_dir(latest.year)}/{latest.parquet.name}`")
    a.append(f"- All editions (hive partitioned): `{glob}` — the S3 form of the same prefix through the Source Cooperative proxy, because `*` needs a listing that plain https does not provide. In DuckDB: `CREATE SECRET sc (TYPE s3, PROVIDER config, ENDPOINT '{config.get('endpoint_url', '').replace('https://', '')}', URL_STYLE 'path', REGION '{config.get('region', 'us-west-2')}');` then `read_parquet(glob, hive_partitioning = true)` adds the `{PARTITION_KEY}` column. No credentials are needed.")
    if latest.pmtiles:
        a.append(f"- PMTiles for maps: `{public_base}/{ds.id}/{partition_dir(latest.year)}/{latest.pmtiles.name}`, layer `{ds.id}`; MapLibre styles in `styles/`.")
    a += ["", "## Quirks that produce silently wrong answers", ""]
    a.append(crs_quirk(years))
    area_src = reverse_columns(meta).get("metrics:area")
    if area_src and meta.get("area_calculate_missing"):
        a.append(f"- **`metrics:area` is in square metres** (source column `{area_src}`{', hectares × 10 000' if meta.get('area_is_in_ha') else ''}; where the source value is missing or 0 the converter computed it from the geometry, in EPSG:6933 when the CRS is not metric). Divide by 10 000 for hectares.")
    elif area_src:
        a.append(f"- **`metrics:area` is in square metres**, taken from the source column `{area_src}`{' (hectares × 10 000)' if meta.get('area_is_in_ha') else ''}. Divide by 10 000 for hectares.")
    elif has_area:
        a.append("- **`metrics:area` is in square metres**, computed by the converter from the geometry (EPSG:6933 when the CRS is not metric). Divide by 10 000 for hectares.")
    a.append(f"- **`{PARTITION_KEY}` is the year the boundaries represent**: the declaration year or season of a register, the year a snapshot was taken, or (for a source covering several years) the year of each field's own `determination:datetime`. `determination:datetime`, where present, is the source's own date for a field.")
    id_src = reverse_columns(meta).get("id")
    a.append(f"- **`id` is only guaranteed unique within one edition** (fiboa requires uniqueness per file; it is {'the source column `' + id_src + '`' if id_src else 'assigned by the converter'}). Whether an id persists across editions is not verified here; do not join editions on it without checking.")
    if hcat_cols:
        unmapped = hcat_unmapped(latest.parquet) or 0
        share = (
            f"All {fmt_int(latest.row_count)} rows of the {latest.year} edition carry one."
            if not unmapped
            else f"{fmt_int(unmapped)} of the {fmt_int(latest.row_count)} rows of the {latest.year} edition "
            f"({unmapped / latest.row_count * 100:.2f}%) have none, so a query that filters or groups on "
            f"crop silently leaves them out."
        )
        a.append(f"- **`hcat:code` is hierarchical.** The first 4/6/8 digits are increasingly specific crop groups; compare prefixes, not equality, to aggregate (see the crop query below). Source crops without a mapping in the converter's HCAT table{hcat_table(meta)} have `NULL`. {share}")
    if latest.collection_props:
        a.append("- **Some fiboa properties are not columns.** Values constant for the whole file are stored once in the GeoParquet `collection` key-value metadata: " + ", ".join(f"`{k}` = `{v}`" for k, v in latest.collection_props.items()) + f" ({latest.year} edition). Read them with `parquet_kv_metadata()` in DuckDB or `pyarrow.parquet.ParquetFile(f).schema_arrow.metadata[b'collection']`; they differ per edition where the source does.")
    if ds.notes:
        a.append(f"- {ds.notes}")
    if filled:
        a.append(f"- **Not every edition comes from the same source.** {filled}")
    a += ["", "## Tested queries", ""]
    a.append("Fields and hectares per edition, through the partition glob:")
    a.append("")
    area_expr = 'round(sum("metrics:area") / 1e4) AS hectares' if has_area else "0 AS hectares"
    # an edition without the column makes the glob fail unless read by name
    area_everywhere = all("metrics:area" in {c["name"] for c in y.data_asset.get("table:columns", [])} for y in years)
    by_name = ", union_by_name = true" if has_area and not area_everywhere else ""
    q = f"{duckdb_s3_setup(config)}\nSELECT {PARTITION_KEY}, count(*) AS fields, {area_expr}\nFROM read_parquet('{glob}', hive_partitioning = true{by_name})\nGROUP BY {PARTITION_KEY} ORDER BY {PARTITION_KEY};"
    a += [md_query(q, public_base), ""]
    if hcat_cols:
        a.append("Largest crop groups in the latest edition (HCAT level 3 = first 6 digits):")
        a.append("")
        measure = ', round(sum("metrics:area") / 1e4) AS hectares' if has_area else ""
        order = "hectares" if has_area else "fields"
        q = f"SELECT substr(CAST(\"hcat:code\" AS VARCHAR), 1, 6) AS hcat_group, mode(\"hcat:name\") AS most_common_name,\n       count(*) AS fields{measure}\nFROM read_parquet('{latest_url}')\nWHERE \"hcat:code\" IS NOT NULL\nGROUP BY 1 ORDER BY {order} DESC LIMIT 5;"
        a += [md_query(q, public_base), ""]
    try:
        sentence, q = point_recipe(latest.parquet, latest_url, latest.crs, latest.bbox, has_area)
        a += [sentence, "", md_query(q, public_base), ""]
    except Exception as exc:  # noqa: BLE001 — a failed recipe is not shipped
        print(f"note: spatial query skipped for {ds.id}: {exc}")
    a += ["## Related collections", "", f"Every collection in this catalog shares the fiboa core columns, so the same queries work across countries; `{glob_base(config)}/*/latest/*.parquet` with `union_by_name = true` reads the newest edition of all of them (see the catalog [AGENTS.md]({human_base}/AGENTS.md)).", "", "## Structure", "", "Assets and structural links resolve relative to the object that carries them; there is no `self` link. Source: this collection is generated by [tools/catalogize.py]({0}/blob/main/tools/catalogize.py) in the catalog repository — fix documentation there.".format(manifest.catalog["repository"])]
    write_text(cdir / "AGENTS.md", "\n".join(a))

    # -- llms.txt
    l = [f"# {meta['title']}", "", f"{meta['short_name']} field boundaries ({', '.join(y.year for y in years)}) as fiboa GeoParquet + PMTiles, mirrored by {manifest.host['name']} from {provider_name or 'the source'}. License: {lic}.", ""]
    l.append(f"- Latest: {latest_url}")
    l.append(f"- All editions: {glob} (S3 via endpoint {config.get('endpoint_url')}, path style, anonymous; hive_partitioning=true adds `{PARTITION_KEY}`)")
    l.append(f"- CRS {crs_text(years)}; `metrics:area` in m²; `{PARTITION_KEY}` = edition, `id` unique per edition only.")
    l.append(f"- Columns: {', '.join(c['name'] for c in columns)}")
    l.append(f"- Docs: {human_base}/{ds.id}/README.md, agent guide {human_base}/{ds.id}/AGENTS.md, STAC {public_base}/{ds.id}/collection.json")
    write_text(cdir / "llms.txt", "\n".join(l))


# --- root -------------------------------------------------------------------------------


def is_parts_collection(collection: dict) -> bool:
    """A parts collection has a data asset per source instead of one ``data``."""
    return "data" not in collection.get("assets", {})


def root_tiles(root: dict, public_base: str, repo: str, catalog_ids: list[str]) -> list[str]:
    """Link the archive of every newest edition (tools/root_tiles.py) from the root
    catalog, and return its README section. Every number is from ``root_tiles.json``;
    a collection added since the archive was built is named as missing from it.

    A link, not an asset: Portolan keeps data files at collection or item level
    (rashid PTL-AST-005), and the web-map-links ``pmtiles`` link is what map
    clients read anyway."""
    if not ROOT_TILES_FACTS.exists():
        return []
    facts = read_json(ROOT_TILES_FACTS)
    link_data_file(STAGING_DIR / ROOT_TILES, CATALOG_DIR / ROOT_TILES)
    collections = list(dict.fromkeys(i["collection"] for i in facts["inputs"]))
    missing = [c for c in catalog_ids if c not in collections]
    scope = f"{len(collections)} of the {len(catalog_ids)} collections" if missing else f"all {len(collections)} collections"
    files = f"{len(facts['inputs'])} files" + (f"; not yet {', '.join(f'`{c}`' for c in missing)}, added after it was built" if missing else "")
    root["stac_extensions"].append(WEB_MAP_LINKS_EXTENSION)
    root["links"].append({
        "rel": "pmtiles",
        "href": f"./{ROOT_TILES}",
        "type": PMTILES_TYPE,
        "title": f"Web map tiles: the newest edition of {len(collections)} collections ({facts['built'][:10]})",
        "pmtiles:layers": [ROOT_TILES_LAYER],
    })

    zooms = [z for z in facts["zooms"] if z["tile_count"]]
    empty = facts["empty_zooms"]
    lines = [
        "## Map tiles of every collection",
        "",
        (
            f"[`{ROOT_TILES}`]({public_base}/{ROOT_TILES}) ({fmt_bytes(facts['file:size'])}) tiles the newest edition of "
            f"{scope} ({files}) into one layer, `{ROOT_TILES_LAYER}`: "
            f"{fmt_int(facts['features'])} features, {fmt_int(facts['tiles'])} tiles from zoom {zooms[0]['zoom']} to {zooms[-1]['zoom']}, "
            f"built {facts['built'][:10]}. Each collection's own PMTiles keep all its columns; this archive "
            "reprojects every file to lon/lat and keeps only the columns they share, so they fit one schema:"
        ),
        "",
        ", ".join(f"`{c}`" for c in facts["columns"]) + ".",
        "",
        "A column a collection does not have is empty for its fields, and `collection` names the collection a field came from.",
    ]
    if empty:
        lines += ["", f"Zoom {', '.join(str(z) for z in empty)} {'is' if len(empty) == 1 else 'are'} empty: tylertoo's visibility gate drops every field at that scale."]
    if facts["oversized_tiles"]:
        lines += ["", f"{fmt_int(facts['oversized_tiles'])} tiles exceeded tylertoo's 500 KB tile cap and dropped features to fit."]
    lines += [
        "",
        (
            f"Built with [tylertoo](https://github.com/geoparquet-io/tylertoo) {facts['tylertoo']} "
            f"({', '.join(f'`{k}={v}`' for k, v in facts['options'].items())}) by [tools/root_tiles.py]({repo}/blob/main/tools/root_tiles.py)."
        ),
        "",
        "| Zoom | Tiles | Features at this zoom |",
        "|---:|---:|---:|",
        *[f"| {z['zoom']} | {fmt_int(z['tile_count'])} | {fmt_int(z['level_feature_count'])} |" for z in zooms],
        "",
    ]
    return lines


def build_root(manifest: Manifest, public_base: str, human_base: str) -> None:
    collections = []
    for path in sorted(CATALOG_DIR.glob("*/collection.json")):
        collections.append(read_json(path))
    if not collections:
        print("note: no collections yet; root catalog will have no children")
    cat = manifest.catalog
    repo = cat["repository"]
    config = publish_config()
    s3_base = glob_base(config)
    # A field block (reference parcel) is a contiguous agricultural area bounded
    # by permanent features; several farmers and several crops can share one, so
    # blocks and crop fields are counted apart rather than added up.
    blocks = {i for i, d in manifest.datasets.items() if d.holds == "blocks"}
    editions = [read_json(p) for p in sorted(CATALOG_DIR.glob("*/year=*/*.json"))]

    def totals(ids):
        latest = sum(c.get("table:row_count") or 0 for c in collections if c["id"] in ids)
        years = [i for i in editions if i["collection"] in ids]
        return latest, sum(i.get("properties", {}).get("table:row_count") or 0 for i in years), len(years)

    field_ids = {c["id"] for c in collections} - blocks
    n_fields, n_field_years, n_editions = totals(field_ids)
    n_blocks, n_block_years, n_block_editions = totals(blocks)
    countries = sorted({c["id"].split("_")[0].upper() for c in collections})
    by_boundaries = {b: sorted(i for i, d in manifest.datasets.items() if d.boundaries == b) for b in BOUNDARIES}
    how = "; ".join(
        f"{', '.join(f'`{i}`' for i in ids)} "
        + ("is" if len(ids) == 1 else "are")
        + (" mapped by an authority from imagery or survey" if b == "mapped" else " inferred from imagery by a model")
        for b, ids in by_boundaries.items()
        if b != "declared" and ids
    )
    provenance = (
        f"In {len(by_boundaries['declared'])} collections the boundaries are declared — they come from farmers' "
        f"subsidy applications, or from the parcel register built on those declarations. {how[:1].upper() + how[1:] + '. ' if how else ''}"
        f"Each collection's `boundaries` field says which. "
    )
    description = (
        f"Field boundary datasets published by government bodies — from their agricultural subsidy registers "
        f"(IACS/LPIS), cadastres, statistics and mapping programmes — and by research institutions, harmonized into the [fiboa]({FIBOA_SPEC}) schema "
        f"with [fiboa-cli]({FIBOA_CLI_REPO}) and republished as cloud-native GeoParquet and PMTiles. "
        f"{len(collections)} collections ({', '.join(countries)}). {provenance}{len(field_ids)} hold crop fields — one declared crop on one parcel — "
        f"{fmt_int(n_fields)} in their latest editions and {fmt_int(n_field_years)} across all {n_editions} editions together, "
        f"counting a field once per edition it appears in. The other {len(blocks)} hold field blocks (reference parcels, which several "
        f"fields can share): {fmt_int(n_blocks)} and {fmt_int(n_block_years)} over {n_block_editions} editions. The two are not added together. "
        f"Each collection is one source dataset, partitioned by edition year; `{s3_base}/*/latest/*.parquet` reads the newest "
        f"edition of every collection (S3 through the Source Cooperative proxy, see the agent guide). Hosted by [{manifest.host['name']}]({manifest.host['url']}) on "
        f"[Source Cooperative]({human_base}); the metadata is maintained in the "
        f"[harmonized-field-data-catalog repository]({repo}), where corrections are welcome as pull requests. "
        f"Start at the catalog [AGENTS.md]({human_base}/AGENTS.md) for cross-dataset queries."
    )
    root = {
        "type": "Catalog",
        "stac_version": "1.1.0",
        "stac_extensions": [PORTOLAN_EXTENSION],
        "id": cat["id"],
        "title": cat["title"],
        "description": description,
        "links": [
            {"rel": "root", "href": "./catalog.json", "type": "application/json", "title": cat["title"]},
            *[
                {"rel": "child", "href": f"./{c['id']}/collection.json", "type": "application/json", "title": c["title"]}
                for c in collections
            ],
            {"rel": "icon", "href": "./_assets/ftw-logo.svg", "type": "image/svg+xml", "title": "Fields of the World"},
            {"rel": "about", "href": human_base, "type": "text/html", "title": "Dataset home page on Source Cooperative"},
            {"rel": "vcs", "href": repo, "type": "text/html", "title": "Source repository"},
            {"rel": "issues", "href": f"{repo}/issues", "type": "text/html", "title": "Issue tracker"},
            {"rel": "agents", "href": "./AGENTS.md", "type": "text/markdown", "title": "Guidance for AI agents"},
            {"rel": "describedby", "href": "./README.md", "type": "text/markdown", "title": "Human-readable documentation"},
            {"rel": "llms", "href": "./llms.txt", "type": "text/markdown", "title": "Agent/LLM usage guide"},
        ],
        "updated": max([c.get("updated", "") for c in collections] or [dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")]),
    }
    tiles = root_tiles(root, public_base, repo, [c["id"] for c in collections])
    write_json(CATALOG_DIR / "catalog.json", root)

    # README.md
    r = [f"# {cat['title']}", "", description, "", "## Collections", "", "| Collection | Holds | Source data provider | Editions | Rows (latest) | License | Docs |", "|---|---|---|---|---:|---|---|"]
    for c in collections:
        # a parts collection has an item per part and year, so a year can repeat
        years = list(dict.fromkeys(str(link["title"]).rsplit(" ", 1)[-1] for link in c["links"] if link["rel"] == "item"))
        producer = next((p for p in c.get("providers", []) if "producer" in p.get("roles", [])), {})
        prov = f"[{producer.get('name', '—')}]({producer['url']})" if producer.get("url") else producer.get("name", "—")
        if is_parts_collection(c):
            producers = [p for p in c.get("providers", []) if "producer" in p.get("roles", [])]
            prov = f"{len(producers)} sources, see the [README]({human_base}/{c['id']}/README.md)"
        kind = "field blocks" if c["id"] in blocks else "crop fields"
        r.append(f"| [{c['title']}]({human_base}/{c['id']}) | {kind} | {prov} | {', '.join(years)} | {fmt_int(c.get('table:row_count'))} | {c['license']} | [README]({human_base}/{c['id']}/README.md) · [agents]({human_base}/{c['id']}/AGENTS.md) |")
    r += ["", "## Access", "", f"Everything is static files on object storage: query them in place with DuckDB, GeoPandas or any GeoParquet reader, and render the PMTiles with MapLibre. Single files are plain https URLs; globs use the S3 form of the same prefix through the Source Cooperative proxy (`{s3_base}`, endpoint `{config.get('endpoint_url')}`, anonymous), because `*` needs a listing that https does not provide. Newest edition of every collection:", ""]
    ids = [c["id"] for c in collections]
    latest_glob = f"'{s3_base}/*/latest/*.parquet'"
    q = f"{duckdb_s3_setup(config)}\nSELECT regexp_extract(filename, '/([^/]+)/latest/', 1) AS collection, count(*) AS fields\nFROM read_parquet({latest_glob}, union_by_name = true, filename = true)\nGROUP BY 1 ORDER BY 1;"
    latest_run = q.replace(latest_glob, every_collection(ids, "latest/*.parquet", config))
    r += [md_query(q, public_base, run=latest_run, collections=ids), ""]
    r += tiles
    r += ["## License", "", "Each collection carries the license of its source data provider (see the table and each `collection.json`). The catalog metadata, styles and tooling are Apache-2.0, in the [repository]({0}).".format(repo), "", "## Provenance", "", f"A mirror: every collection links its original source (`rel: via`) and the fiboa data survey entry describing it, and records the fiboa-cli version that converted it. Conversion logic lives in [fiboa-cli]({FIBOA_CLI_REPO}); this repository only orchestrates publication. Previously published at [source.coop/fiboa/data](https://source.coop/fiboa/data)."]
    write_text(CATALOG_DIR / "README.md", "\n".join(r))

    # AGENTS.md
    not_declared_agents = " ".join(
        f"{', '.join(f'`{i}`' for i in ids)} " + ("is" if len(ids) == 1 else "are")
        + (" mapped by an authority from imagery or survey." if b == "mapped" else " inferred from imagery by a model.")
        for b, ids in by_boundaries.items()
        if b != "declared" and ids
    )
    parts = [c["id"] for c in collections if is_parts_collection(c)]
    parts_note = (
        f" {', '.join(f'`{i}`' for i in parts)} {'is' if len(parts) == 1 else 'are'} fed by several sources, each with its own "
        "converter and terms: there the files are `<collection>/year=<Y>/<converter>-<Y>.parquet`, one "
        "`<collection>/latest/<converter>.parquet` per source, and each item carries its source's license."
        if parts
        else ""
    )
    a = [f"# Agent guidance — {cat['title']}", "", "**One rule survives every edit to this file.** Every claim here is quoted from a source or measured from the data; every query below was run before it was written down and its output follows as comments.", ""]
    a += ["## What this catalog holds", "", f"{len(collections)} collections, one per source dataset, all in the [fiboa]({FIBOA_SPEC}) schema (`id`, `geometry`, `bbox`, optional `metrics:area` in m², `determination:datetime`, crop columns where the source has them). Public root: `{public_base}/catalog.json`. Each collection is hive-partitioned by edition: `<collection>/year=<Y>/<collection>-<Y>.parquet`, with the newest edition copied to `<collection>/latest/<collection>.parquet`." + parts_note, ""]
    a += ["## How to read it", "", f"Single files: plain https under `{public_base}/`. Globs: the S3 form of the same prefix, `{s3_base}/`, through the Source Cooperative proxy (endpoint `{config.get('endpoint_url')}`, path-style, no credentials) — `*` needs a listing and https has none. Newest edition of every collection in one query (schemas differ per source, hence `union_by_name`):", "", md_query(q, public_base, run=latest_run, collections=ids), ""]
    years_glob = f"'{s3_base}/*/{PARTITION_KEY}=*/*.parquet'"
    q2 = f"{duckdb_s3_setup(config)}\nSELECT {PARTITION_KEY}, regexp_extract(filename, '/([^/]+)/{PARTITION_KEY}=', 1) AS collection, count(*) AS fields\nFROM read_parquet({years_glob}, hive_partitioning = true, union_by_name = true, filename = true)\nGROUP BY 1, 2 ORDER BY 2, 1;"
    years_run = q2.replace(years_glob, every_collection(ids, f"{PARTITION_KEY}=*/*.parquet", config))
    a += ["Every edition of every collection:", "", md_query(q2, public_base, run=years_run, collections=ids), ""]
    if tiles:
        a += [f"For a map rather than a query: `{public_base}/{ROOT_TILES}` tiles the newest editions into one layer `{ROOT_TILES_LAYER}`, in lon/lat and with only the columns the collections share (`rel: pmtiles` on the root catalog; the README lists the columns and which collections it holds). Tiles are generalized for display; query the parquet files for analysis.", ""]
    a += ["## Join keys", "", "There are none. `id` is unique within one edition of one collection only; collections do not share identifiers and editions are not tracked across years. Spatial joins are the only bridge, and each collection is in its own CRS (`proj:code` on the collection and the `data` asset), so transform before joining.", ""]
    a += ["## Quirks that produce silently wrong answers", "", "- Geometries are in the source CRS, not WGS84. `summaries.proj:code` per collection.", "- `metrics:area` is square metres; `year` is the year the boundaries represent (season, declaration or snapshot year), not the year the source was published.", "- Crop columns differ per source: `crop:code`/`crop:name` are the source's own code list; `hcat:code`/`hcat:name` (where present) are the harmonized EuroCrops HCAT taxonomy, hierarchical by digit prefix.", f"- {len(blocks)} collections hold field *blocks* (reference parcels), not crop fields: {', '.join(f'`{b}`' for b in sorted(blocks))}. A block is bounded by permanent features and several farmers and crops can share one, so its rows are not comparable with a crop field's and the two must not be summed. `holds: blocks` in the catalog manifest marks them.", f"- Not every boundary was declared by anyone. {not_declared_agents} Filter on `boundaries` in a collection.json before treating a row as a record of what a farmer grew.", ""]
    a += ["## Structure", "", f"Assets and structural links resolve relative to the object that carries them. The tracked `catalog.json` carries no `self` link, so the same files validate in this repository, in a preview, and in production; `tools/publish.py` adds an absolute `self` link, built from `public_base`, to the root `catalog.json` it uploads. Generated by [tools/catalogize.py]({repo}/blob/main/tools/catalogize.py); fix documentation there."]
    write_text(CATALOG_DIR / "AGENTS.md", "\n".join(a))

    # llms.txt
    l = [f"# {cat['title']}", "", f"Field boundaries published by government bodies and research institutions, harmonized to fiboa, {len(collections)} collections, GeoParquet + PMTiles on Source Cooperative. Each collection's `boundaries` field says whether they were declared, mapped or inferred. Root: {public_base}/catalog.json. Agent guide: {human_base}/AGENTS.md.", ""]
    for c in collections:
        kind = "field blocks" if c["id"] in blocks else "crop fields"
        newest = f"{public_base}/{c['id']}/latest/<converter>.parquet, one per source" if is_parts_collection(c) else f"{public_base}/{c['id']}/latest/{c['id']}.parquet"
        l.append(f"- {c['id']}: {c['title']} — {kind} — {newest} (license {c['license']}, CRS {', '.join(c.get('summaries', {}).get('proj:code', []))})")
    if tiles:
        l += ["", f"Map tiles of the collections' newest editions (README says which), one layer `{ROOT_TILES_LAYER}`, shared columns only: {public_base}/{ROOT_TILES}"]
    l += ["", f"Globs need S3 through the proxy (DuckDB: CREATE SECRET sc (TYPE s3, PROVIDER config, ENDPOINT '{config.get('endpoint_url', '').replace('https://', '')}', URL_STYLE 'path', REGION '{config.get('region', 'us-west-2')}')): all newest editions {s3_base}/*/latest/*.parquet (union_by_name=true); per-edition {s3_base}/<id>/year=*/*.parquet (hive_partitioning=true)."]
    write_text(CATALOG_DIR / "llms.txt", "\n".join(l))


# --- main -------------------------------------------------------------------------------


def catalogize(dataset_id: str, manifest: Manifest) -> None:
    if dataset_id not in manifest.datasets:
        sys.exit(f"{dataset_id} is not in datasets.yaml")
    ds = manifest.datasets[dataset_id]
    if ds.is_parts:
        # imported here: catalogize_parts builds on this module
        from catalogize_parts import catalogize_parts

        catalogize_parts(ds, manifest)
        return
    config = publish_config()
    public_base = config["public_base"].rstrip("/")
    human_base = manifest.catalog["human_base"].rstrip("/")
    meta = load_converter_meta(ds.id)
    backfill = {part_id: load_converter_meta(ds.id, part_id) for part_id in ds.backfill}
    years = [YearInput(ds.id, y) for y in ds.years]
    latest = years[-1]

    # data files: symlink into catalog/ (gitignored) so local gates resolve them
    for y in years:
        link_data_file(y.parquet, catalog_year_dir(ds.id, y.year) / y.parquet.name)
        if y.visual_asset:
            link_data_file(y.pmtiles, catalog_year_dir(ds.id, y.year) / y.pmtiles.name)
    latest_copy = STAGING_DIR / ds.id / "latest" / f"{ds.id}.parquet"
    copy_latest(latest.parquet, latest_copy)
    link_data_file(latest_copy, CATALOG_DIR / ds.id / "latest" / f"{ds.id}.parquet")

    survey_url, survey_props = data_survey(ds.id)
    style_assets, style_facts = build_styles(ds, meta, latest)
    items = build_items(ds, meta, years, public_base, survey_props, backfill)
    table_columns = union_columns(items)
    collection = build_collection(ds, meta, years, items, manifest, public_base, human_base, table_columns, style_assets, survey_url, backfill)

    for y, item in zip(years, items):
        write_json(catalog_year_dir(ds.id, y.year) / f"{item['id']}.json", item)
    write_json(CATALOG_DIR / ds.id / "collection.json", collection)
    collection_docs(ds, meta, years, collection, manifest, public_base, human_base, survey_url, style_facts, backfill)
    print(f"catalogized {ds.id}: {len(years)} edition(s), {len(style_assets)} style(s), {len(table_columns)} columns")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("datasets", nargs="*", help="dataset ids from datasets.yaml")
    parser.add_argument("--root", action="store_true", help="(re)generate the catalog root")
    parser.add_argument(
        "--remote",
        action="store_true",
        help="run the embedded queries against the published bucket instead of local staging",
    )
    args = parser.parse_args()
    global REMOTE
    REMOTE = args.remote
    manifest = Manifest.load()
    config = publish_config()
    for dataset_id in args.datasets:
        catalogize(dataset_id, manifest)
    if args.root or args.datasets:
        build_root(manifest, config["public_base"].rstrip("/"), manifest.catalog["human_base"].rstrip("/"))
        print("catalog root regenerated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
