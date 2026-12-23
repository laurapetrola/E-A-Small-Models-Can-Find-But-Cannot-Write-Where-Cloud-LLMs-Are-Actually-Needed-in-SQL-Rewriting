#!/usr/bin/env python3
"""Adherence audit (on-menu / additive / substitutive) under the active frame (`P1_FRAME`, default F1).

Same protocol as `adherence_offmenu.py --claim-cells` (same `CLAIM_CELLS`, same `EXPLAINS` lexicon,
same structural deltas from `observed_deltas`); the only difference is that an accepted run counts
only if it is ACCEPTED under the active frame (`f1_frame.accepted`), i.e. the runs listed in the
manifest `f1_exclusions.json` drop out. No exclusion list lives here: everything goes through `f1_frame`.

  P1_FRAME=F1   python scripts/f1_adherence.py           # 147 / 144 / 3 / 0 (98.0%)
  P1_FRAME=base python scripts/f1_adherence.py           # 161 / 157 / 3 / 1 (= --claim-cells)
  python scripts/f1_adherence.py --check                 # asserts the paper's numbers (F1 and base)

Per accepted run: `on` = every observed structural delta is named in the strategy sigma;
`add` = some delta is not named AND at least one is; `sub` = only unnamed deltas (technique swapped).
"""
from __future__ import annotations

import collections
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import f1_frame as F  # noqa: E402
from scripts.adherence_offmenu import EXPLAINS  # noqa: E402
from scripts.adherence_structural import CLAIM_CELLS, observed_deltas  # noqa: E402

CODE = {
    "suggestions_p1cloud_mistral_flash": "P1-1b",
    "suggestions_p1cloud_llama_flash": "P1-1a",
    "suggestions_p1cloud_qwen_flash": "C1",
    "suggestions_p1cloud_deepseek_flash": "P1-1c",
    "suggestions_p1_qwen_aided_local_schemalink": "SL1",
}

# Numbers reported in the paper / response letter (R#1, adherence audit), per frame.
EXPECTED = {
    "F1": dict(n=147, on=144, add=3, sub=0, per_cell={"P1-1b": 34, "P1-1a": 36, "C1": 41, "P1-1c": 24, "SL1": 12}),
    "base": dict(n=161, on=157, add=3, sub=1, per_cell=None),
}


def classify(rec: dict) -> str | None:
    o = rec.get("raw_sql") or ""
    w = rec.get("optimized_sql") or rec.get("reached_sql") or ""
    if not o or not w:
        return None
    s = (rec.get("strategy") or "").lower()
    deltas = observed_deltas(o, w)
    off = [d for d in deltas if not re.search(EXPLAINS[d], s)]
    on = [d for d in deltas if d not in off]
    return "on" if not off else ("add" if on else "sub")


def audit():
    per_cell = {}
    for store in CLAIM_CELLS:
        c = collections.Counter()
        for path in sorted(glob.glob(os.path.join(ROOT, ".cache", store, "*.json"))):
            rec = json.load(open(path))
            if not F.accepted(rec, path):
                continue
            k = classify(rec)
            if k is None:
                continue
            c[k] += 1
            c["n"] += 1
        per_cell[CODE.get(store, store)] = c
    tot = collections.Counter()
    for c in per_cell.values():
        tot.update(c)
    return per_cell, tot


def main():
    per_cell, tot = audit()
    print(F.describe())
    print(f"{'cell':<8} {'accepted':>8} {'on-menu':>8} {'additive':>8} {'substitutive':>13}")
    for code, c in per_cell.items():
        print(f"{code:<8} {c['n']:>8} {c['on']:>8} {c['add']:>8} {c['sub']:>13}")
    pct = 100 * tot["on"] / tot["n"] if tot["n"] else 0.0
    print(f"{'TOTAL':<8} {tot['n']:>8} {tot['on']:>8} {tot['add']:>8} {tot['sub']:>13}")
    print(f"on-menu = {tot['on']}/{tot['n']} ({pct:.1f}%) · additive {tot['add']} · substitutive {tot['sub']}")
    if "--check" in sys.argv[1:]:
        exp = EXPECTED.get(F.FRAME)
        assert exp, f"no expected values for frame {F.FRAME}"
        got = dict(n=tot["n"], on=tot["on"], add=tot["add"], sub=tot["sub"])
        assert got == {k: exp[k] for k in got}, f"differs from the paper: {got} vs {exp}"
        if exp["per_cell"]:
            pc = {k: v["n"] for k, v in per_cell.items()}
            assert pc == exp["per_cell"], f"per-cell counts differ: {pc}"
        print(f"CHECK OK (frame {F.FRAME})")


if __name__ == "__main__":
    main()
