#!/usr/bin/env python3
"""H4 (Section 4.8) — Spearman correlation between a run's INFERENCE latency and the latency of the
ORIGINAL query, over the 28 cells of Table 2.

Reads only the stores (`.cache/suggestions_*`). No database, no LLM, no server.

Base: every run of the 28 cells (same filter as T1: a timeout with no writer is NOT a run) that has
`metrics.execution_time.original_ms` and a recorded inference latency. Inference =
`metrics.total_inference_ms` (falls back to the top-level `inference_ms` when missing).
The baseline is the one recorded in the run: mostly SF20, but it includes baselines timed on SF1
(performance fallback) and the 13 baselines at the 45 s MySQL cap. rho is rank-based, so the cap
enters as a tie, not as a value.

Expected output (2026-12-13): n=1524, rho=0.11 (Raw 0.23, Aided-Cloud 0.04).
"""
import collections, glob, json, statistics as st, sys

sys.path.insert(0, "scripts")
from gen_table_T1 import CELLS, STORE_FILTER  # noqa: E402


def ranks(x):
    """Average ranks (ties get the mean of their positions), 0-based."""
    order = sorted(range(len(x)), key=lambda i: x[i])
    r = [0.0] * len(x); i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and x[order[j + 1]] == x[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2
        i = j + 1
    return r


def spearman(a, b):
    ra, rb = ranks(a), ranks(b)
    ma, mb = st.mean(ra), st.mean(rb)
    num = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    den = (sum((x - ma) ** 2 for x in ra) * sum((y - mb) ** 2 for y in rb)) ** 0.5
    return num / den


def main():
    pairs = collections.defaultdict(list)
    for store, (cell, arm, ds, eng, *_) in CELLS.items():
        for f in glob.glob(f".cache/suggestions_{store}/*.json"):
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
            m = r.get("metrics") or {}
            orig = (m.get("execution_time") or {}).get("original_ms")
            inf = m.get("total_inference_ms") or r.get("inference_ms")
            if not orig or not inf:
                continue
            for k in ("TOTAL", arm, f"{ds}/{eng}"):
                pairs[k].append((inf, orig))

    print("| slice | runs | Spearman rho |")
    print("|---|---|---|")
    for k in ["TOTAL", "raw", "aided-local", "aided-cloud", "ceiling", "monolithic",
              "TPC-DS/PG", "TPC-DS/MySQL", "IMDb/PG", "IMDb/MySQL"]:
        v = pairs.get(k)
        if v:
            rho = spearman([a for a, _ in v], [b for _, b in v])
            print(f"| {k} | {len(v)} | {rho:.3f} |")


if __name__ == "__main__":
    main()
