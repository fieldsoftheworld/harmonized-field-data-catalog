#!/usr/bin/env python3
"""Sync the published directory to object storage, 1:1.

``catalog/`` *is* the published catalog: everything under it is published, and
nothing outside it ever is. That boundary is the whole publish contract, and it
is enforced structurally — this script walks ``publish_dir`` and has no flag,
argument, or config key that widens the walk. Config lives in
``catalog.publish.yaml``.

    python3 tools/publish.py            # dry run: what would change
    python3 tools/publish.py --confirm  # upload; needs AWS credentials
    python3 tools/publish.py --confirm --force   # re-upload everything

Before it uploads, ``--confirm`` runs the live gate (``tools/live_gate.py``) on
the collections whose files it uploads: the metadata about to be published,
checked against the data already in the bucket. Upload the data first
(``tools/upload_data.py``). ``--no-live-gate`` skips it, for a publish that
must go out although the gate fails; say why in the PR.

Change detection compares local size and MD5 against the object's size and
ETag, so a normal publish uploads only what changed. Three caveats, all
inherited from what a bucket listing can tell you:

- A listing carries no Content-Type, so a file whose bytes are unchanged but
  whose content-type mapping changed is skipped. Run ``--force`` after editing
  CONTENT_TYPES.
- Multipart-uploaded objects have a compound ETag that is not an MD5. Those are
  compared by recomputing that ETag from the local bytes in each part size this
  repository uploads with (``PART_SIZES``). One that none of them reproduces
  counts as changed and is uploaded again.
- ``--force`` skips the listing entirely.

**It never deletes.** Removing a file from the published directory does not
unpublish it. Delete the object yourself if that is what you meant.

If boto3 is missing or the listing fails, every file is treated as changed and
a dry run still works offline. It never silently skips.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import live_gate

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "catalog.publish.yaml"

# Values the template ships with. Publishing while any of these survives would
# upload to a bucket that is not yours, so it is refused before any AWS call.
SENTINELS = ("EXAMPLE-BUCKET", "EXAMPLE-PREFIX", "example.invalid")

CONTENT_TYPES = {
    ".json": "application/json",
    ".geojson": "application/geo+json",
    ".parquet": "application/vnd.apache.parquet",
    ".pmtiles": "application/vnd.pmtiles",
    ".md": "text/markdown; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".tif": "image/tiff; application=geotiff",
    ".tiff": "image/tiff; application=geotiff",
    ".laz": "application/vnd.laszip",
    ".xml": "application/xml",
    ".yaml": "application/yaml",
}
DEFAULT_TYPE = "application/octet-stream"

# MapLibre style documents are .json but carry a more specific type, which is
# what lets a browser dispatch on them.
STYLE_TYPE = "application/vnd.mapbox.style+json"


@dataclass(frozen=True)
class Upload:
    """One local file and the object key it publishes to.

    ``content``, when set, is what is actually uploaded instead of the bytes
    on disk (see ``inject_self_link``): the tracked tree and the published
    object differ by design for exactly one file.
    """

    local: Path
    key: str
    content_type: str
    content: bytes | None = None


def load_config(path: Path = CONFIG) -> dict[str, str]:
    """Read the flat scalar map in catalog.publish.yaml.

    Deliberately not a YAML parser. The file is a flat map of strings by
    design, so the template publishes with no dependencies at all. Do not add
    nesting to it.
    """
    config: dict[str, str] = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, value = line.split(":", 1)
        config[key.strip()] = value.strip().strip("'\"")
    missing = {"write_prefix", "public_base", "publish_dir"} - config.keys()
    if missing:
        sys.exit(f"{path.name} is missing: {', '.join(sorted(missing))}")
    return config


def split_s3_uri(uri: str) -> tuple[str, str]:
    """Split s3://bucket/some/prefix into ("bucket", "some/prefix")."""
    if not uri.startswith("s3://"):
        sys.exit(f"write_prefix must start with s3:// — got {uri!r}")
    rest = uri[len("s3://"):].strip("/")
    bucket, _, prefix = rest.partition("/")
    if not bucket:
        sys.exit(f"write_prefix names no bucket — got {uri!r}")
    return bucket, prefix


def unedited_sentinels(config: dict[str, str]) -> list[str]:
    """Sentinel values still present in the config, if any."""
    blob = f"{config['write_prefix']} {config['public_base']}"
    return [s for s in SENTINELS if s in blob]


def content_type_for(path: Path) -> str:
    """The Content-Type an object gets, by suffix and by location."""
    if path.suffix == ".json" and (
        path.name.endswith(".style.json") or "styles" in path.parts
    ):
        return STYLE_TYPE
    return CONTENT_TYPES.get(path.suffix.lower(), DEFAULT_TYPE)


def is_publishable(rel: Path) -> bool:
    """False for paths the publisher skips inside the published directory.

    Dotfiles and dot-directories are skipped, which covers .gitkeep and any
    .portolan tooling state. A template cannot know whether a downstream user's
    .portolan/metadata.yaml holds something they want public, so it publishes
    none of it.
    """
    return not any(part.startswith(".") for part in rel.parts)


def inject_self_link(path: Path, public_base: str) -> bytes:
    """The root ``catalog.json`` bytes with an absolute ``self`` link added.

    PORTO-CORE-081: a catalog served from one fixed URL SHOULD carry an
    absolute `self` link on its root catalog. The tracked tree keeps no
    `self` link (see the git-backed-catalogs best practice and this
    collection's own "Structure" section): the same files then validate in
    the repository, in a preview, and in production. This publish step adds
    the link only to the bytes it uploads, built from ``public_base``, which
    the config already holds.
    """
    data = json.loads(path.read_text(encoding="utf-8"))
    links = data.get("links", [])
    if not any(link.get("rel") == "self" for link in links):
        self_link = {
            "rel": "self",
            "href": f"{public_base.rstrip('/')}/catalog.json",
            "type": "application/json",
        }
        root_idx = next((i for i, link in enumerate(links) if link.get("rel") == "root"), -1)
        links.insert(root_idx + 1, self_link)
        data["links"] = links
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def collect_uploads(config: dict[str, str], root: Path = ROOT) -> list[Upload]:
    """Every file that would be uploaded, in sorted order.

    The walk is rooted at publish_dir and nothing else. This is the function
    that makes "nothing outside the published directory is published" true.
    """
    _, prefix = split_s3_uri(config["write_prefix"])
    base = root / config["publish_dir"]
    if not base.is_dir():
        sys.exit(f"publish_dir does not exist: {base}")
    uploads = []
    for path in sorted(base.rglob("*")):
        # Symlinks are never published: the build links the data files from
        # staging/ into catalog/ so local gates can resolve hrefs, and those
        # bytes go to the bucket through upload_data.py, not from here.
        if path.is_symlink() or not path.is_file():
            continue
        rel = path.relative_to(base)
        if not is_publishable(rel):
            continue
        key = f"{prefix}/{rel.as_posix()}" if prefix else rel.as_posix()
        content = None
        if rel == Path("catalog.json"):
            try:
                content = inject_self_link(path, config["public_base"])
            except (json.JSONDecodeError, UnicodeDecodeError):
                content = None  # not real catalog JSON (e.g. a test fixture); publish bytes as-is
        uploads.append(Upload(path, key, content_type_for(path), content=content))
    return uploads


def md5(path: Path) -> str:
    digest = hashlib.md5()  # noqa: S324 - matches S3 ETag, not a security use
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


# The part sizes objects in this bucket were uploaded with: upload_data.py's
# UPLOAD_PART_BYTES, and 8 MiB, the default of boto3 (publish.py) and the aws CLI.
UPLOAD_PART_BYTES = 64 * 1024 * 1024
PART_SIZES = (UPLOAD_PART_BYTES, 8 * 1024 * 1024)

# An S3 ETag of plain MD5s: one hex digest, and the part count of a multipart upload.
S3_ETAG = re.compile(r"[0-9a-f]{32}(-[1-9][0-9]*)?")


def multipart_etag(path: Path, part_size: int, content: bytes | None = None) -> str:
    """The ETag S3 gives these bytes uploaded in ``part_size`` parts: md5 of the parts' md5s.

    Reads ``path`` one part at a time, so memory stays at one part however large the file.
    ``content``, when given, stands in for the file's bytes.
    """
    digests = []
    if content is not None:
        blocks = (content[i:i + part_size] for i in range(0, len(content), part_size))
        digests = [hashlib.md5(block).digest() for block in blocks]  # noqa: S324 - S3's ETag
    else:
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(part_size), b""):
                digests.append(hashlib.md5(block).digest())  # noqa: S324 - S3's ETag
    joined = hashlib.md5(b"".join(digests)).hexdigest()  # noqa: S324
    return f"{joined}-{len(digests)}"


def _part_sizes(size: int, parts: int) -> list[int]:
    """The ``PART_SIZES`` that split ``size`` bytes into ``parts`` (two or more) parts."""
    return [chunk for chunk in PART_SIZES if -(-size // chunk) == parts]


def is_unchanged(upload: Upload, index: dict[str, tuple[int, str]]) -> bool:
    """True when the object already matches the bytes that would be uploaded.

    A compound (multipart) ETag is recomputed from the local bytes in each of
    ``PART_SIZES`` that gives its part count. An ETag of another form, or one no
    known part size reproduces, counts as changed, so the file uploads again
    rather than being skipped on its size.
    """
    entry = index.get(upload.key)
    if entry is None:
        return False
    size, etag = entry
    local_size = len(upload.content) if upload.content is not None else upload.local.stat().st_size
    if size != local_size:
        return False
    etag = etag.strip('"')
    if not S3_ETAG.fullmatch(etag):
        return False
    digest, _, count = etag.partition("-")
    if count and count != "1":
        return any(
            multipart_etag(upload.local, chunk, upload.content) == etag
            for chunk in _part_sizes(size, int(count))
        )
    local_md5 = hashlib.md5(upload.content).hexdigest() if upload.content is not None else md5(upload.local)  # noqa: S324
    if count == "1":
        # One part of any size: the ETag is the MD5 of the file's MD5, so the file is streamed once.
        return digest == hashlib.md5(bytes.fromhex(local_md5)).hexdigest()  # noqa: S324
    return digest == local_md5


def s3_client(config: dict[str, str]):
    """A boto3 S3 client for the configured endpoint and profile.

    Source Cooperative is addressed through its data proxy (``endpoint_url``)
    with temporary credentials that the Source Cooperative CLI hands to the
    AWS SDK via ``credential_process`` on the configured ``profile``. Both keys
    are optional so the script still works against a plain bucket.
    """
    import boto3

    session = boto3.Session(profile_name=config.get("profile") or None)
    return session.client(
        "s3",
        endpoint_url=config.get("endpoint_url") or None,
        region_name=config.get("region") or None,
    )


def remote_index(
    bucket: str, prefix: str, config: dict[str, str] | None = None
) -> dict[str, tuple[int, str]]:
    """Size and ETag for every object under the prefix, or {} when unreadable."""
    import importlib.util

    if importlib.util.find_spec("boto3") is None:
        print("note: boto3 is not installed; treating every file as changed")
        return {}
    try:
        client = s3_client(config or {})
        index = {}
        paginator = client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
            for obj in page.get("Contents", []):
                index[obj["Key"]] = (obj["Size"], obj["ETag"])
        return index
    except Exception as exc:  # noqa: BLE001 - any failure means "unknown"
        print(f"note: could not list s3://{bucket}/{prefix} ({exc});")
        print("      treating every file as changed")
        return {}


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Sync the published directory to object storage, 1:1.",
        epilog="Dry run by default. Never deletes.",
    )
    parser.add_argument(
        "--confirm", action="store_true", help="actually upload"
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="re-upload everything; skip the remote listing",
    )
    parser.add_argument(
        "--no-live-gate",
        action="store_true",
        help="upload without checking the metadata against the bucket first",
    )
    args = parser.parse_args()

    config = load_config()

    stale = unedited_sentinels(config)
    if stale:
        print("catalog.publish.yaml still carries template values:")
        for value in stale:
            print(f"  {value}")
        print("\nEdit write_prefix and public_base, then see SETUP.md.")
        return 1

    bucket, prefix = split_s3_uri(config["write_prefix"])
    uploads = collect_uploads(config)
    if not uploads:
        print(f"nothing under {config['publish_dir']}/ to publish",
              file=sys.stderr)
        return 1

    index = {} if args.force else remote_index(bucket, prefix, config)
    changed = [u for u in uploads if args.force or not is_unchanged(u, index)]

    print(f"publish_dir: {config['publish_dir']}/")
    print(f"target:      s3://{bucket}/{prefix}")
    print(f"{len(uploads)} file(s) published, {len(changed)} to upload")
    print("this never deletes; removing a file here does not unpublish it")

    gated = live_gate.touched_collections(
        [u.key for u in changed], prefix, ROOT / config["publish_dir"]
    )
    if not args.confirm:
        for upload in changed[:20]:
            print(f"  would upload  {upload.key}")
        if len(changed) > 20:
            print(f"  ... and {len(changed) - 20} more")
        if gated and not args.no_live_gate:
            print(f"--confirm runs the live gate first on: {' '.join(gated)}")
        print("\ndry run. re-run with --confirm to upload.")
        return 0

    if not changed:
        print("nothing to upload")
        return 0

    if args.no_live_gate:
        print("live gate skipped (--no-live-gate)")
    elif gated:
        try:
            if live_gate.check(gated, config["public_base"], ROOT / config["publish_dir"]):
                print("refusing to publish; fix the errors above or pass --no-live-gate")
                return 1
        except live_gate.GateError as exc:
            print(f"refusing to publish: the live gate could not run: {exc}")
            return 1

    client = s3_client(config)
    for upload in changed:
        if upload.content is not None:
            client.put_object(
                Bucket=bucket,
                Key=upload.key,
                Body=upload.content,
                ContentType=upload.content_type,
            )
        else:
            client.upload_file(
                str(upload.local),
                bucket,
                upload.key,
                ExtraArgs={"ContentType": upload.content_type},
            )
        print(f"  uploaded  {upload.key}")
    print(f"\nuploaded {len(changed)} file(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
