#!/usr/bin/env python3
"""Generate a cell's individual doc FROM THE STORE — never transcribed by hand.

WHY: every analysis error in this campaign came from hand-reading the stores. Twice I confused a
LOWER BOUND (the original timed out, so the gain is "at least X%") with a MEASURED gain, and reported
a collapse that did not exist. Once I paired two cells that were not a pair. Generating the tables
from the data removes that whole class of mistake, and makes the doc regenerable when a cell grows.

It emits the canonical template's factual sections; the narrative (conclusion at the top, threats)
stays human — but it can never disagree with the data.

With --out, everything above the "GENERATED BELOW" marker in an existing file is preserved
verbatim and everything below is rewritten. Never hand-concatenate the narrative onto the
generated output — the self-check at the end of main() exists because that produced duplicated
and lost narratives before.

The cell's WRITE label is the most frequent writer among its real runs, never just the first
record — a baseline timeout has no writer, so reading it from one record can mislabel an
aided-cloud cell as RAW.

USAGE
    python scripts/gen_cell_doc.py <store> [--out path.md]
"""
import argparse
import glob
import json
import os
import re
import statistics
import sys
from collections import Counter, defaultdict

sys.path.insert(0, ".")
from src.pipeline.discovery.suggestion_store import _query_hash  # noqa: E402


def query_names():
    names = {}
    for f in glob.glob("queries/*/*/*.json"):
        try:
            d = json.load(open(f))
            sql = d.get("sql") or d.get("query") or ""
            if sql:
                names[_query_hash(sql)[:8]] = os.path.basename(f).replace(".json", "")
        except Exception:
            pass
    return names


def query_benchmarks():
    """Maps hash -> benchmark, read from the directory (`queries/<split>/<BENCH>/...`), never
    inferred from the query count, since an incomplete TPC-DS cell could be mistaken for IMDb."""
    out = {}
    for f in glob.glob("queries/*/*/*.json"):
        try:
            d = json.load(open(f))
            sql = d.get("sql") or d.get("query") or ""
            if sql:
                bench = os.path.basename(os.path.dirname(f)).upper()
                out[_query_hash(sql)[:8]] = "IMDb/JOB" if bench == "JOB" else "TPC-DS"
        except Exception:
            pass
    return out




def load_index(cell, names):
    """Index recommendations per query, from the cell's index store."""
    per = defaultdict(list)
    for f in glob.glob(f".cache/index_{cell}/*.json"):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        per[names.get(d["query_hash"][:8], "?")].extend(d.get("recommendations") or [])
    return per


def _fmt_ms(ms):
    """Time in SECONDS, as the user asked; sub-second stays in ms so a 0.2s query is not printed as 0.0s."""
    if ms is None:
        return "—"
    return f"{ms:.0f} ms" if ms < 1000 else f"{ms / 1000:.1f} s"


def before_after(runs, lands):
    """ORIGINAL -> REWRITTEN wall time for the best land — the number the % is computed FROM.

    Reporting only the delta hides which regime a query is in: +85% on a 0.2s query and +85% on a 17s
    query are different findings, and the reader cannot tell them apart from the percentage alone.
    Standing instruction from the user (and now applied to the generated tables too).
    """
    if lands:
        best, best_gain = None, None
        for x in lands:
            et = ((x.get("metrics") or {}).get("execution_time") or {})
            g = et.get("improvement_pct")
            if g is not None and (best_gain is None or g > best_gain):
                best, best_gain = et, g
        if best is None:
            best = ((lands[0].get("metrics") or {}).get("execution_time") or {})
        o = best.get("original_ms") or best.get("original_floor_ms")
        n = best.get("optimized_ms")
        mark = " (floor)" if best.get("original_ms") is None and best.get("original_floor_ms") else ""
        if o or n:
            return f"{_fmt_ms(o)} → {_fmt_ms(n)}{mark}"
    origs = []
    for x in runs:
        et = ((x.get("metrics") or {}).get("execution_time") or {})
        o = et.get("original_ms") or et.get("original_floor_ms")
        if o:
            origs.append(o)
    if origs:
        import statistics
        return f"{_fmt_ms(statistics.median(origs))} → —"
    return "—"


def index_cells(recs):
    """Returns (best index, workload impact). Only reports a number when it was measured by
    execution — a planner-only estimate is never silently substituted for a measured one."""
    if not recs:
        return "—", "—"
    measured = [r for r in recs if r.get("measured_read_benefit_pct") is not None]
    if not measured:
        n = len(recs)
        return (f"{n} recommendation(s), **none measured** — planner estimate only", "—")
    best = max(measured, key=lambda r: r["measured_read_benefit_pct"])
    single = f"{best.get('table')}.{best.get('column')} {best['measured_read_benefit_pct']:.1f}% (measured)"
    if len(measured) < len(recs):
        single += f" · {len(recs)-len(measured)} of {len(recs)} without measurement (omitted)"
    aggs = [r.get("workload_aggregate_benefit_pct") for r in recs
            if r.get("workload_aggregate_benefit_pct") is not None]
    regr = [r.get("workload_queries_regressed") or 0 for r in recs]
    wl = f"agg {max(aggs):.1f}% ({max(regr) if regr else 0} regr)" if aggs else "—"
    return single, wl


def technique(runs):
    """What the FIND decided — bolded names in `strategy`. Falls back to `suggestions` in the
    raw arm, where there is no externalized strategy (1 agent)."""
    c = Counter()
    for r in runs:
        found = re.findall(r"\*\*(.+?)\*\*", r.get("strategy") or "")
        for t in found[:2]:
            c[t.strip()[:30]] += 1
        if not found:
            for sg in (r.get("suggestions") or [])[:1]:
                c[sg.strip()[:30]] += 1
    return " · ".join(t for t, _ in c.most_common(2)) or "—"


def infer_ms(runs):
    """Total LLM time per run (median), with the writer's share highlighted."""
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
    out = f"{statistics.median(tot):.0f}s"
    if wr:
        out += f" (w {statistics.median(wr):.0f}s)"
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("store")
    ap.add_argument("--out")
    ap.add_argument("--first-n", type=int, default=None,
                    help="use only the first N REAL runs per query (panel reading)")
    ap.add_argument("--model-contains", default=None,
                    help="only runs whose `model` field contains this string (e.g. noplan)")
    ap.add_argument("--model-excludes", default=None,
                    help="drop runs whose `model` contains this string")
    a = ap.parse_args()
    names = query_names()

    per = defaultdict(list)
    _excl = {}
    for p in glob.glob(f".cache/suggestions_{a.store}/*.json"):
        try:
            r = json.load(open(p))
        except Exception:
            continue
        if not r.get("outcome"):
            continue
        if a.model_excludes and a.model_excludes in (r.get("model") or ""):
            _excl[r.get("model") or "?"] = _excl.get(r.get("model") or "?", 0) + 1
            continue
        if a.model_contains and a.model_contains not in (r.get("model") or ""):
            _excl[r.get("model") or "?"] = _excl.get(r.get("model") or "?", 0) + 1
            continue
        per[r["query_hash"][:8]].append(r)
    if not per:
        sys.exit(f"no runs in .cache/suggestions_{a.store}")

    def _is_real(r):
        return not (r.get("outcome") == "timeout" and not r.get("writer"))

    if a.first_n:
        for q, v in list(per.items()):
            kept, n_real = [], 0
            for r in sorted(v, key=lambda x: x.get("timestamp") or ""):
                if n_real >= a.first_n:
                    break
                kept.append(r)
                if _is_real(r):
                    n_real += 1
            per[q] = kept

    n_real = sum(1 for v in per.values() for x in v if _is_real(x))
    n_to = sum(1 for v in per.values() for x in v if not _is_real(x))

    first = next(iter(per.values()))[0]
    _ws = Counter(r["writer"] for v in per.values() for r in v if r.get("writer"))
    _arm = _ws.most_common(1)[0][0] if _ws else "RAW (one model does everything — no separate writer)"
    _bm = query_benchmarks()
    _b = Counter(_bm.get(h) for h in per if _bm.get(h))
    _bench = " + ".join(sorted(_b)) if _b else "?"
    _eng = Counter((x.get("db_type") or "?") for v in per.values() for x in v).most_common(1)[0][0]
    _armv = Counter((x.get("arm") or "?") for v in per.values() for x in v).most_common(1)[0][0]
    _wr = Counter((x.get("writer") or "") for v in per.values() for x in v).most_common(1)[0][0]
    if _armv == "aided":
        _armv = "aided-cloud" if _wr.startswith("cloud") else ("ceiling" if "cloudfind" in (first.get("model") or "") else "aided-local")
    _wtxt = f" · writer `{_wr}`" if _wr else " · writer: — (raw, one model does everything)"
    _nmode = Counter(sum(1 for x in v if _is_real(x)) for v in per.values()).most_common(1)[0][0]
    _rules = "WITH rules" if any(x.get("apply_mode") for v in per.values() for x in v) else "no rules"

    out = [f"# Cell `{a.store}` — generated by `scripts/gen_cell_doc.py`",
           "",
           f"## `{_bench}` · `{str(_eng).upper()}` · arm **`{_armv}`**{_wtxt} · n={_nmode} · {_rules}",
           "",
           "> **This label identifies the cell.** Four dataset × engine combinations coexist in P1"
           " (TPC-DS/PG · TPC-DS/MySQL · IMDb/PG · IMDb/MySQL) — **never compare rows from cells with"
           " different labels** without stating in the text that the comparison is cross-engine or cross-benchmark.",
           "",
           "> **The tables below are GENERATED from the store.** Do not hand-edit — regenerate. The narrative",
           "> (conclusion at the top, threats to validity) is human and goes ABOVE this line.",
           "",
           f"**Setup recorded in the data:** FIND `{first.get('model')}` · WRITE `{_arm}` · "
           f"rules `{'ON' if first.get('apply_mode') else 'off'}` · engine `{first.get('db_type')}` · "
           f"arm `{first.get('arm')}`",
           ""]

    ts = sorted(x["timestamp"] for v in per.values() for x in v)
    _hdr = (f"**Window:** {ts[0][:16]} → {ts[-1][:16]} · **{n_real} REAL runs** across "
            f"**{len(per)} queries**")
    if n_to:
        _hdr += (f" · **+{n_to} baseline timeouts** (the client gave up before the pipeline ran — "
                 f"**not runs**, and `--resume` ignores them)")
    if a.first_n:
        _hdr += (f"\n\n> **PANEL READING: only the first {a.first_n} runs per query.** "
                 f"Do not compare the reach here with that of a cell read in full — more runs "
                 f"gives more chance of landing ≥1, and the bias is mechanical.")
    _empty = sorted(names.get(q, q) for q, v in per.items() if not any(_is_real(x) for x in v))
    _short = sorted(names.get(q, q) for q, v in per.items()
                     if 0 < sum(1 for x in v if _is_real(x)) < (a.first_n or 3))
    if _excl:
        _hdr += ("\n\n> **Regime filter `--model-contains " + str(a.model_contains)
                 + "`** — excluded from this doc: "
                 + ", ".join(f"`{k}` ({v} runs)" for k, v in sorted(_excl.items()))
                 + ". They are in the SAME store and are **a different cell**; reading without filtering mixes regimes.")
    if _empty:
        _hdr += (f"\n\n> **{len(_empty)} QUERY(IES) WITH NO REAL RUN AT ALL: {', '.join(_empty)}** — only "
                 f"timeout. **The cell is NOT closed**, no matter what the query count suggests.")
    if _short:
        _hdr += (f"\n\n> **Below target:** {', '.join(_short)}.")
    out += [_hdr, ""]

    ABBR = {"rewrite_correct": "L", "no_gain": "ng", "mechanics_failed": "mf", "timeout": "to",
            "unverified": "un", "equivalence_failed_semantic": "eq", "equivalence_failed_structural": "eqs"}
    idx = load_index(a.store, names)
    out += ["## Per-query table",
            "",
            "| q | outcome (per run) | before → after | improvement | LLM inference (med) | FIND technique | index (best) | workload index |",
            "|---|---|---|---|---|---|---|---|"]
    prov = []
    for h, v in sorted(per.items(), key=lambda x: names.get(x[0], x[0])):
        q = names.get(h, h)
        v = sorted(v, key=lambda x: x["timestamp"])
        lands = [x for x in v if x["outcome"] == "rewrite_correct"]
        med = [x["metrics"]["execution_time"].get("improvement_pct") for x in lands]
        med = [m for m in med if m is not None]
        lb = [x["metrics"]["execution_time"].get("improvement_lower_bound_pct") for x in lands]
        lb = [m for m in lb if m is not None]
        if lands and not med and lb:
            prov.append(q)
        if med:
            gain = f"**yes** {max(med):.1f}%"
        elif lb:
            gain = f"**yes** ≥{max(lb):.1f}% prov."
        elif lands:
            gain = "**yes** (no number)"
        else:
            gain = "no"
        outcomes_s = " · ".join(ABBR.get(x["outcome"], x["outcome"][:3]) for x in v)
        single, wl = index_cells(idx.get(q))
        out.append(f"| `{q}` | {outcomes_s} | {before_after(v, lands)} | {gain} | {infer_ms(v)} "
                   f"| {technique(v)} | {single} | {wl} |")
    out += ["",
            "**Legend** — outcome: `L` land · `ng` no gain · `mf` mechanical failure · `to` timeout · "
            "`eq`/`eqs` semantic/structural non-equivalence · `un` unverifiable.",
            "**≥X%** is a **lower bound** (the original doesn't complete at real scale → the true gain is "
            "LARGER). `prov.` = **provisional** land, verified at reduced scale.",
            "**Never compare `≥X%` with `X%`** — they are not the same ruler.",
            "**before → after**: wall time of the ORIGINAL and of the REWRITE on the best land (this is where the % comes from). With no land, shows the median of the original — to separate a *query heavy for the DATABASE* from a *query hard for the MODEL*. `(floor)` = the original didn't complete, the time is the budget FLOOR.",
            "**inference**: TOTAL LLM time per run (median), with the writer's share highlighted.",
            "**index (best)**: `(measured)` = index actually created in a transaction, timed "
            "(warm-up discarded + median of 3) and undone by ROLLBACK · `(estimated)` = planner cost.",
            "**The `workload index` column is ALWAYS ESTIMATED**, even when the one next to it is measured: it is the "
            "average of `(baseline_cost − cost_with_index)/baseline_cost` over the OTHER queries in the record — "
            "**planner cost, not time**. `agg X% (N regr)` = the others get X% cheaper on average, "
            "N get worse. **Do not read the two columns on the same ruler** — the planner overestimates "
            "(seen: 10.4% estimated × 0.8% measured on the same index).",
            "**prov.**: the ORIGINAL doesn't complete within budget → no measured gain (only a lower bound) AND the "
            "equivalence check falls back to reduced scale, which **refutes but does not certify**. Both things have the "
            "same cause.",
            ""]

    o = Counter(x["outcome"] for v in per.values() for x in v)
    reach = sum(1 for v in per.values() if any(x["outcome"] == "rewrite_correct" for x in v))
    definitive = sum(1 for v in per.values()
                     if any(x["outcome"] == "rewrite_correct" and not x.get("float_sensitive_sf1_only") for x in v))
    out += ["", "## Aggregate", "",
            f"- **reach {reach}** of {len(per)} queries · **{definitive} fully verified** · "
            f"**{reach - definitive} provisional**" + (f" ({', '.join(prov)})" if prov else ""),
            f"- outcomes: {dict(o.most_common())}",
            "",
            "> **ALWAYS report both numbers** — *\"X validated, of which N provisional "
            "(verified at reduced scale because the original doesn't complete at real scale), "
            "and X−N fully verified\"*. And **never** compare `≥X%` (lower bound) with "
            "`X%` (measured) as if they were the same metric.",
            ""]

    txt = "\n".join(out)
    if a.out:
        MARK = "<!-- GENERATED BELOW — do not edit; regenerate with scripts/gen_cell_doc.py -->"
        prefix = ""
        if os.path.exists(a.out):
            old_doc = open(a.out).read()
            if MARK in old_doc:
                prefix = old_doc.split(MARK)[0]
        content = prefix + MARK + "\n\n" + txt
        open(a.out, "w").write(content)

        _h1 = [l for l in content.split("\n") if l.startswith("# ") and not l.startswith("# Cell")]
        _probs = []
        if len(_h1) > 1:
            _probs.append(f"DUPLICATE TITLE ({len(_h1)}x) — narrative concatenated more than once")
        if content.count(MARK) != 1:
            _probs.append(f"GENERATED marker appears {content.count(MARK)}x (expected 1)")
        if not any(l.startswith("| `") for l in content.split("\n")):
            _probs.append("NO per-query TABLE — the generated body didn't make it into the file")
        if _probs:
            print(f"INCONSISTENT DOC — {a.out}")
            for _p in _probs:
                print(f"   · {_p}")
            print("   DO NOT use this doc. Regenerate with `gen_cell_doc.py <store> --out <file>`")
            print("      and NEVER concatenate the narrative by hand — the script already preserves it.")
            sys.exit(3)

        print(f"wrote {a.out}" + (" (narrative preserved)" if prefix.strip() else ""))
    else:
        print(txt)


if __name__ == "__main__":
    main()
