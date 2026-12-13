#!/usr/bin/env python3
"""R2-D3 / R2-R2 (EDBT 2027 revision, #266): build the Arm B pairing manifest for any source cell.

Same rule as `arm_b_pairing_c1.json` (Step 2, cell C1):
  - k = 1..3 = the FIRST 3 REAL runs per query, in chronological order (file name = timestamp);
  - a REAL run is any record EXCEPT a client socket timeout (`outcome=timeout` with no writer);
  - a null σ (the FIND exceeded its budget) is KEPT, with its original outcome; the runner records it
    without calling the writer, as the writer never ran in the source cell either;
  - `sigma_id` = `verification.paired_strategy_id(σ)`, the same hash the executor writes to the trace.

Field names keep the `c1_` prefix so `run_fixed_strategy_arm.py` reads any manifest unchanged.
Read-only on `.cache/`.

Usage:
    .venv/bin/python scripts/rev_r2_d3_build_manifest.py \
        --source suggestions_p1cloud_mistral_flash \
        --label "P1-1b = p1cloud_mistral_flash (mistral:7b local FIND -> deepseek-v4-flash WRITE, Sep/2026)" \
        --out documentation/experiments/revision_edbt27/arm_b_pairing_p1_1b.json
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys
from collections import defaultdict

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
os.chdir(RAIZ)

from src.pipeline import verification as V  # noqa: E402


def _query_names() -> dict[str, str]:
    """query_hash -> stem, taken from the Step 2 manifest (the same 21 TPC-DS queries)."""
    man = json.load(open("documentation/experiments/revision_edbt27/arm_b_pairing_c1.json"))
    return {p["query_hash"]: p["query"] for p in man["pairs"]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True, help="store dir name under .cache/")
    ap.add_argument("--label", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--n", type=int, default=3)
    a = ap.parse_args()

    qn = _query_names()
    per: dict[str, list[tuple[str, dict]]] = defaultdict(list)
    sock = 0
    for f in sorted(glob.glob(f".cache/{a.source}/*.json")):
        r = json.load(open(f))
        if r.get("outcome") == "timeout" and not r.get("writer"):
            sock += 1
            continue
        if r.get("query_hash") not in qn:
            sys.exit(f"unknown query_hash {r.get('query_hash')} in {f}")
        per[r["query_hash"]].append((os.path.basename(f), r))

    short = [qn[h] for h in qn if len(per.get(h, [])) < a.n]
    if short:
        sys.exit(f"queries with fewer than {a.n} real runs: {short}")

    order = sorted(qn, key=lambda h: int(qn[h][1:]))
    pairs = []
    for h in order:
        for k, (fname, r) in enumerate(per[h][: a.n], 1):
            sigma = (r.get("strategy") or "").strip()
            pairs.append({"query": qn[h], "query_hash": h, "k": k, "c1_file": fname,
                          "c1_outcome": r.get("outcome"), "c1_strategy_attempts": r.get("strategy_attempts"),
                          "sigma_null": not sigma, "sigma_id": V.paired_strategy_id(sigma) if sigma else None,
                          "sigma": sigma or None})

    out = {"source_cell": a.label,
           "rule": (f"k=1..{a.n} = first {a.n} REAL runs per query in chronological order; "
                    "socket timeouts excluded; null σ kept"),
           "real_runs_in_store": sum(len(v) for v in per.values()),
           "socket_timeouts_excluded": sock,
           "n_pairs": len(pairs), "pairs": pairs}
    with open(a.out, "w") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    acc = sum(p["c1_outcome"] == "rewrite_correct" for p in pairs)
    cov = len({p["query"] for p in pairs if p["c1_outcome"] == "rewrite_correct"})
    print(f"{a.out}: {len(pairs)} pairs · {out['real_runs_in_store']} real runs in store · {sock} socket "
          f"timeouts excluded · source coverage {cov}/{len(order)} · accepted {acc}/{len(pairs)} · "
          f"null σ {sum(p['sigma_null'] for p in pairs)}")


if __name__ == "__main__":
    main()
