#!/usr/bin/env python3
"""The publish contract: only the published directory is ever uploaded.

This is the gate that turns the three-file-category model into an enforced
property. It builds a temp tree holding all three categories, asks the
publisher what it would upload, and asserts set equality — so a leak fails and
a missing file fails too.

No network, no AWS, no credentials.

Run: python3 tests/test_publish.py
"""
import hashlib
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from publish import (  # noqa: E402
    Upload,
    collect_uploads,
    content_type_for,
    is_unchanged,
    multipart_etag,
    split_s3_uri,
    unedited_sentinels,
)

errors: list[str] = []


def check(condition: bool, message: str) -> None:
    if not condition:
        errors.append(message)


def write(path: Path, text: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


# --- what gets uploaded, and what never does ---------------------------
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)

    # Category 1: tracked and published.
    write(root / "catalog/catalog.json")
    write(root / "catalog/README.md")
    write(root / "catalog/AGENTS.md")
    write(root / "catalog/roads/collection.json")
    write(root / "catalog/roads/thumbnail.png")
    write(root / "catalog/roads/styles/default.json")
    write(root / "catalog/_assets/logo.svg")

    # Category 2: tracked, never published.
    write(root / "tools/publish.py")
    write(root / "tests/test_publish.py")
    write(root / "docs/conformance.md")
    write(root / "README.md")
    write(root / "AGENTS.md")
    write(root / "CLAUDE.md")
    write(root / "catalog.publish.yaml")
    write(root / ".github/workflows/ci.yml")

    # Dotfiles inside the published directory are tracked but not uploaded.
    write(root / "catalog/_assets/.gitkeep", "")
    write(root / "catalog/.portolan/state.json")

    # Symlinked data files (staging/ linked into catalog/ by the build) are
    # never published from here; upload_data.py sends the real bytes.
    write(root / "staging/roads/year=2024/roads-2024.parquet")
    (root / "catalog/roads/year=2024").mkdir(parents=True)
    (root / "catalog/roads/year=2024/roads-2024.parquet").symlink_to(
        root / "staging/roads/year=2024/roads-2024.parquet"
    )

    config = {
        "write_prefix": "s3://a-bucket/a/prefix",
        "public_base": "https://data.example.org/a/prefix",
        "publish_dir": "catalog",
    }
    keys = {u.key for u in collect_uploads(config, root)}

    expected = {
        "a/prefix/catalog.json",
        "a/prefix/README.md",
        "a/prefix/AGENTS.md",
        "a/prefix/roads/collection.json",
        "a/prefix/roads/thumbnail.png",
        "a/prefix/roads/styles/default.json",
        "a/prefix/_assets/logo.svg",
    }
    check(keys == expected, f"upload set wrong.\n  extra:   {keys - expected}"
                            f"\n  missing: {expected - keys}")

    # The bare-prefix case: no prefix at all.
    flat = dict(config, write_prefix="s3://a-bucket")
    check(
        {u.key for u in collect_uploads(flat, root)}
        == {k.removeprefix("a/prefix/") for k in expected},
        "keys are wrong when write_prefix names no prefix",
    )

# --- split_s3_uri ------------------------------------------------------
check(split_s3_uri("s3://b/a/c") == ("b", "a/c"), "plain uri")
check(split_s3_uri("s3://b/a/c/") == ("b", "a/c"), "trailing slash")
check(split_s3_uri("s3://b") == ("b", ""), "bare bucket")
check(split_s3_uri("s3://b/") == ("b", ""), "bare bucket, trailing slash")

# --- content types -----------------------------------------------------
check(content_type_for(Path("a/catalog.json")) == "application/json",
      "plain json")
check(
    content_type_for(Path("a/styles/default.json"))
    == "application/vnd.mapbox.style+json",
    "json under styles/ is a MapLibre style",
)
check(
    content_type_for(Path("a/roads.style.json"))
    == "application/vnd.mapbox.style+json",
    "*.style.json is a MapLibre style",
)
check(
    content_type_for(Path("a/d.parquet")) == "application/vnd.apache.parquet",
    "parquet",
)
check(content_type_for(Path("a/x.unknown")) == "application/octet-stream",
      "unknown suffix falls back")

# --- change detection --------------------------------------------------
with tempfile.TemporaryDirectory() as tmp:
    local = write(Path(tmp) / "f.json", "hello")
    digest = hashlib.md5(b"hello").hexdigest()  # noqa: S324
    upload = Upload(local, "k", "application/json")

    check(is_unchanged(upload, {"k": (5, digest)}), "identical bytes")
    check(is_unchanged(upload, {"k": (5, f'"{digest}"')}), "quoted etag")
    check(not is_unchanged(upload, {}), "absent key")
    check(not is_unchanged(upload, {"other": (5, digest)}), "key mismatch")
    check(not is_unchanged(upload, {"k": (5, "0" * 32)}), "etag differs")
    check(not is_unchanged(upload, {"k": (9, digest)}), "size differs")
    check(not is_unchanged(upload, {"k": (5, "abc-2")}), "an ETag of another form uploads")
    one_part = multipart_etag(local, 8 << 20)
    check(one_part.endswith("-1") and is_unchanged(upload, {"k": (5, one_part)}),
          "a one-part multipart ETag matches whatever its part size was")
    check(not is_unchanged(upload, {"k": (5, "0" * 32 + "-1")}), "a one-part ETag of other bytes")

    # In-memory content (the root catalog.json with its self link) is compared, not the file.
    upload = Upload(local, "k", "application/json", content=b"world")
    check(is_unchanged(upload, {"k": (5, hashlib.md5(b"world").hexdigest())}),  # noqa: S324
          "content: single-part MD5 of the bytes uploaded")
    check(is_unchanged(upload, {"k": (5, multipart_etag(local, 8 << 20, b"world"))}),
          "content: multipart ETag of the bytes uploaded")
    check(not is_unchanged(upload, {"k": (5, multipart_etag(local, 8 << 20))}),
          "content: the file's own bytes are not what is uploaded")

# A multipart object of the same size is compared by its recomputed ETag, not its
# size: a rebuilt edition of the same length (be_vlg-2013 after the country-code
# fix) was skipped on size alone, issue 47.
with tempfile.TemporaryDirectory() as tmp:
    big = Path(tmp) / "big.parquet"
    big.write_bytes(bytes(range(256)) * (65 * 4096))  # 65 MiB
    size = big.stat().st_size
    upload = Upload(big, "k", "application/vnd.apache.parquet")
    etag64 = multipart_etag(big, 64 << 20)  # upload_data.py
    etag8 = multipart_etag(big, 8 << 20)  # boto3 and aws CLI default
    check(etag64.endswith("-2") and etag8.endswith("-9"), f"part counts: {etag64} {etag8}")
    check(is_unchanged(upload, {"k": (size, f'"{etag64}"')}), "same bytes in 64 MiB parts: skipped")
    check(is_unchanged(upload, {"k": (size, etag8)}), "same bytes in 8 MiB parts: skipped")
    check(not is_unchanged(upload, {"k": (size, "0" * 32 + "-5")}),
          "a part count no known part size gives: uploaded")

    big.write_bytes(b"\xff" + big.read_bytes()[1:])
    check(big.stat().st_size == size, "the edit keeps the size")
    check(not is_unchanged(upload, {"k": (size, etag64)}), "same size, other bytes (64 MiB): uploaded")
    check(not is_unchanged(upload, {"k": (size, etag8)}), "same size, other bytes (8 MiB): uploaded")

# --- the sentinel guard ------------------------------------------------
check(
    unedited_sentinels({
        "write_prefix": "s3://EXAMPLE-BUCKET/EXAMPLE-PREFIX",
        "public_base": "https://example.invalid/EXAMPLE-PREFIX",
    }) != [],
    "an unedited config is refused",
)
check(
    unedited_sentinels({
        "write_prefix": "s3://real/prefix",
        "public_base": "https://data.example.org/prefix",
    }) == [],
    "an edited config is accepted",
)

if errors:
    print("\n".join(f"error  {e}" for e in errors))
    raise SystemExit(1)
print("OK: publish contract holds")
