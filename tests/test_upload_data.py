#!/usr/bin/env python3
"""upload_data.py uploads a staged data file whose bytes changed, even at the same size.

A data file over the 64 MiB threshold is published in parts, so its ETag is not
an MD5. The dry run must still see that the staged bytes differ from the object
(issue 47: rebuilt editions of the same length were skipped on size alone).

No network, no AWS, no credentials: the config, manifest and listing are fakes.

Run: python3 tests/test_upload_data.py
"""
import io
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import publish  # noqa: E402
import upload_data  # noqa: E402

errors: list[str] = []


def check(condition: bool, message: str) -> None:
    if not condition:
        errors.append(message)


CONFIG = {
    "write_prefix": "s3://a-bucket/a/prefix",
    "public_base": "https://data.example.org/a/prefix",
    "publish_dir": "catalog",
}
KEY = "a/prefix/lu/year=2024/lu-2024.parquet"


def dry_run(staging: Path, index: dict[str, tuple[int, str]]) -> str:
    """upload_data.py's dry run for ``lu`` against a fake listing; returns its output."""
    saved = (sys.argv, upload_data.load_config, upload_data.remote_index,
             upload_data.Manifest, upload_data.STAGING_DIR)
    sys.argv = ["upload_data.py", "lu"]
    upload_data.load_config = lambda *a, **k: CONFIG
    upload_data.remote_index = lambda *a, **k: index
    upload_data.Manifest = SimpleNamespace(load=lambda: SimpleNamespace(datasets={"lu": {}}))
    upload_data.STAGING_DIR = staging
    out = io.StringIO()
    try:
        with redirect_stdout(out):
            code = upload_data.main()
    finally:
        (sys.argv, upload_data.load_config, upload_data.remote_index,
         upload_data.Manifest, upload_data.STAGING_DIR) = saved
    check(code == 0, f"the dry run exits 0, not {code}")
    return out.getvalue()


with tempfile.TemporaryDirectory() as tmp:
    staging = Path(tmp) / "staging"
    staged = staging / "lu/year=2024/lu-2024.parquet"
    staged.parent.mkdir(parents=True)
    staged.write_bytes(bytes(range(256)) * (65 * 4096))  # 65 MiB: two 64 MiB parts
    size = staged.stat().st_size
    published = publish.multipart_etag(staged, publish.UPLOAD_PART_BYTES)
    check(published.endswith("-2"), f"uploaded in two parts: {published}")

    report = dry_run(staging, {KEY: (size, f'"{published}"')})
    check("0 to upload, 1 unchanged" in report, f"the published bytes are skipped:\n{report}")

    staged.write_bytes(b"\xff" + staged.read_bytes()[1:])
    check(staged.stat().st_size == size, "the edit keeps the size")
    report = dry_run(staging, {KEY: (size, f'"{published}"')})
    check("1 to upload, 0 unchanged" in report and f"would upload  {KEY}" in report,
          f"same size, other bytes is uploaded:\n{report}")

if errors:
    print("\n".join(f"error  {e}" for e in errors))
    raise SystemExit(1)
print("OK: upload_data uploads changed bytes of the same size")
