#!/usr/bin/env python3
"""k/n structure and STABLE (3/3) coverage of P1 — active frame of `f1_frame` (default F1).

  - k/n: over ALL 28 cells, truncated to the first 3 real runs (chronological order, the same as
    `gen_table_T1._cell_stats`), counts the cell–query pairs with >=1 land (n) and how many of them
    land in only 1 or 2 of the 3 runs (k). Pre-revalidation base: 109/189; F1: 105/177.
  - stable coverage: queries with a land in all 3 first runs (3/3), restricted to the queries common
    to ALL TPC-DS/PostgreSQL cells (19), reported as [min, max] per arm.
    Base: raw 0–2, aided-cloud 6–8; F1: raw 0–2, aided-cloud 5–7, ceiling 8, monolithic 7.

Lands excluded by the manifest count as not landed (the run stays in the denominator).
Usage: python3 scripts/f1_kn_stable.py   (P1_FRAME=base for the 487 base)
"""
import collections, glob, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import f1_frame as F  # noqa: E402
from gen_table_T1 import CELLS, STORE_FILTER  # noqa: E402


def cells():
    out = collections.OrderedDict()
    for store, (cell, arm, ds, eng, finder, writer) in CELLS.items():
        per = collections.defaultdict(list)
        for f in sorted(glob.glob(f".cache/suggestions_{store}/*.json")):
            try:
                r = json.load(open(f))
            except Exception:
                continue
            fl = STORE_FILTER.get(store)
            if fl and fl not in str(r.get("model")):
                continue
            w = r.get("writer"); w = w.get("model") if isinstance(w, dict) else w
            if r.get("outcome") == "timeout" and not w:
                continue
            per[r.get("query_hash")].append(F.accepted(r, f))
        out[store] = (cell, arm, ds, eng, per)
    return out


def calc():
    C = cells()
    ks = [sum(v[:3]) for (_, _, _, _, per) in C.values() for v in per.values()]
    cov = [k for k in ks if k > 0]
    pg = [per for (_, _, ds, eng, per) in C.values() if ds == "TPC-DS" and eng == "PG"]
    common = set.intersection(*[set(p) for p in pg])
    stable = collections.defaultdict(list); per_cell = {}
    for store, (cell, arm, ds, eng, per) in C.items():
        if ds == "TPC-DS" and eng == "PG":
            n = sum(1 for h, v in per.items() if h in common and len(v) >= 3 and all(v[:3]))
            stable[arm].append(n); per_cell[f"{cell}|{store}"] = n
    return {"pairs_covered_n3": len(cov), "pairs_1or2": sum(k in (1, 2) for k in cov),
            "common_pg_queries": len(common),
            "stable_3of3_per_arm": {a: [min(v), max(v)] for a, v in stable.items()},
            "stable_3of3_per_cell": per_cell}


if __name__ == "__main__":
    os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    R = calc()
    print(F.describe())
    print(f"k/n: {R['pairs_1or2']} of the {R['pairs_covered_n3']} covered cell–query pairs (n=3) land in only 1 or 2 of 3")
    print(f"stable 3/3 coverage on the {R['common_pg_queries']} common TPC-DS/PG queries, per arm: {R['stable_3of3_per_arm']}")
    for k, v in R["stable_3of3_per_cell"].items():
        print(f"   {k:55s} {v}")
