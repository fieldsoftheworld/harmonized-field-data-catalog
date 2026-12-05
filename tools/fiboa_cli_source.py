#!/usr/bin/env python3
"""Print, as JSON, the git commit of the fiboa-cli that this interpreter imports.

Run with the Python interpreter that has fiboa-cli installed (build.py does
this through $FIBOA_PYTHON), so the catalog tooling itself never imports
fiboa-cli:

    python tools/fiboa_cli_source.py
    {"commit": "13b563f...", "dirty": false, "tags": []}

The commit comes from the git checkout the package is imported from (an
editable install or ``FIBOA_CMD`` running a checkout), else from the
``direct_url.json`` pip records for an install from a git URL. A release
installed from PyPI has neither, and prints ``{}``. ``tags`` are the tags on
the commit, so a checkout of a release can be told from one past it.

Only the standard library: fiboa_cli is located, never imported.
"""
from __future__ import annotations

import importlib.metadata
import importlib.util
import json
import subprocess
import sys
from pathlib import Path


def git(cwd: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    except OSError:
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def from_checkout(package: Path) -> dict:
    """The commit of the checkout ``package`` is tracked in, or {}.

    Tracked, not merely inside a work tree: an environment under another
    repository (this one's .pixi/) is inside its work tree but ignored by it.
    """
    if git(package, "ls-files", "--error-unmatch", "__init__.py") is None:
        return {}
    commit = git(package, "rev-parse", "HEAD")
    if not commit:
        return {}
    dirty = bool(git(package, "status", "--porcelain", "--untracked-files=no"))
    tags = (git(package, "tag", "--points-at", "HEAD") or "").split()
    return {"commit": commit, "dirty": dirty, "tags": tags}


def from_direct_url() -> dict:
    """The commit pip recorded for an install from a git URL (PEP 610), or {}."""
    try:
        text = importlib.metadata.distribution("fiboa-cli").read_text("direct_url.json")
    except importlib.metadata.PackageNotFoundError:
        return {}
    vcs = json.loads(text).get("vcs_info", {}) if text else {}
    if vcs.get("vcs") != "git" or not vcs.get("commit_id"):
        return {}
    return {"commit": vcs["commit_id"], "dirty": False, "tags": []}


def main() -> int:
    spec = importlib.util.find_spec("fiboa_cli")
    if spec is None or not spec.origin:
        print("fiboa_cli is not importable by this interpreter", file=sys.stderr)
        return 1
    source = from_checkout(Path(spec.origin).parent) or from_direct_url()
    json.dump(source, sys.stdout)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
