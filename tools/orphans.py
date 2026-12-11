#!/usr/bin/env python3
"""List the objects in the bucket that the catalog neither publishes nor links.

Publishing never deletes, so a replaced file stays behind: the tiles of an
edition that is no longer the newest, a part that left a collection. This lists
what is left over; it reads the bucket and changes nothing.

An object is expected when it is

- a file ``publish.py`` uploads from ``catalog/``,
- the target of an ``href`` in a JSON file under ``catalog/``, or
- ``<id>/latest/<part>.parquet`` of a collection with ``parts``, which the
  documentation names without a link.

Everything else is listed, with its size. Not all of it is stale: objects that
were put next to the catalog by hand (a demo, an overview) show up too. Look at
each before removing it, by hand.

    python tools/orphans.py
"""
from __future__ import annotations

import json
import posixpath
import sys
from pathlib import Path

from common import Manifest
from publish import ROOT, collect_uploads, load_config, remote_index, split_s3_uri


def hrefs(node):
    """Every ``href`` value in a JSON document."""
    if isinstance(node, dict):
        if isinstance(node.get("href"), str):
            yield node["href"]
        for value in node.values():
            yield from hrefs(value)
    elif isinstance(node, list):
        for value in node:
            yield from hrefs(value)


def expected_keys(config: dict[str, str], manifest: Manifest, root: Path = ROOT) -> set[str]:
    _, prefix = split_s3_uri(config["write_prefix"])
    public = config["public_base"].rstrip("/") + "/"
    base = root / config["publish_dir"]
    rels = set()
    for path in base.rglob("*.json"):
        folder = path.parent.relative_to(base).as_posix()
        for href in hrefs(json.loads(path.read_text())):
            if href.startswith(public):
                rels.add(href[len(public):])
            elif "://" not in href:
                rels.add(posixpath.normpath(posixpath.join(folder, href)))
    for ds in manifest.datasets.values():
        rels.update(f"{ds.id}/latest/{part}.parquet" for part in ds.parts)
    keys = {f"{prefix}/{rel}" if prefix else rel for rel in rels}
    return keys | {u.key for u in collect_uploads(config, root)}


def main() -> int:
    config = load_config()
    bucket, prefix = split_s3_uri(config["write_prefix"])
    index = remote_index(bucket, prefix, config)
    if not index:
        print("the bucket could not be listed, so nothing can be said")
        return 1
    orphans = sorted(set(index) - expected_keys(config, Manifest.load()))
    print(f"{len(index)} object(s) under s3://{bucket}/{prefix}, {len(orphans)} neither published nor linked")
    for key in orphans:
        print(f"  {index[key][0] / 1e6:10.1f} MB  {key}")
    if orphans:
        print(f"  {sum(index[key][0] for key in orphans) / 1e9:10.2f} GB in total")
    print("nothing was changed; this never deletes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
