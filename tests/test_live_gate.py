#!/usr/bin/env python3
"""The pre-publish live gate (tools/live_gate.py) and how publish.py uses it.

No network: rashid's report is faked. Checks the exemption table in
docs/conformance.md, how findings are judged, which collections a publish
touches, the scoped copy of the catalog, and that publish.py refuses to upload
when the gate fails.

Run: python3 tests/test_live_gate.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import live_gate  # noqa: E402
import publish  # noqa: E402

errors: list[str] = []


def check(condition: bool, message: str) -> None:
    if not condition:
        errors.append(message)


def write(path: Path, text: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def schema_finding(cid: str, difference: str, severity: str = "error") -> dict:
    return {
        "rule_id": "PTL-DAT-014",
        "severity": severity,
        "path": f"{cid}/collection.json",
        "message": f"partition file 'harmonized-field-data/{cid}/year=2024/{cid}-2024.parquet' does not "
        f"share 'harmonized-field-data/{cid}/year=2015/{cid}-2015.parquet's Parquet schema: {difference}",
    }


SIZE = {
    "rule_id": "PTL-LIV-002",
    "severity": "error",
    "path": "at/collection.json",
    "message": "asset 'data': HEAD Content-Length 1 does not match the declared file:size 2",
}

# --- the exemption table in docs/conformance.md --------------------------
exemptions = live_gate.load_exemptions()
check("typology" in exemptions.get("be_vlg", set()), "be_vlg typology is not exempt")
check({"collection", "determination:datetime"} <= exemptions.get("at", set()), "at's two columns are not exempt")
check(
    {"anc", "ot_nat_area", "collection"} <= exemptions.get("hr", set()),
    "hr's rows are not merged into one set",
)
catalog_dir = ROOT / publish.load_config()["publish_dir"]
for cid in exemptions:
    check((catalog_dir / cid / "collection.json").is_file(), f"exemption for {cid}, which is no collection")

with tempfile.TemporaryDirectory() as tmp:
    doc = write(Path(tmp) / "conformance.md", "| `at` | `x` | 2020 | why |\n")
    try:
        live_gate.load_exemptions(doc)
        errors.append("a document without markers loaded")
    except live_gate.GateError:
        pass
    write(doc, f"{live_gate.BEGIN}\n| Collection | Columns |\n|---|---|\n{live_gate.END}\n")
    try:
        live_gate.load_exemptions(doc)
        errors.append("an empty table loaded")
    except live_gate.GateError:
        pass

# --- the columns a PTL-DAT-014 message names ------------------------------
message = schema_finding("hr", "missing column(s) ['collection'], extra column(s) ['anc', 'rp']")["message"]
check(live_gate.schema_columns(message) == {"collection", "anc", "rp"}, "missing and extra not both read")
typed = schema_finding("at", "column 'id' is string, expected int64")["message"]
check(live_gate.schema_columns(typed) is None, "a type difference named columns")

# --- judging findings ----------------------------------------------------
listed = {"at": {"collection", "determination:datetime"}}
findings = [
    schema_finding("at", "extra column(s) ['collection', 'determination:datetime']"),  # exempt
    schema_finding("at", "extra column(s) ['collection', 'flik']"),  # flik is not listed
    schema_finding("at", "column 'id' is string, expected int64"),  # a type is never exempt
    schema_finding("nl", "extra column(s) ['collection']"),  # listed for at, not nl
    schema_finding("at", "extra column(s) ['flik']", severity="warning"),  # not an error
    SIZE,
    {"rule_id": "PTL-FIL-001", "severity": "error", "path": "at/collection.json", "message": "x"},
]
blocking, exempt = live_gate.judge(findings, listed)
check(exempt == findings[:1], f"exempt: {exempt}")
check(blocking == [findings[1], findings[2], findings[3], SIZE], f"blocking: {blocking}")

# a probe that failed is a warning in rashid; the gate must not read it as a pass
unchecked = [
    {"rule_id": "PTL-LIV-000", "severity": "warning", "path": ".", "message": "probe failed"},
    {"rule_id": "PTL-DAT-000", "severity": "warning", "path": "at/collection.json", "message": "partition:glob: denied"},
    {"rule_id": "PTL-DAT-000", "severity": "info", "path": "at/collection.json", "message": "a note"},
]
blocking, _ = live_gate.judge(unchecked, listed)
check(blocking == unchecked[:2], f"unchecked: {blocking}")

# --- which collections a publish touches ---------------------------------
with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp) / "catalog"
    write(base / "at/collection.json")
    write(base / "nl/collection.json")
    keys = [
        "harmonized-field-data/catalog.json",
        "harmonized-field-data/README.md",
        "harmonized-field-data/at/year=2025/at-2025.json",
        "harmonized-field-data/at/README.md",
        "harmonized-field-data/gone/collection.json",
    ]
    touched = live_gate.touched_collections(keys, "harmonized-field-data", base)
    check(touched == ["at"], f"touched: {touched}")
    check(live_gate.touched_collections(["nl/styles/x.json"], "", base) == ["nl"], "no prefix")

# --- the scoped copy of the catalog --------------------------------------
with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp) / "catalog"
    root = {
        "type": "Catalog",
        "links": [
            {"rel": "root", "href": "./catalog.json"},
            {"rel": "child", "href": "./at/collection.json"},
            {"rel": "child", "href": "./nl/collection.json"},
            {"rel": "license", "href": "https://example.invalid"},
        ],
    }
    write(base / "catalog.json", json.dumps(root))
    write(base / "at/collection.json", "{}")
    write(base / "at/year=2025/at-2025.json", "{}")
    data = write(Path(tmp) / "staging/at/year=2025/at-2025.parquet", "bytes")
    os.symlink(data, base / "at/year=2025/at-2025.parquet")
    write(base / "nl/collection.json", "{}")
    tree = live_gate.scoped_tree(base, ["at"], Path(tmp) / "scoped")
    links = json.loads((tree / "catalog.json").read_text())["links"]
    check([link["href"] for link in links] == ["./catalog.json", "./at/collection.json", "https://example.invalid"], f"links: {links}")
    check((tree / "at/year=2025/at-2025.json").is_file(), "item not copied")
    check(not (tree / "at/year=2025/at-2025.parquet").exists(), "data symlink copied")
    check(not (tree / "nl").exists(), "an untouched collection copied")
    try:
        live_gate.scoped_tree(base, ["gone"], Path(tmp) / "scoped2")
        errors.append("a missing collection was copied")
    except live_gate.GateError:
        pass

    # --- check(): the exit status, with rashid faked -----------------------
    doc = write(Path(tmp) / "conformance.md", f"{live_gate.BEGIN}\n| `at` | `collection` | 2018– | why |\n{live_gate.END}\n")
    real_run = live_gate.run_rashid
    try:
        live_gate.run_rashid = lambda tree, base_url: [schema_finding("at", "extra column(s) ['collection']")]
        check(live_gate.check(["at"], "https://example.invalid", base, doc) == 0, "an exempt finding blocked")
        live_gate.run_rashid = lambda tree, base_url: [SIZE]
        check(live_gate.check(["at"], "https://example.invalid", base, doc) == 1, "a size mismatch passed")
    finally:
        live_gate.run_rashid = real_run

    # --- run_rashid(): reading rashid's report ------------------------------
    import subprocess

    def fake_run(stdout, returncode=1):
        def run(cmd, capture_output, text, timeout):
            return subprocess.CompletedProcess(cmd, returncode, stdout=stdout, stderr="")
        return run

    real_which, real_run_proc = live_gate.shutil.which, live_gate.subprocess.run
    report = {"validator": {"passes": ["structural", "data", "live"]}, "findings": [SIZE]}
    try:
        live_gate.shutil.which = lambda name: "/usr/bin/rashid"
        live_gate.subprocess.run = fake_run(json.dumps(report))
        check(live_gate.run_rashid(tree, "https://example.invalid") == [SIZE], "findings of a failing run lost")
        for stdout, why in [
            ("Traceback ...", "no JSON"),
            (json.dumps({"validator": {"passes": ["data", "live"]}}), "no findings list"),
            (json.dumps({"validator": {"passes": ["structural", "data"]}, "findings": []}), "no live pass"),
        ]:
            live_gate.subprocess.run = fake_run(stdout)
            try:
                live_gate.run_rashid(tree, "https://example.invalid")
                errors.append(f"a report with {why} passed")
            except live_gate.GateError:
                pass

        def timeout(cmd, capture_output, text, timeout):
            raise subprocess.TimeoutExpired(cmd, timeout)

        live_gate.subprocess.run = timeout
        try:
            live_gate.run_rashid(tree, "https://example.invalid")
            errors.append("a timeout passed")
        except live_gate.GateError:
            pass
    finally:
        live_gate.shutil.which, live_gate.subprocess.run = real_which, real_run_proc

    try:
        live_gate.shutil.which = lambda name: None
        live_gate.run_rashid(tree, "https://example.invalid")
        errors.append("ran without rashid")
    except live_gate.GateError:
        pass
    finally:
        live_gate.shutil.which = real_which


# --- publish.py refuses to upload when the gate fails --------------------
class FakeClient:
    def __init__(self):
        self.keys = []

    def upload_file(self, local, bucket, key, ExtraArgs=None):  # noqa: N803 - boto3's name
        self.keys.append(key)

    def put_object(self, Bucket, Key, Body, ContentType):  # noqa: N803 - boto3's names
        self.keys.append(Key)


def run_publish(argv: list[str], gate_result) -> tuple[int, FakeClient, list]:
    """publish.main() over one changed item of `at`, with the bucket and the gate faked."""
    client = FakeClient()
    gated: list = []
    saved = (sys.argv, publish.collect_uploads, publish.remote_index, publish.s3_client, live_gate.check)

    def fake_check(ids, public_base, base):
        gated.append(ids)
        if isinstance(gate_result, Exception):
            raise gate_result
        return gate_result

    item = catalog_dir / "at" / "collection.json"
    try:
        sys.argv = ["publish.py", *argv]
        publish.collect_uploads = lambda config: [
            publish.Upload(item, "harmonized-field-data/at/collection.json", "application/json")
        ]
        publish.remote_index = lambda bucket, prefix, config=None: {}
        publish.s3_client = lambda config: client
        live_gate.check = fake_check
        return publish.main(), client, gated
    finally:
        sys.argv, publish.collect_uploads, publish.remote_index, publish.s3_client, live_gate.check = saved


status, client, gated = run_publish(["--confirm"], 1)
check(status == 1 and not client.keys, "published although the gate failed")
check(gated == [["at"]], f"gate ran on {gated}")
status, client, _ = run_publish(["--confirm"], live_gate.GateError("no rashid"))
check(status == 1 and not client.keys, "published although the gate could not run")
status, client, _ = run_publish(["--confirm"], 0)
check(status == 0 and client.keys == ["harmonized-field-data/at/collection.json"], "a passing gate blocked")
status, client, gated = run_publish(["--confirm", "--no-live-gate"], 1)
check(status == 0 and client.keys and not gated, "--no-live-gate still gated")
status, client, gated = run_publish([], 1)
check(status == 0 and not client.keys and not gated, "the dry run ran the gate or uploaded")

if errors:
    for e in errors:
        print(f"FAIL  {e}")
    raise SystemExit(1)
print("OK: live gate")
