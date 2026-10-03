#!/usr/bin/env python3
"""Paired flash x pro writer comparison, generated from the stores, in the canonical per-query format.

Generated rather than hand-written so a lower bound (original timed out: "at least X%") is never
read as a measured gain — the two never share a column. The inference column includes both local
and writer LLM time, since the writer alone is a large share of total run time.

USAGE
    python scripts/gen_writer_comparison.py --out documentation/experiments/final/p2/writer_flash_vs_pro.md
"""
import argparse
import glob
import json
import os
import re
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime

sys.path.insert(0, ".")
from src.pipeline.discovery.suggestion_store import _query_hash  # noqa: E402

ARMS = [("flash", "final_workload_flash_norules"), ("pro", "final_workload_pro_norules")]
PROBE_QUERIES = ["q1", "q7", "q27", "q63"]
ABBR = {"rewrite_correct": "L", "no_gain": "ng", "mechanics_failed": "mf",
        "timeout": "to", "unverified": "un", "equivalence_failed": "eq"}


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


def load_runs(store, names):
    per = defaultdict(list)
    for f in glob.glob(f".cache/suggestions_{store}/*.json"):
        try:
            r = json.load(open(f))
        except Exception:
            continue
        if r.get("writer"):
            per[names.get(r["query_hash"][:8], "?")].append(r)
    for v in per.values():
        v.sort(key=lambda x: x["timestamp"])
    return per


def load_indexes(store, names):
    per = defaultdict(list)
    for f in glob.glob(f".cache/index_{store}/*.json"):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        per[names.get(d["query_hash"][:8], "?")].extend(d.get("recommendations") or [])
    return per


def technique(runs):
    """What the FIND decided — the bolded technique names inside the strategy. Falls back to the
    writer-facing suggestions when the run carries no strategy (single-agent cells)."""
    c = Counter()
    for r in runs:
        found = re.findall(r"\*\*(.+?)\*\*", r.get("strategy") or "")
        for t in found[:2]:
            c[t.strip()] += 1
        if not found:
            for s in (r.get("suggestions") or [])[:1]:
                c[s.strip()[:34]] += 1
    return " · ".join(t for t, _ in c.most_common(2)) or "—"


def gain(runs):
    lands = [x for x in runs if x["outcome"] == "rewrite_correct"]
    if not lands:
        return "no"
    med = [x["metrics"]["execution_time"].get("improvement_pct") for x in lands]
    med = [m for m in med if m is not None]
    if med:
        return f"**yes** {max(med):.1f}%"
    lb = [x["metrics"]["execution_time"].get("improvement_lower_bound_pct") for x in lands]
    lb = [m for m in lb if m is not None]
    prov = any(x.get("float_sensitive_sf1_only") for x in lands)
    if lb:
        return f"**yes** ≥{max(lb):.1f}%" + (" ⚠️prov." if prov else "")
    return "**yes** (no number)"


def infer(runs):
    """Median TOTAL LLM time per run, and how much of it is the writer."""
    tot, wr = [], []
    for r in runs:
        m = r.get("metrics") or {}
        t = (m.get("total_inference_ms") or 0) + (m.get("writer_inference_ms") or 0)
        if t:
            tot.append(t / 1000)
        if m.get("writer_inference_ms"):
            wr.append(m["writer_inference_ms"] / 1000)
    if not tot:
        return "—"
    s = f"{statistics.median(tot):.0f}s"
    if wr:
        s += f" (writer {statistics.median(wr):.0f}s)"
    return s


def index_cells(recs):
    """(single index, workload impact) in the canonical shape."""
    if not recs:
        return "—", "—"
    def benefit(r):
        m = r.get("measured_read_benefit_pct")
        return m if m is not None else (r.get("estimated_benefit_pct") or 0)
    best = max(recs, key=benefit)
    tag = "measured" if best.get("measured_read_benefit_pct") is not None else "estimated"
    single = f"{best.get('table')}.{best.get('column')} {benefit(best):.1f}% ({tag})"
    aggs = [r.get("workload_aggregate_benefit_pct") for r in recs
            if r.get("workload_aggregate_benefit_pct") is not None]
    regr = [r.get("workload_queries_regressed") or 0 for r in recs]
    wl = f"agg {max(aggs):.1f}% ({max(regr) if regr else 0} regr)" if aggs else "—"
    return single, wl


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    a = ap.parse_args()
    names = qnames()
    data = {tag: (load_runs(store, names), load_indexes(store, names)) for tag, store in ARMS}

    ts = [x["timestamp"] for runs, _ in data.values() for v in runs.values() for x in v]
    window = f"{min(ts)[:16]} → {max(ts)[:16]}" if ts else "(no runs)"

    L = []
    L.append("# Probe 0b — the writer: `flash` × `pro`\n")
    L.append(f"**Generated on {datetime.now().strftime('%d/%m/%Y %H:%M')}** by "
             "`scripts/gen_writer_comparison.py` · **run window:** " + window + "\n")
    L.append("> ⚠️ **Tables generated from the store.** Do not edit by hand — regenerate. The prose is human.\n")

    L.append("## Why this test exists\n")
    L.append("Switching the writer to `flash` saves **~US$ 19** on what remains of the campaign. "
             "But the `flash`×`pro` comparison that decision rested on was measured "
             "**with rules ON and with masking leaking** — a configuration we no longer ship. "
             "Deciding the writer on it would mean deciding based on a system that does not exist.\n")
    L.append("This probe redoes the comparison **in the composition P2 ships**: rules OFF, masking "
             "fixed, plan ON, index validated by execution. One variable changes — the writer's "
             "tier. It runs **before** the expensive cells because the writer is an architecture "
             "component: choosing wrong would force redoing everything that comes after.\n")
    L.append("⚠️ **This is a probe, not a result.** 4 queries do not become a paper table; the "
             "publishable number is the full cell's (21 queries). Its role is to decide, not to measure.\n")

    for tag, store in ARMS:
        runs, idx = data[tag]
        L.append(f"## `{tag}`\n")
        got = {q: runs.get(q) for q in PROBE_QUERIES if runs.get(q)}
        if not got:
            L.append("_has not run yet._\n")
            continue
        L.append("| q | outcome | gain | LLM inference (med) | FIND technique | index (single) | index workload |")
        L.append("|---|---|---|---|---|---|---|")
        for q in PROBE_QUERIES:
            v = runs.get(q)
            if not v:
                L.append(f"| `{q}` | — did not run — | | | | | |")
                continue
            desf = " · ".join(ABBR.get(x["outcome"], x["outcome"][:2]) for x in v)
            si, wl = index_cells(idx.get(q))
            L.append(f"| `{q}` | {desf} | {gain(v)} | {infer(v)} | {technique(v)} | {si} | {wl} |")
        L.append("")

    L.append("## How to read\n")
    L.append("- **outcome**: one per run, in order. `L` land · `ng` no gain · `mf` mechanical failure · "
             "`to` timeout · `eq` equivalence failure.\n")
    L.append("- **gain**: `yes` only when there was a land WITH gain. A **`≥`** is a **lower bound** — "
             "the original does not complete at real scale, so the true gain is LARGER. "
             "`⚠️prov.` = **provisional** land: equivalence verified at reduced scale, which "
             "**refutes but does not certify**.\n")
    L.append("> ⛔ **Never compare `≥X%` with `X%`** as if they were the same ruler. That confusion "
             "is what produced two false alarms on 18/08.\n")
    L.append("- **inference**: TOTAL LLM time per run (median), with the writer's share "
             "highlighted. ⚠️ The old docs reported only `total_inference_ms`, which sums only the "
             "**local** components — and the writer is ~46% of the clock. The number here is larger "
             "because it is **more complete**, not because the system got slower.\n")
    L.append("- **index**: `(measured)` = index actually created and timed; `(estimated)` = "
             "planner cost. Cells before 18/08 12:28 are all estimated.\n")

    txt = "\n".join(L)
    if a.out:
        os.makedirs(os.path.dirname(a.out), exist_ok=True)
        open(a.out, "w").write(txt)
        print(f"wrote {a.out}")
    else:
        print(txt)


if __name__ == "__main__":
    main()
