#!/usr/bin/env python3
"""P1-6 — INDEX NEGATIVE CONTROL: does the small model find a rewrite AND an index, or just a rewrite?

Question: is the light model's wall specific to WRITING SQL, or can it also not find physical-design
opportunities? These are different capabilities: proposing an index is naming a column; writing an
equivalent rewrite is producing correct SQL.

Zero cost: recomputes from cells that already exist, no new runs or model calls.

The index axis is an ESCALATION path — it only fires when the rewrite fails, is a no-op, is marginal,
or the LLM mentions an index. So "query with a proposed index" is, by construction, a subset of the
queries where the rewrite did NOT resolve the issue.
"""
import glob
import json
import os
import sys
from collections import defaultdict

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
from src.pipeline.discovery.suggestion_store import _query_hash  # noqa: E402


def qnames():
    out = {}
    for f in glob.glob("queries/*/*/*.json"):
        try:
            d = json.load(open(f))
            s = d.get("sql") or d.get("query") or ""
            if s:
                out[_query_hash(s)[:8]] = os.path.basename(f).replace(".json", "")
        except Exception:
            pass
    return out


def main():
    """Requires exactly one cell: never aggregate across cells, since mixing engines/writers/eras
    produces meaningless totals. Benefit is mostly planner-estimated today, so it is always printed
    alongside whether it is estimated or measured (INDEX_VALIDATION=executed)."""
    if len(sys.argv) < 2:
        sys.exit("usage: python scripts/index_negative_control.py <cell>\n"
                 "     this script does NOT aggregate cells — mixing engines/writers/eras produces\n"
                 "        numbers that mean nothing (see main()'s docstring).\n"
                 "     e.g.: python scripts/index_negative_control.py final_workload_pro")
    only = sys.argv[1]
    names = qnames()
    rows = []
    for sdir in sorted(glob.glob(".cache/suggestions_*")):
        cell = os.path.basename(sdir)[len("suggestions_"):]
        if cell != only:
            continue
        idir = f".cache/index_{cell}"
        if not os.path.isdir(idir):
            sys.exit(f"no index store for cell {cell}")
        rewrite = defaultdict(list)
        for f in glob.glob(sdir + "/*.json"):
            try:
                r = json.load(open(f))
            except Exception:
                continue
            if r.get("outcome"):
                rewrite[names.get(r["query_hash"][:8], "?")].append(r["outcome"])
        idx = defaultdict(list)
        for f in glob.glob(idir + "/*.json"):
            try:
                d = json.load(open(f))
            except Exception:
                continue
            idx[names.get(d["query_hash"][:8], "?")].extend(d.get("recommendations") or [])
        if not rewrite or not idx:
            continue

        failed = {q for q, v in rewrite.items() if "rewrite_correct" not in v}
        proposed = {q for q in failed if idx.get(q)}
        helped = {q for q in proposed
                  if any((r.get("measured_read_benefit_pct")
                          if r.get("measured_read_benefit_pct") is not None
                          else (r.get("estimated_benefit_pct") or 0)) > 1.0 for r in idx[q])}
        rows.append((cell, len(rewrite), len(failed), len(proposed), len(helped)))

    if not rows:
        print("no cell with both a rewrite store and an index store")
        return
    print(f"  {'cell':<40} {'queries':>8} {'no land':>9} {'w/ index':>10} {'useful index':>12}")
    for cell, nq, nf, npr, nh in rows:
        print(f"  {cell[:40]:<40} {nq:>8} {nf:>9} {npr:>10} {nh:>12}")
        if nf:
            print(f"\n  Of the {nf} queries where the REWRITE failed in this cell, the model proposed")
            print(f"  an index in {npr} and the benefit exceeded 1% in {nh}.")
        print("\n  The index axis is an ESCALATION path — it only fires when the rewrite does not")
        print("     resolve the issue. 'proposed an index in almost all' is largely DESIGN construction;")
        print("     the number that carries information is how many have a REAL benefit.")
        print("  Check whether the benefit is MEASURED (INDEX_VALIDATION=executed) or ESTIMATED. Today")
        print("     almost everything in the corpus is estimated, and the planner overestimates.")


if __name__ == "__main__":
    main()
