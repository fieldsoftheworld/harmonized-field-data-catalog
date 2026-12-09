"""Shared helpers for the catalog tooling: configuration, the manifest, and
the facts that are read from the data files (never invented).

Nothing here writes to ``catalog/``; that is ``catalogize.py``'s job.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CATALOG_DIR = ROOT / "catalog"
STAGING_DIR = ROOT / "staging"
MANIFEST = ROOT / "datasets.yaml"
# The provenance vocabulary; see Dataset.boundaries.
BOUNDARIES = ("declared", "mapped", "inferred")
TOOLS_DIR = Path(__file__).resolve().parent

sys.path.insert(0, str(TOOLS_DIR))
from publish import load_config, split_s3_uri  # noqa: E402

PORTOLAN_EXTENSION = "https://schemas.portolan-sdi.org/portolan/v0.3.0/schema.json"
FILE_EXTENSION = "https://stac-extensions.github.io/file/v2.1.0/schema.json"
TABLE_EXTENSION = "https://stac-extensions.github.io/table/v1.2.0/schema.json"
PROJECTION_EXTENSION = "https://stac-extensions.github.io/projection/v2.0.0/schema.json"
PROCESSING_EXTENSION = "https://stac-extensions.github.io/processing/v1.2.0/schema.json"
WEB_MAP_LINKS_EXTENSION = "https://stac-extensions.github.io/web-map-links/v1.3.0/schema.json"
PARTITION_EXTENSION = "https://schemas.portolan-sdi.org/incubating/partition/v1.0.0/schema.json"
STORAGE_EXTENSION = "https://stac-extensions.github.io/storage/v2.0.0/schema.json"

# PORTO-FMT-066: Source Cooperative's data proxy is an S3-compatible endpoint
# that is not Amazon S3, so a client must not assume the `aws-s3` hostname
# template. `custom-s3` carries no such assumption; this is the scheme id
# every collection's `partition:glob` (an `s3://` URL) resolves through.
STORAGE_SCHEME_ID = "source-coop"


def storage_schemes(config: dict[str, str]) -> dict:
    """The collection-level ``storage:schemes`` entry that lets a client list
    and read ``partition:glob`` against the Source Cooperative proxy instead
    of assuming AWS S3 (PORTO-FMT-066)."""
    bucket, _ = split_s3_uri(config["write_prefix"])
    return {
        STORAGE_SCHEME_ID: {
            "type": "custom-s3",
            "platform": config["endpoint_url"].rstrip("/"),
            "region": config.get("region", "us-west-2"),
            "bucket": bucket,
        }
    }

PARQUET_TYPE = "application/vnd.apache.parquet"
PMTILES_TYPE = "application/vnd.pmtiles"
STYLE_TYPE = "application/vnd.mapbox.style+json"

# Year partitions are written as hive directories: <id>/year=<Y>/<id>-<Y>.parquet
PARTITION_KEY = "year"

# The newest edition of every collection, tiled into one archive at the catalog
# root by tools/root_tiles.py; the facts file holds what catalogize says about it.
ROOT_TILES = "harmonized-field-data.pmtiles"
ROOT_TILES_LAYER = "fields"
ROOT_TILES_FACTS = ROOT / "root_tiles.json"


def partition_dir(year: str | int) -> str:
    return f"{PARTITION_KEY}={year}"


def file_stem(dataset_id: str, year: str | int) -> str:
    return f"{dataset_id}-{year}"


PART_KEYS = {"years", "notes"}


@dataclass
class Part:
    """One converter of a collection that several converters feed (a canton of ``ch``)."""

    id: str
    # converter variants, newest last; empty: converted once, the year read from the data
    years: list[str] = field(default_factory=list)
    notes: str | None = None


@dataclass
class Dataset:
    id: str
    # empty for a parts collection, whose editions are per part (see editions())
    years: list[str]
    # How the boundaries came to exist: "declared" by farmers in a subsidy
    # application or held in the parcel register built on those declarations
    # (the IACS/LPIS family), "mapped" by an authority from imagery or survey
    # without a declaration behind it, or "inferred" from imagery by a model.
    boundaries: str
    keywords: list[str] = field(default_factory=list)
    # "fields" (one declared crop on one parcel) or "blocks" (a reference parcel
    # bounded by permanent features, which several farmers and crops can share).
    # The two are counted apart: a block is not a field.
    holds: str = "fields"
    via: str | None = None
    year_source: str | None = None
    notes: str | None = None
    thumbnail: dict = field(default_factory=dict)
    # build.py warns when an edition's row count moves more than this against
    # its neighbour; raise it for a dataset whose source really did change that
    # much (a delineation change), so the check stays meaningful elsewhere.
    row_count_tolerance: float | None = None
    # the years are converter variants (`years:`), not a label (`year:`)
    has_variants: bool = False
    # `split_by_year: true`: the converter has no variants; it is converted once and
    # each year in `years` is the rows whose determination:datetime falls in it
    split_by_year: bool = False
    # converter id -> Part, in manifest order; set instead of years
    parts: dict[str, Part] = field(default_factory=dict)
    # a parts collection's title, as no single converter speaks for it
    title: str | None = None
    # converter id -> Part: editions another converter supplies (years the
    # dataset's own source no longer offers); their years are in `years` too
    backfill: dict[str, Part] = field(default_factory=dict)
    # `converter:` the fiboa-cli command, when it is not the collection id (india_10k_ml
    # writes the collection in_10k_ml); the collection is still checked against `id`
    cli: str | None = None
    # `hcat_names:` HCAT code -> the name HCAT gives it, for editions an older fiboa-cli
    # wrote with another spelling and that can no longer be converted again (cz: their
    # source is gone); build.py corrects hcat:name in the staged file (fix_hcat_names)
    hcat_names: dict[str, str] = field(default_factory=dict)

    def converter(self, year: str) -> str:
        """The converter of an edition: the dataset's own, or the one that backfills that year."""
        return next((p.id for p in self.backfill.values() if year in p.years), self.id)

    def command(self, year: str | None = None) -> str:
        """The fiboa-cli command that converts an edition (or, without a year, the dataset)."""
        converter = self.converter(year) if year else self.id
        return (self.cli or self.id) if converter == self.id else converter

    @property
    def latest(self) -> str:
        return self.years[-1]

    @property
    def is_parts(self) -> bool:
        return bool(self.parts)

    def editions(self) -> list[tuple[str, str]]:
        """(part id, year) of every edition of a parts collection, by year, then part.

        A part with years has those; a part without has what build.py staged,
        as its year is only known once the data is converted.
        """
        order = list(self.parts)
        out = []
        for part in self.parts.values():
            out += [(part.id, year) for year in part.years or staged_part_years(self.id, part.id)]
        return sorted(out, key=lambda e: (e[1], order.index(e[0])))

    def latest_per_part(self) -> dict[str, str]:
        """part id -> newest year, for the parts that have an edition, in manifest order."""
        latest: dict[str, str] = {}
        for part_id, year in self.editions():
            latest[part_id] = year  # editions() is ascending by year
        return {p: latest[p] for p in self.parts if p in latest}


@dataclass
class Manifest:
    catalog: dict
    host: dict
    datasets: dict[str, Dataset]

    @classmethod
    def load(cls, path: Path = MANIFEST) -> "Manifest":
        raw = yaml.safe_load(path.read_text())
        datasets = {}
        for dataset_id, spec in (raw.get("datasets") or {}).items():
            spec = spec or {}
            dated = "years" in spec or "year" in spec
            if dated and "parts" in spec:
                sys.exit(f"datasets.yaml: {dataset_id} has 'parts' and 'years'/'year'; a part carries its own years")
            if "years" in spec:
                years = [str(y) for y in spec["years"]]
            elif "year" in spec:
                years = [str(spec["year"])]
            elif "parts" in spec:
                years = []
            else:
                sys.exit(f"datasets.yaml: {dataset_id} needs 'years', 'year' or 'parts'")
            if years != sorted(years):
                sys.exit(f"datasets.yaml: {dataset_id} years must be ascending, newest last")
            parts = load_parts(dataset_id, spec.get("parts")) if "parts" in spec else {}
            backfill = load_parts(dataset_id, spec.get("backfill")) if "backfill" in spec else {}
            if backfill:
                if "years" not in spec:
                    sys.exit(f"datasets.yaml: {dataset_id} has 'backfill', which needs 'years' (converter variants)")
                for part in backfill.values():
                    if not part.years:
                        sys.exit(f"datasets.yaml: {dataset_id}.backfill.{part.id} needs years")
                    if set(part.years) & set(years):
                        sys.exit(f"datasets.yaml: {dataset_id}.backfill.{part.id} repeats a year of {dataset_id} itself")
                filled = [y for part in backfill.values() for y in part.years]
                if len(filled) != len(set(filled)):
                    sys.exit(f"datasets.yaml: {dataset_id} backfills a year twice")
                years = sorted(years + filled)
            split = bool(spec.get("split_by_year"))
            if split and ("years" not in spec or backfill or parts):
                sys.exit(f"datasets.yaml: {dataset_id} split_by_year needs 'years' and no 'backfill' or 'parts'")
            if parts and not spec.get("title"):
                sys.exit(f"datasets.yaml: {dataset_id} has parts and needs a 'title'")
            if spec.get("title") and not parts:
                sys.exit(f"datasets.yaml: {dataset_id}: 'title' is for a parts collection; the converter titles the others")
            cli = spec.get("converter")
            if cli is not None and (not isinstance(cli, str) or parts):
                sys.exit(f"datasets.yaml: {dataset_id} 'converter' must be a fiboa-cli command, and not with 'parts'")
            hcat_names = spec.get("hcat_names") or {}
            if not isinstance(hcat_names, dict) or not all(isinstance(v, str) and v for v in hcat_names.values()):
                sys.exit(f"datasets.yaml: {dataset_id} hcat_names must map HCAT codes to names")
            if hcat_names and "parts" in spec:
                sys.exit(f"datasets.yaml: {dataset_id} 'hcat_names' is not applied to parts")
            boundaries = spec.get("boundaries")
            if boundaries not in BOUNDARIES:
                sys.exit(
                    f"datasets.yaml: {dataset_id} needs boundaries: {' | '.join(BOUNDARIES)}"
                )
            datasets[dataset_id] = Dataset(
                id=dataset_id,
                years=years,
                boundaries=boundaries,
                keywords=list(spec.get("keywords") or []),
                holds=spec.get("holds", "fields"),
                via=spec.get("via"),
                year_source=spec.get("year_source"),
                notes=spec.get("notes"),
                thumbnail=dict(spec.get("thumbnail") or {}),
                row_count_tolerance=spec.get("row_count_tolerance"),
                has_variants="years" in spec and not split,
                split_by_year=split,
                parts=parts,
                title=spec.get("title"),
                backfill=backfill,
                cli=cli,
                hcat_names={str(code): name for code, name in hcat_names.items()},
            )
        return cls(catalog=raw["catalog"], host=raw["host"], datasets=datasets)


def load_parts(dataset_id: str, raw: dict | None) -> dict[str, Part]:
    if not isinstance(raw, dict) or not raw:
        sys.exit(f"datasets.yaml: {dataset_id} parts must map converter ids to {{years, notes}}")
    parts = {}
    for part_id, spec in raw.items():
        spec = spec or {}
        unknown = set(spec) - PART_KEYS
        if unknown:
            sys.exit(f"datasets.yaml: {dataset_id}.{part_id} has unknown keys {sorted(unknown)}; a part takes {sorted(PART_KEYS)}")
        years = [str(y) for y in spec.get("years") or []]
        if years != sorted(years):
            sys.exit(f"datasets.yaml: {dataset_id}.{part_id} years must be ascending, newest last")
        parts[part_id] = Part(id=part_id, years=years, notes=spec.get("notes"))
    return parts


def publish_config() -> dict[str, str]:
    return load_config()


def glob_base(config: dict[str, str]) -> str:
    """S3 form of the public prefix, for globs (``*`` needs a listing, which
    plain https does not provide). Through the Source Cooperative proxy the
    bucket is the organization: s3://ftw/harmonized-field-data."""
    return config["write_prefix"].rstrip("/")


def duckdb_s3_setup(config: dict[str, str]) -> str:
    """The one DuckDB statement that makes the s3 globs resolve anonymously."""
    host = config.get("endpoint_url", "").replace("https://", "").replace("http://", "").rstrip("/")
    return (
        "INSTALL httpfs; LOAD httpfs;\n"
        f"CREATE SECRET sc (TYPE s3, PROVIDER config, ENDPOINT '{host}', URL_STYLE 'path', REGION '{config.get('region', 'us-west-2')}');"
    )


def staging_year_dir(dataset_id: str, year: str) -> Path:
    return STAGING_DIR / dataset_id / partition_dir(year)


def catalog_year_dir(dataset_id: str, year: str) -> Path:
    return CATALOG_DIR / dataset_id / partition_dir(year)


# A parts collection keeps one staged record per edition beside its file:
#   staging/<id>/year=<Y>/<part>-<Y>.parquet
#   staging/<id>/year=<Y>/<part>-<Y>.collection.json
#   staging/<id>/converters/<part>.json
#   staging/<id>/latest/<part>.parquet, staging/<id>/latest/<id>.pmtiles (all parts)
PART_STAC_SUFFIX = ".collection.json"


def staging_part_stac(dataset_id: str, part_id: str, year: str) -> Path:
    return staging_year_dir(dataset_id, year) / f"{file_stem(part_id, year)}{PART_STAC_SUFFIX}"


def staging_converter_meta(dataset_id: str, part_id: str | None = None) -> Path:
    if part_id is None:
        return STAGING_DIR / dataset_id / "converter.json"
    return STAGING_DIR / dataset_id / "converters" / f"{part_id}.json"


def staged_part_years(dataset_id: str, part_id: str) -> list[str]:
    """Years staged for a part, from its records under staging/<id>/year=*/."""
    pattern = re.compile(rf"^{re.escape(part_id)}-(\d{{4}}){re.escape(PART_STAC_SUFFIX)}$")
    years = []
    for path in (STAGING_DIR / dataset_id).glob(f"{PARTITION_KEY}=*/{part_id}-*{PART_STAC_SUFFIX}"):
        m = pattern.match(path.name)
        if m and path.parent.name == partition_dir(m.group(1)):
            years.append(m.group(1))
    return sorted(years)


def file_facts(path: Path) -> dict:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return {"file:size": path.stat().st_size, "file:checksum": "1220" + digest.hexdigest()}


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.rstrip() + "\n", encoding="utf-8")


# --- facts read from the data --------------------------------------------------


def duckdb_connect():
    import duckdb

    con = duckdb.connect()
    con.execute("INSTALL spatial; LOAD spatial;")
    # determination:datetime is a UTC timestamp; in the machine's zone, year() moves
    # a 1 January 00:00 date into the year before
    con.execute("SET TimeZone = 'UTC'")
    return con


def quote(path: Path | str) -> str:
    return "'" + str(path).replace("'", "''") + "'"


def parquet_row_count(path: Path) -> int:
    """Row count from the Parquet footer (no data pages are read)."""
    con = duckdb_connect()
    return int(con.execute(f"SELECT num_rows FROM parquet_file_metadata({quote(path)})").fetchone()[0])


def parquet_crs(path: Path) -> str | None:
    """``EPSG:<code>`` from the GeoParquet ``geo`` metadata, or None."""
    con = duckdb_connect()
    rows = con.execute(
        f"SELECT key, value FROM parquet_kv_metadata({quote(path)})"
    ).fetchall()
    for key, value in rows:
        if bytes(key).decode() == "geo":
            geo = json.loads(bytes(value).decode())
            col = geo["columns"][geo["primary_column"]]
            crs = col.get("crs")
            if crs is None:
                return "EPSG:4326"  # GeoParquet default
            ident = crs.get("id") or {}
            if ident.get("authority") and ident.get("code"):
                return f"{ident['authority']}:{ident['code']}"
            return None
    return None


COLLECTION_META_SKIP = {"schemas", "schemas:custom", "title", "description", "license", "provider", "attribution", "collection"}


def parquet_collection_properties(path: Path) -> dict:
    """Properties stored once for the whole file in the GeoParquet ``collection``
    metadata (vecorel hoists columns that are constant for every row, e.g.
    ``admin:country_code`` or ``crop:code_list``)."""
    con = duckdb_connect()
    rows = con.execute(f"SELECT key, value FROM parquet_kv_metadata({quote(path)})").fetchall()
    for key, value in rows:
        if bytes(key).decode() == "collection":
            meta = json.loads(bytes(value).decode())
            return {k: v for k, v in meta.items() if k not in COLLECTION_META_SKIP}
    return {}


def parquet_scan(path: Path | str) -> str:
    """``read_parquet`` over one file, or over a glob whose files may differ in columns."""
    if "*" in str(path):
        return f"read_parquet({quote(path)}, union_by_name = true)"
    return f"read_parquet({quote(path)})"


def determination_years(path: Path) -> list[tuple[str, int]]:
    """(year of ``determination:datetime``, rows) for a file, most rows first.

    A value that is the same for every row is stored once in the ``collection``
    metadata instead of as a column, so both places are read.
    """
    if "determination:datetime" in parquet_columns(path):
        con = duckdb_connect()
        rows = con.execute(
            f'SELECT CAST(year("determination:datetime") AS VARCHAR) AS y, count(*) FROM {parquet_scan(path)} '
            'WHERE "determination:datetime" IS NOT NULL GROUP BY y ORDER BY 2 DESC, 1 DESC'
        ).fetchall()
        return [(r[0], int(r[1])) for r in rows]
    value = parquet_collection_properties(path).get("determination:datetime")
    return [(str(value)[:4], parquet_row_count(path))] if value else []


def parquet_columns(path: Path | str) -> list[str]:
    con = duckdb_connect()
    rows = con.execute(f"DESCRIBE SELECT * FROM {parquet_scan(path)}").fetchall()
    return [r[0] for r in rows]


def column_stats(path: Path | str, column: str) -> dict | None:
    """count / min / quantiles for a numeric column, or None if absent."""
    if column not in parquet_columns(path):
        return None
    con = duckdb_connect()
    q = f'"{column}"'
    row = con.execute(
        f"SELECT count({q}), min({q}), max({q}), "
        f"quantile_cont({q}, 0.2), quantile_cont({q}, 0.4), quantile_cont({q}, 0.5), "
        f"quantile_cont({q}, 0.6), quantile_cont({q}, 0.8), quantile_cont({q}, 0.95) "
        f"FROM {parquet_scan(path)}"
    ).fetchone()
    return {
        "count": row[0],
        "min": row[1],
        "max": row[2],
        "p20": row[3],
        "p40": row[4],
        "p50": row[5],
        "p60": row[6],
        "p80": row[7],
        "p95": row[8],
    }


def hcat_crops(path: Path | str) -> list[tuple[str, str | None, int, float]]:
    """(hcat:code, hcat:name, feature count, area in m²) per crop, largest area first."""
    columns = parquet_columns(path)
    if "hcat:code" not in columns:
        return []
    con = duckdb_connect()
    area = 'sum("metrics:area")' if "metrics:area" in columns else "0"
    name = 'any_value("hcat:name")' if "hcat:name" in columns else "NULL"
    rows = con.execute(
        f'SELECT CAST("hcat:code" AS VARCHAR) AS c, {name}, count(*), {area} '
        f'FROM {parquet_scan(path)} WHERE "hcat:code" IS NOT NULL '
        f"GROUP BY c ORDER BY 4 DESC, 3 DESC"
    ).fetchall()
    return [(r[0], r[1], int(r[2]), float(r[3] or 0)) for r in rows]


def hcat_unmapped(path: Path | str) -> int | None:
    """Rows whose ``hcat:code`` is empty, or None if the column is absent.

    A reader filtering on crop is silently missing these, so every collection
    publishes the number rather than leaving it to be measured.
    """
    if "hcat:code" not in parquet_columns(path):
        return None
    con = duckdb_connect()
    return int(
        con.execute(
            'SELECT count(*) FROM ' + parquet_scan(path) + ' '
            'WHERE "hcat:code" IS NULL OR trim(CAST("hcat:code" AS VARCHAR)) = \'\''
        ).fetchone()[0]
    )


def hcat_groups(path: Path | str, digits: int = 6) -> list[tuple[str, int, float]]:
    """(group code prefix, feature count, area in m²) per HCAT group, largest first.

    The group is the first ``digits`` digits of the 10-digit ``hcat:code``.
    """
    columns = parquet_columns(path)
    if "hcat:code" not in columns:
        return []
    con = duckdb_connect()
    area = 'sum("metrics:area")' if "metrics:area" in columns else "0"
    rows = con.execute(
        f'SELECT substr(CAST("hcat:code" AS VARCHAR), 1, {digits}) AS g, count(*), {area} '
        f'FROM {parquet_scan(path)} WHERE "hcat:code" IS NOT NULL '
        f"GROUP BY g ORDER BY 3 DESC, 2 DESC"
    ).fetchall()
    return [(r[0], int(r[1]), float(r[2] or 0)) for r in rows]


def value_counts(path: Path | str, column: str, limit: int = 12) -> list[tuple[str, int]]:
    if column not in parquet_columns(path):
        return []
    con = duckdb_connect()
    rows = con.execute(
        f'SELECT CAST("{column}" AS VARCHAR), count(*) FROM {parquet_scan(path)} '
        f'WHERE "{column}" IS NOT NULL GROUP BY 1 ORDER BY 2 DESC LIMIT {int(limit)}'
    ).fetchall()
    return [(r[0], int(r[1])) for r in rows]


def humanize(name: str) -> str:
    """``winter_common_soft_wheat`` -> ``Winter common soft wheat``."""
    text = name.replace("_", " ").strip()
    return text[:1].upper() + text[1:]


def parse_link_str(value: str | None) -> tuple[str | None, str | None]:
    """``"Name <https://url>"`` -> (name, url); either may be None."""
    if not value:
        return None, None
    m = re.match(r"^\s*(.*?)\s*<\s*(https?://[^>\s]+)\s*>\s*$", value)
    if m:
        return (m.group(1) or None), m.group(2)
    if re.match(r"^https?://\S+$", value.strip()):
        return None, value.strip()
    return value.strip(), None


def fmt_int(n: int | float | None) -> str:
    return "—" if n is None else f"{int(n):,}"


def fmt_bytes(n: int | None) -> str:
    if n is None:
        return "—"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"
