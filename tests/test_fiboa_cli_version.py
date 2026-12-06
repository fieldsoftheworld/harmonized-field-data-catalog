#!/usr/bin/env python3
"""A build from an unreleased fiboa-cli records its commit in processing:software.

Checks, on fake fiboa-cli installs in a temp tree (no fiboa-cli needed):

- tools/fiboa_cli_source.py finds the commit of a git checkout, says when it
  has uncommitted changes or untracked files in the package and which tags it
  carries, and warns when git fails there; marks a copy installed from a
  directory as local; finds the commit pip
  recorded for an install from a git URL; and reports nothing for a release,
  nor for a package that sits, ignored, inside another repository (a .pixi
  environment in this one);
- build.software_version() keeps a release's version and a clean checkout of
  the release tag as they are, and appends ``+g<commit>`` (``.dirty``) otherwise;
- build.describe() writes that version into the staged collection.json.

Run: python tests/test_fiboa_cli_version.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import build  # noqa: E402

errors: list[str] = []
SOURCE = ROOT / "tools" / "fiboa_cli_source.py"
SHA = "13b563fbabdd038042aee20cdd04be3de41b76f2"


def check(ok: bool, what: str) -> None:
    if not ok:
        errors.append(what)


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false", "-C", str(cwd), *args],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def run_source(pythonpath: Path, **env) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-s", str(SOURCE)], capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(pythonpath), **env}, check=True)


def source(pythonpath: Path) -> dict:
    """What fiboa_cli_source.py prints for an interpreter that imports fiboa_cli from ``pythonpath``."""
    return json.loads(run_source(pythonpath).stdout)


def package(parent: Path) -> Path:
    pkg = parent / "fiboa_cli"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("raise ImportError('located, never imported')\n")
    return pkg


def dist_info(site: Path, direct_url: dict | None) -> None:
    info = site / "fiboa_cli-0.30.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: fiboa-cli\nVersion: 0.30.0\n")
    if direct_url is not None:
        (info / "direct_url.json").write_text(json.dumps(direct_url))


# -- software_version
v = build.software_version
check(v("0.30.0", {}) == "0.30.0", "a release changed")
check(v("0.30.0", {"commit": SHA, "dirty": False, "tags": []}) == "0.30.0+g13b563fbabdd", "a checkout past the release")
check(v("0.30.0", {"commit": SHA, "dirty": True, "tags": []}) == "0.30.0+g13b563fbabdd.dirty", "a checkout with uncommitted changes")
check(v("0.30.0", {"commit": SHA, "dirty": False, "tags": ["v0.30.0"]}) == "0.30.0", "a clean checkout of the release tag")
check(v("0.30.0", {"commit": SHA, "dirty": True, "tags": ["v0.30.0"]}) == "0.30.0+g13b563fbabdd.dirty", "a changed checkout of the release tag")
check(v("0.30.0", {"commit": SHA, "dirty": False, "tags": ["v0.29.0"]}) == "0.30.0+g13b563fbabdd", "another tag counts as the release")
check(v("0.30.0", {"local": True}) == "0.30.0+local", "a copy installed from a directory")
check(v("0.30.1.dev3+g13b563f", {"commit": SHA, "dirty": False, "tags": []}) == "0.30.1.dev3+g13b563f", "a version that names its commit")

tmp = Path(tempfile.mkdtemp())
try:
    # -- a git checkout of fiboa-cli
    checkout = tmp / "cli"
    pkg = package(checkout)
    git(checkout, "init", "-q")
    git(checkout, "add", ".")
    git(checkout, "commit", "-q", "-m", "init")
    head = git(checkout, "rev-parse", "HEAD")
    found = source(checkout)
    check(found == {"commit": head, "dirty": False, "tags": []}, f"checkout: {found}")
    git(checkout, "tag", "v0.30.0")
    check(source(checkout).get("tags") == ["v0.30.0"], "the tag on the checkout")
    (pkg / "__init__.py").write_text("# changed\n")
    check(source(checkout).get("dirty") is True, "uncommitted changes are not seen")
    (pkg / "__init__.py").write_text("raise ImportError\n")
    git(checkout, "checkout", "-q", "--", ".")
    (checkout / "untracked.txt").write_text("x")
    check(source(checkout).get("dirty") is False, "an untracked file outside the package makes the checkout dirty")
    (pkg / "new_converter.py").write_text("x")
    check(source(checkout).get("dirty") is True, "an untracked file in the package (a new converter) is not seen")
    (pkg / "new_converter.py").unlink()

    # git that cannot be run is reported, not taken for a release
    no_git = tmp / "no-git"
    no_git.mkdir()
    result = run_source(checkout, PATH=str(no_git))
    check(json.loads(result.stdout) == {} and "warning:" in result.stderr and "git failed" in result.stderr, f"git missing: {result.stdout!r} {result.stderr!r}")
    check(run_source(checkout).stderr == "", "a warning for a working checkout")

    # -- a release installed into an environment that lives, ignored, inside another repository
    repo = tmp / "catalog"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / ".gitignore").write_text(".pixi/\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "init")
    site = repo / ".pixi" / "site-packages"
    package(site)
    dist_info(site, None)
    found = source(site)
    check(found == {}, f"a release inside another repository takes that repository's commit: {found}")

    # -- installs outside any repository
    for name, direct_url, expected in (
        ("release", None, {}),
        ("git-url", {"url": "https://github.com/fiboa/cli", "vcs_info": {"vcs": "git", "commit_id": SHA}}, {"commit": SHA, "dirty": False, "tags": []}),
        ("archive", {"url": "https://example.org/cli.zip", "archive_info": {}}, {}),
        ("directory", {"url": "file:///src/cli", "dir_info": {}}, {"local": True}),
    ):
        site = tmp / name
        package(site)
        dist_info(site, direct_url)
        found = source(site)
        check(found == expected, f"{name} install: {found}")

    # -- describe() records the commit of the checkout in use
    stac_file, parquet = tmp / "stage" / "collection.json", tmp / "stage" / "xx.parquet"
    parquet.parent.mkdir()
    parquet.write_bytes(b"PAR1")

    def fake_run(cmd, **kwargs):  # fiboa create-stac-collection
        stac_file.write_text(json.dumps({"id": "xx", "assets": {"data": {"href": "x", "processing:software": {"fiboa-cli": "0.30.0", "vecorel-cli": "0.4.4"}}}}))

    build.run = fake_run
    build.FIBOA_PYTHON = [sys.executable, "-s"]
    os.environ["PYTHONPATH"] = str(checkout)
    git(checkout, "tag", "-d", "v0.30.0")
    build.fiboa_cli_source.cache_clear()
    build.describe("xx", parquet, None, stac_file)
    software = json.loads(stac_file.read_text())["assets"]["data"]["processing:software"]
    check(software == {"fiboa-cli": f"0.30.0+g{head[:12]}", "vecorel-cli": "0.4.4"}, f"describe: {software}")
finally:
    if not os.environ.get("KEEP_TMP"):
        shutil.rmtree(tmp, ignore_errors=True)
    else:
        print(f"kept {tmp}")

if errors:
    print("\n".join(f"error  {e}" for e in errors))
    raise SystemExit(1)
print("OK: an unreleased fiboa-cli build records its commit")
