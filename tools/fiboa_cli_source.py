#!/usr/bin/env python3
"""Print, as JSON, the git commit of the fiboa-cli that this interpreter imports.

Run with the Python interpreter that has fiboa-cli installed (build.py does
this through $FIBOA_PYTHON), so the catalog tooling itself never imports
fiboa-cli:

    python tools/fiboa_cli_source.py
    {"commit": "13b563f...", "dirty": false, "tags": []}

The commit comes from the git checkout the package is imported from (an
editable install or ``FIBOA_CMD`` running a checkout), else from the
``direct_url.json`` pip records for an install from a git URL. ``dirty`` is
set by uncommitted changes to tracked files and by untracked files in the
package (a new converter not yet committed). ``tags`` are the tags on the
commit, so a checkout of a release can be told from one past it.

A copy installed from a local directory has no commit to record (the
directory may have moved on since): it prints ``{"local": true}``. A release
installed from PyPI prints ``{}``. When the package sits in a git work tree
but git cannot be asked (not on PATH, an unsafe directory), a warning goes to
stderr and the output is ``{}``.

Only the standard library: fiboa_cli is located, never imported.
"""
from __future__ import annotations

import importlib.metadata
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path


class GitError(Exception):
    pass


def git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    try:
        # English messages, since "did not match" below is matched as text.
        env = {**os.environ, "LC_ALL": "C"}
        return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, env=env)
    except OSError as exc:
        raise GitError(f"cannot run git: {exc}") from exc


def git_out(cwd: Path, *args: str) -> str:
    result = git(cwd, *args)
    if result.returncode != 0:
        raise GitError(f"git {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout.strip()


def in_work_tree(path: Path) -> bool:
    return any((parent / ".git").exists() for parent in (path, *path.parents))


def from_checkout(package: Path) -> dict:
    """The commit of the checkout ``package`` is tracked in, or {}.

    Tracked, not merely inside a work tree: an environment under another
    repository (this one's .pixi/) is inside its work tree but ignored by it.
    """
    if not in_work_tree(package):
        return {}
    try:
        tracked = git(package, "ls-files", "--error-unmatch", "__init__.py")
        if tracked.returncode != 0:
            if "did not match" in tracked.stderr:
                return {}
            raise GitError(tracked.stderr.strip())
        commit = git_out(package, "rev-parse", "HEAD")
        changed = git_out(package, "status", "--porcelain", "--untracked-files=no")
        untracked = git_out(package, "ls-files", "--others", "--exclude-standard", "--", ".")
        tags = git_out(package, "tag", "--points-at", "HEAD").split()
    except GitError as exc:
        print(f"warning: {package} is in a git work tree, but git failed ({exc}); recording no commit", file=sys.stderr)
        return {}
    return {"commit": commit, "dirty": bool(changed or untracked), "tags": tags}


def from_direct_url() -> dict:
    """What pip recorded about where it installed fiboa-cli from (PEP 610), or {}."""
    try:
        text = importlib.metadata.distribution("fiboa-cli").read_text("direct_url.json")
    except importlib.metadata.PackageNotFoundError:
        return {}
    direct = json.loads(text) if text else {}
    vcs = direct.get("vcs_info", {})
    if vcs.get("vcs") == "git" and vcs.get("commit_id"):
        return {"commit": vcs["commit_id"], "dirty": False, "tags": []}
    if "dir_info" in direct:
        print(f"warning: fiboa-cli was installed from {direct.get('url')}, a copy without a commit; recording it as local", file=sys.stderr)
        return {"local": True}
    return {}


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
