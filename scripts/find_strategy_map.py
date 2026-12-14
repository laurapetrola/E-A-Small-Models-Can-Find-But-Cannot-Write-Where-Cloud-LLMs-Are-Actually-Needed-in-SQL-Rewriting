#!/usr/bin/env python
"""Map of FIND strategies — what techniques the architect DISCOVERS, and each one's outcome.

Characterizes the FIND side (complement of WRITE): parses techniques from the `strategy` field
(2-agent) or `suggestions` (raw), normalizes noisy names into CANONICAL techniques (keyword-based,
transparent — no embedding), and crosses TECHNIQUE × OUTCOME. Runs over any store
(env SUGGESTION_STORE_DIR / --dir).

Usage:
  python scripts/find_strategy_map.py --dir archive/.../suggestions        # aided (strategy)
  python scripts/find_strategy_map.py --dir .cache/suggestions --raw       # raw (suggestions)
"""
import argparse, glob, json, os, re, sys
from collections import Counter, defaultdict
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

CANON = [
    ("decorrelation",        ("correlat", "decorrelat", "scalar subquery", "scalar aggregate")),
    ("semi-join (IN/EXISTS)",("semi-join", "semi join", "in subquery", "in-subquery", "exists", "in list", "in clause")),
    ("materialize/CTE",    ("materializ", "cte", "precompute", "precomput", "consolidat", "derived table", "common table")),
    ("reorder joins",     ("reorder join", "join order", "join reorder", "optimize join")),
    ("early filter/pushdown",("filter early", "pushdown", "push down", "push the date", "push filter", "pre-filter", "prefilter", "limit early", "filter condition", "move filter", "filter pushdown", "reduce data")),
    ("index/DDL",          ("index", "b-tree", "btree")),
    ("aggregation/group by",  ("hash aggregat", "group by", "rollup", "grouping set", "aggregat")),
    ("set-op (union/intersect)", ("union", "intersect", "except")),
    ("window",              ("window",)),
    ("split OR/subq",     ("split an or", "split or", "split the", "split window", "split aggregate", "or predicate")),
    ("avoid full scan",     ("full table scan", "full scan", "avoid scan", "sequential scan")),
    ("planner hint (non-rewrite)", ("hash join", "nested loop", "merge join", "parallel", "bitmap", "sort", "work mem", "work_mem", "partition", "anti join", "seq scan")),
    ("other joins/subq",   ("join", "subquer", "nested", "redundant")),
]

def canon(t: str) -> str:
    tl = t.lower()
    for name, kws in CANON:
        if any(k in tl for k in kws):
            return name
    return f"other: {t[:34]}"

def techs_from_strategy(strat: str):
    out = []
    for ln in (strat or "").splitlines():
        m = re.match(r"\s*\d+\.\s*\**([^—\-*]+?)\**\s*[—\-]", ln)
        if m:
            out.append(m.group(1).strip())
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=os.getenv("SUGGESTION_STORE_DIR", ".cache/suggestions_aided"))
    ap.add_argument("--raw", action="store_true", help="source = `suggestions` field (raw) instead of `strategy` (2-agent)")
    ap.add_argument("--model", default=None, help="filter by model label (e.g. qwen-reasoning)")
    ap.add_argument("--vs", default=None, help="2nd store to COMPARE FIND techniques per query (e.g. mistral × qwen)")
    ap.add_argument("--label1", default="A"); ap.add_argument("--label2", default="B")
    args = ap.parse_args()

    if args.vs:
        from src.pipeline.discovery.suggestion_store import _query_hash
        qmap = {}
        for f in glob.glob("queries/**/*.json", recursive=True):
            try:
                q = json.load(open(f)); s = q.get("sql") or q.get("query") or ""
                if isinstance(s, str) and s.strip(): qmap[_query_hash(s)[:8]] = os.path.basename(f).replace(".json", "")
            except Exception: pass
        def techset(store):
            by = defaultdict(set)
            for f in glob.glob(os.path.join(store, "*.json")):
                d = json.load(open(f)); q = qmap.get(d.get("query_hash", "")[:8])
                rt = (d.get("suggestions") or []) if args.raw else techs_from_strategy(d.get("strategy"))
                for t in rt: by[q].add(canon(t))
            return by
        a, b = techset(args.dir), techset(args.vs)
        print(f"# FIND diff by query — {args.label1} ({args.dir}) × {args.label2} ({args.vs})\n")
        for q in sorted(set(a) | set(b), key=lambda x: (x is None, x)):
            if q is None: continue
            sa, sb = a.get(q, set()), b.get(q, set())
            common = sorted(sa & sb); only_a = sorted(sa - sb); only_b = sorted(sb - sa)
            print(f"{q}: common={common or '—'}")
            if only_a: print(f"     only {args.label1}: {only_a}")
            if only_b: print(f"     only {args.label2}: {only_b}")
        return

    freq = Counter()
    by_out = defaultdict(Counter)
    lands = defaultdict(list)
    n = 0
    for f in sorted(glob.glob(os.path.join(args.dir, "*.json"))):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        if args.model and (d.get("model") or "") != args.model:
            continue
        raw_techs = (d.get("suggestions") or []) if args.raw else techs_from_strategy(d.get("strategy"))
        if not raw_techs:
            continue
        n += 1
        oc = d.get("outcome")
        seen = set(canon(t) for t in raw_techs)
        for c in seen:
            freq[c] += 1
            by_out[c][oc] += 1
            if oc == "rewrite_correct" and d.get("improvement_pct") is not None:
                lands[c].append(d["improvement_pct"])

    print(f"# FIND map — {args.dir} ({'raw/suggestions' if args.raw else 'aided/strategy'}) — {n} runs\n")
    print(f"{'technique (canonical)':30s} {'runs':>4s} {'land':>5s} {'no_gain':>7s} {'mech':>5s} {'S≠1':>4s} {'unver':>6s}  avg land%")
    for c, cnt in freq.most_common():
        o = by_out[c]
        land = o.get("rewrite_correct", 0)
        lp = f"{sum(lands[c])/len(lands[c]):.0f}%" if lands[c] else "—"
        print(f"{c:30s} {cnt:4d} {land:5d} {o.get('no_gain',0):7d} {o.get('mechanics_failed',0):5d} "
              f"{o.get('equivalence_failed_semantic',0):4d} {o.get('unverified',0):6d}  {lp}")

if __name__ == "__main__":
    main()
