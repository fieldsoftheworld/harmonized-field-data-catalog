#!/usr/bin/env python3
"""Check the staged metadata against the live bucket before it is published.

``tools/publish.py --confirm`` runs this before it uploads anything, for the
collections whose metadata it is about to upload. It runs rashid's data and
live passes and refuses on two rules the repository gates cannot see, because
they need the bytes in the bucket:

- ``PTL-LIV-002``: an asset's ``file:size`` differs from the Content-Length the
  bucket serves, e.g. data uploaded without the metadata built with it;
- ``PTL-DAT-014``: the partition files of one collection differ in their
  Parquet schema, except where ``docs/conformance.md`` lists the columns as
  known to differ by edition (the table between the ``partition-schemas``
  markers). That table is the only list; this script reads it from there.
  It waives a column for every edition of the collection: the years in the
  table are not checked. rashid reports the column difference first and then
  no type change of the same file, so neither is a column whose type changed
  in an edition that also differs in its columns.

It also refuses when a check could not run (``PTL-LIV-000`` or ``PTL-DAT-000``
at warning or error, or the data or live pass missing from the report), so a
failed probe does not read as a pass.

What is checked is the metadata in ``catalog/``, the version about to be
published, not the one already in the bucket: the gate copies the root catalog
and the touched collections' files into a temporary tree and points rashid's
``--live-base-url`` at the public base. A data upload that the new metadata
describes therefore passes, and one it does not describe fails. Data files are
symlinks into ``staging/`` and are left out of the copy, so no local bytes are
read: the sizes come from HEAD requests to the bucket, the schemas from the
footers of the partition files the bucket glob lists. Findings of other rules
(e.g. documents not yet in the bucket) are not gated here.

Only the collections whose metadata publish.py uploads are checked: data
uploaded without new metadata is caught the next time that collection's
metadata is published, or by ``python tools/live_gate.py <id>``.

    python tools/live_gate.py at be_vlg   # check these collections
    python tools/live_gate.py --all       # the whole catalog
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFORMANCE_DOC = ROOT / "docs" / "conformance.md"
GATED_RULES = ("PTL-LIV-002", "PTL-DAT-014")
# A check that could not run, reported as a warning; the gate cannot pass on it.
UNCHECKED_RULES = ("PTL-LIV-000", "PTL-DAT-000")
REQUIRED_PASSES = ("data", "live")
SCHEMA_RULE = "PTL-DAT-014"
BEGIN = "<!-- partition-schemas:begin -->"
END = "<!-- partition-schemas:end -->"
RASHID_TIMEOUT = 3 * 60 * 60

_CODE = re.compile(r"`([^`]+)`")
_COLUMN_LIST = re.compile(r"(?:missing|extra) column\(s\) \[([^\]]*)\]")


class GateError(Exception):
    """The gate could not run, so it cannot say the publish is safe."""


def load_exemptions(path: Path = CONFORMANCE_DOC) -> dict[str, set[str]]:
    """Collection id -> the columns its editions may differ in.

    Read from the table rows between the markers: the first cell names the
    collection, the second its columns, each in backticks.
    """
    text = path.read_text(encoding="utf-8")
    if text.count(BEGIN) != 1 or text.count(END) != 1:
        raise GateError(f"{path.name} needs one {BEGIN} and one {END}")
    section = text.split(BEGIN, 1)[1].split(END, 1)[0]
    exemptions: dict[str, set[str]] = {}
    for line in section.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) < 2 or not line.lstrip().startswith("|"):
            continue
        ids = _CODE.findall(cells[0])
        columns = _CODE.findall(cells[1])
        if len(ids) == 1 and columns:
            exemptions.setdefault(ids[0], set()).update(columns)
    if not exemptions:
        raise GateError(f"no exemption rows between the markers in {path.name}")
    return exemptions


def schema_columns(message: str) -> set[str] | None:
    """The columns a PTL-DAT-014 message names, or None if it names none.

    rashid reports missing and extra columns against the first partition, or a
    column whose type differs; a type difference names no column list and is
    never exempt.
    """
    lists = _COLUMN_LIST.findall(message)
    if not lists:
        return None
    return {name.strip().strip("'\"") for group in lists for name in group.split(",") if name.strip()}


def collection_of(finding: dict) -> str | None:
    """The collection a finding is in, from its path relative to the catalog."""
    parts = Path(str(finding.get("path", ""))).parts
    return parts[0] if len(parts) > 1 else None


def is_exempt(finding: dict, exemptions: dict[str, set[str]]) -> bool:
    if finding.get("rule_id") != SCHEMA_RULE:
        return False
    columns = schema_columns(str(finding.get("message", "")))
    allowed = exemptions.get(collection_of(finding) or "", set())
    return bool(columns) and columns <= allowed


def judge(findings: list[dict], exemptions: dict[str, set[str]]) -> tuple[list[dict], list[dict]]:
    """(blocking, exempt) among the error findings of the gated rules, and the
    findings of checks that could not run."""
    gated = [
        f for f in findings
        if (f.get("rule_id") in GATED_RULES and f.get("severity") == "error")
        or (f.get("rule_id") in UNCHECKED_RULES and f.get("severity") in ("warning", "error"))
    ]
    exempt = [f for f in gated if is_exempt(f, exemptions)]
    return [f for f in gated if f not in exempt], exempt


def touched_collections(keys: list[str], prefix: str, base: Path) -> list[str]:
    """Collections (directories with a collection.json) that the object keys fall in."""
    ids = set()
    for key in keys:
        rel = key[len(prefix) + 1:] if prefix and key.startswith(prefix + "/") else key
        first = rel.split("/", 1)[0]
        if "/" in rel and (base / first / "collection.json").is_file():
            ids.add(first)
    return sorted(ids)


def scoped_tree(base: Path, ids: list[str], dest: Path) -> Path:
    """A copy of the catalog holding only the collections ``ids``, without data files.

    The root catalog keeps its links except the children not in ``ids``; each
    collection keeps every regular file and drops the symlinks into staging/.
    """
    catalog = json.loads((base / "catalog.json").read_text(encoding="utf-8"))
    keep = set(ids)
    links = []
    for link in catalog.get("links", []):
        if link.get("rel") == "child":
            child = Path(str(link.get("href", ""))).parts
            child = [p for p in child if p != "."]
            if not child or child[0] not in keep:
                continue
        links.append(link)
    catalog["links"] = links
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "catalog.json").write_text(json.dumps(catalog, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for cid in ids:
        source = base / cid
        if not (source / "collection.json").is_file():
            raise GateError(f"{cid} is not a collection in {base}")
        for path in source.rglob("*"):
            if path.is_symlink() or not path.is_file():
                continue
            target = dest / path.relative_to(base)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
    return dest


def run_rashid(tree: Path, public_base: str) -> list[dict]:
    """rashid's findings for ``tree`` with the data and live passes against ``public_base``."""
    if shutil.which("rashid") is None:
        raise GateError("rashid is not installed (pixi run, or pip install the pinned version)")
    cmd = ["rashid", "check", str(tree), "--data", "--live", "--live-base-url", public_base, "--json", "--all"]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=RASHID_TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        raise GateError(f"rashid did not finish in {RASHID_TIMEOUT} s") from exc
    try:
        report = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        tail = (result.stderr or result.stdout).strip()[-500:]
        raise GateError(f"rashid produced no JSON report (exit {result.returncode}): {tail}") from exc
    if not isinstance(report, dict) or not isinstance(report.get("findings"), list):
        raise GateError(f"rashid's report has no findings list (exit {result.returncode})")
    passes = (report.get("validator") or {}).get("passes", [])
    missing = [name for name in REQUIRED_PASSES if name not in passes]
    if missing:
        raise GateError(f"rashid did not run the {' and '.join(missing)} pass")
    return report["findings"]


def check(ids: list[str], public_base: str, base: Path, doc: Path = CONFORMANCE_DOC) -> int:
    """Run the gate for ``ids``; print what it found and return 0 when nothing blocks."""
    exemptions = load_exemptions(doc)
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="live-gate-") as tmp:
        tree = scoped_tree(base, ids, Path(tmp) / "catalog")
        findings = run_rashid(tree, public_base)
    blocking, exempt = judge(findings, exemptions)
    took = time.monotonic() - started
    print(f"live gate: {len(ids)} collection(s) against {public_base} in {took:.0f} s")
    if exempt:
        print(f"  {len(exempt)} known partition schema difference(s) waived, see docs/conformance.md")
    for finding in blocking:
        print(f"  error  {finding.get('rule_id')}  {finding.get('path', '?')}: {finding.get('message')}")
    if blocking:
        print(f"live gate: {len(blocking)} blocking error(s)")
        return 1
    print("live gate: OK")
    return 0


def main() -> int:
    from publish import load_config

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("collections", nargs="*")
    parser.add_argument("--all", action="store_true", help="every collection in the catalog")
    args = parser.parse_args()
    config = load_config()
    base = ROOT / config["publish_dir"]
    ids = sorted(p.parent.name for p in base.glob("*/collection.json")) if args.all else args.collections
    if not ids:
        parser.error("name a collection, or pass --all")
    try:
        return check(ids, config["public_base"], base)
    except GateError as exc:
        print(f"live gate could not run: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
