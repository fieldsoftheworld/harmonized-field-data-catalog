#!/usr/bin/env python3
"""The agent guide names the converter's HCAT mapping table only when the metadata has one.

fiboa-cli renamed `ec_mapping_csv` to `hcat_mapping_csv`, and converter_meta.py kept reading the
old name, so 33 collections' AGENTS.md said "the converter's HCAT table (`None`)".

Run: python3 tests/test_hcat_table.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from catalogize import hcat_table  # noqa: E402

errors = []


def check(ok, what):
    if not ok:
        errors.append(what)


check(hcat_table({"hcat_mapping_csv": "hr_2020.csv", "ec_mapping_csv": None}) == " (`hr_2020.csv`)",
      "hcat_mapping_csv is named")
check(hcat_table({"ec_mapping_csv": "lv_2021.csv"}) == " (`lv_2021.csv`)",
      "older metadata with only ec_mapping_csv still names it")
check(hcat_table({"hcat_mapping_csv": None, "ec_mapping_csv": None}) == "", "no table: nothing named")
check("None" not in hcat_table({}), "missing keys never print None")
check('"hcat_mapping_csv"' in (ROOT / "tools/converter_meta.py").read_text(),
      "converter_meta.py records hcat_mapping_csv")

if errors:
    print("FAIL:\n  " + "\n  ".join(errors))
    sys.exit(1)
print("OK: the HCAT table is named only when the converter has one")
