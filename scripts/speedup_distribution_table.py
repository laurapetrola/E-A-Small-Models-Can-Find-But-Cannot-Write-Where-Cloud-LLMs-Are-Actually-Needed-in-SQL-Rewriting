#!/usr/bin/env python3
"""R1-D3 / R2-D7 — SPEEDUP DISTRIBUTION, REGRESSIONS, AGGREGATE REDUCTION AND AMORTIZATION.

WHAT THE REVIEWERS ASKED FOR, which the land count does not answer: a land says *how many*
   queries got faster; it does not say *by how much*, nor how many got WORSE, nor whether the advice pays for itself.
   This script reads the stores (it does not touch the database) and produces the four things:
     1. speedup distribution — median, mean, GEOMETRIC mean, percentiles;
     2. regressions — % of executions that got worse and the MAGNITUDE of the worst (tail risk);
     3. aggregate workload reduction — summed baseline vs. best accepted rewrite, per cell;
     4. amortization break-even — how many repeated executions pay for the inference.

PITFALL NUMBER ONE: DO NOT MIX A LOWER BOUND WITH A MEASUREMENT. When the original blows past the
   budget, the store records `original_floor_ms` + `improvement_lower_bound_pct` — a "≥ X%", not an
   "X%". Putting them in the same statistic once produced an "89%" that did not exist (it was a mix of
   `≥X%` with measurements). Here the two sets are counted and reported SEPARATELY, always.
   And the lower-bound ones are the HEAVY queries — where the real gain is LARGER. ⇒ Reporting the
   median over the measured ones only is CONSERVATIVE, and that has to be said in the paper.

PITFALL NUMBER TWO: THE LABELER IS NOT PART OF THE ADVISOR. `metrics.total_inference_ms` adds up
   FIND + WRITE + **labeler**, and the labeler is our MEASUREMENT instrument (it labels the discovered
   technique), not a cost a user would pay. Including it INFLATES the break-even. That is why the
   break-even comes out in TWO versions, and the product one is the one that excludes the labeler.

REGRESSION LIVES OUTSIDE THE LANDS. A rewrite that passes S=1 but is SLOWER is `no_gain`,
   not `rewrite_correct`. ⇒ The regression sweep covers ALL outcomes with both times
   measured; looking only at the lands would give 0% regression by construction.

Usage:
    .venv/bin/python scripts/speedup_distribution_table.py
    .venv/bin/python scripts/speedup_distribution_table.py --latex   # table body for the appendix
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
import re
import statistics as st
from collections import defaultdict

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def rotulos() -> dict[str, tuple]:
    """The canonical map of the 28 cells, read from gen_table_T1.py — do not duplicate it here.
    A second copy would silently diverge, and the published number would come from one of them."""
    src = open(os.path.join(RAIZ, "scripts", "gen_table_T1.py")).read()
    blk = src[src.index("ROTULO = {"):src.index("FILTRO =")]
    out = {}
    for m in re.finditer(
        r'"([^"]+)":\s*\(\s*"([^"]*)",\s*"([^"]*)",\s*"([^"]*)",\s*"([^"]*)",\s*"([^"]*)",\s*"([^"]*)"\s*\)',
        blk,
    ):
        out[m.group(1)] = m.groups()[1:]
    return out


def carregar() -> list[dict]:
    recs = []
    for store, (cod, arm, ds, eng, acha, escreve) in rotulos().items():
        d = os.path.join(RAIZ, ".cache", "suggestions_" + store)
        if not os.path.isdir(d):
            d = os.path.join(RAIZ, ".cache", store)
        for f in glob.glob(os.path.join(d, "*.json")):
            try:
                r = json.load(open(f))
            except Exception:
                continue
            # T1's FILTRO: `tpcds_mysql` is a MIXED store (plan + noplan regime); only noplan is P1.
            if store == "tpcds_mysql" and "noplan" not in (r.get("model") or ""):
                continue
            r["_cod"], r["_arm"], r["_ds"], r["_eng"] = cod, arm, ds, eng
            recs.append(r)
    return recs


def et(r: dict) -> dict:
    return ((r.get("metrics") or {}).get("execution_time") or {}) or {}


def geo(xs: list[float]) -> float | None:
    xs = [x for x in xs if x and x > 0]
    return math.exp(sum(math.log(x) for x in xs) / len(xs)) if xs else None


def pct(xs: list[float], p: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    k = (len(xs) - 1) * p
    lo, hi = math.floor(k), math.ceil(k)
    return xs[lo] if lo == hi else xs[lo] * (hi - k) + xs[hi] * (k - lo)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--latex", action="store_true", help="prints the LaTeX body of the appendix table")
    ap.add_argument("--out", default=".cache/_r1d3_speedup_distribution.json")
    a = ap.parse_args()

    recs = carregar()
    lands = [r for r in recs if r.get("outcome") == "rewrite_correct"]

    # ── 1. SPEEDUP DISTRIBUTION ────────────────────────────────────────────────────────────
    # `medidos` requires original_ms AND optimized_ms. `limite` are the ones that only have the "≥".
    medidos = [r for r in lands if et(r).get("original_ms") and et(r).get("optimized_ms")]
    limite = [r for r in lands if not et(r).get("original_ms") and et(r).get("improvement_lower_bound_pct")]
    melhoria = [et(r)["improvement_pct"] for r in medidos if et(r).get("improvement_pct") is not None]
    speedup = [et(r)["original_ms"] / et(r)["optimized_ms"] for r in medidos if et(r)["optimized_ms"]]
    lb = [et(r)["improvement_lower_bound_pct"] for r in limite]

    print("=" * 78)
    print("1. SPEEDUP DISTRIBUTION  (only lands with a MEASURED gain)")
    print("=" * 78)
    print(f"  runs in the corpus  : {len(recs)}")
    print(f"  lands (S=1 + gain)  : {len(lands)}")
    print(f"  ├─ MEASURED gain    : {len(medidos)}")
    print(f"  └─ LOWER BOUND only : {len(limite)}   NOT included in the statistics below")
    if melhoria:
        print(f"\n  improvement %  median {st.median(melhoria):6.1f}   mean {st.fmean(melhoria):6.1f}")
        print(f"              p25 {pct(melhoria,.25):5.1f} · p50 {pct(melhoria,.50):5.1f} · "
              f"p75 {pct(melhoria,.75):5.1f} · p90 {pct(melhoria,.90):5.1f}")
        print(f"              range {min(melhoria):.1f} to {max(melhoria):.1f}")
    if speedup:
        print(f"\n  speedup   GEOMETRIC mean {geo(speedup):.2f}x   median {st.median(speedup):.2f}x")
        print(f"              max {max(speedup):.1f}x · min {min(speedup):.2f}x")
        # THE MAXIMUM IS GARBAGE WHEN THE BASELINE IS SUB-SECOND. A ratio of 155,500x comes from an
        #    original of ~0.2 ms: it is division by almost-zero, not an optimization of five orders of
        #    magnitude. ⇒ NEVER cite the raw maximum in the paper. The geometric mean over the
        #    >1s subset is the defensible number, and that is the one reported.
        sub = [et(r)["original_ms"] / et(r)["optimized_ms"] for r in medidos
               if et(r)["optimized_ms"] and et(r)["original_ms"] > 1000]
        if sub:
            print(f"  baseline >1s only (n={len(sub)}): geometric {geo(sub):.2f}x · "
                  f"median {st.median(sub):.2f}x · max {max(sub):.1f}x")
            print("     THIS is the speedup to cite — the global maximum comes from a sub-ms baseline")
    if lb:
        print(f"\n  the {len(lb)} lower-bound ones: median ≥{st.median(lb):.1f}% "
              f"(they are the HEAVY queries ⇒ the measured set is CONSERVATIVE)")

    # ── 2. REGRESSIONS ─────────────────────────────────────────────────────────────────────────
    # Over ALL outcomes with both times: a slower rewrite is `no_gain`.
    comparaveis = [r for r in recs if et(r).get("original_ms") and et(r).get("optimized_ms")]
    piores = [(et(r)["improvement_pct"], r) for r in comparaveis
              if et(r).get("improvement_pct") is not None and et(r)["improvement_pct"] < 0]
    print("\n" + "=" * 78)
    print("2. REGRESSIONS  (rewrite SLOWER than the original) — tail risk")
    print("=" * 78)
    print(f"  executions with both times measured  : {len(comparaveis)}")
    print(f"  of which REGRESSED                   : {len(piores)}"
          f"  ({100*len(piores)/len(comparaveis):.1f}%)" if comparaveis else "")
    if piores:
        # A PERCENTAGE OVER A SUB-SECOND BASELINE IS NOISE, NOT TAIL RISK. An original of
        #    0.2 ms that becomes 200 ms is "−100,000%" and means nothing operationally: it is
        #    200 ms. Reporting only the percentage produces a number the reviewer destroys in one
        #    line. ⇒ Split by the SAME bands as the gain threshold (executor.py:109) and give the
        #    tail risk also in ABSOLUTE MILLISECONDS, which is what hurts in practice.
        def banda(ms: float) -> str:
            return "<=1s" if ms <= 1000 else ("1-10s" if ms <= 10000 else ">10s")

        for b in ("<=1s", "1-10s", ">10s"):
            sub = [(p, r) for p, r in piores if banda(et(r)["original_ms"]) == b]
            comp = [r for r in comparaveis if banda(et(r)["original_ms"]) == b]
            if not comp:
                continue
            mags = sorted(p for p, _ in sub)
            abs_ms = sorted(et(r)["optimized_ms"] - et(r)["original_ms"] for _, r in sub)
            print(f"  baseline {b:6s} n={len(comp):4d}  regressed {len(sub):3d} "
                  f"({100*len(sub)/len(comp):5.1f}%)", end="")
            if mags:
                print(f"  median {st.median(mags):7.1f}%  worst +{abs_ms[-1]:.0f}ms")
            else:
                print()
        abs_all = sorted(((et(r)["optimized_ms"] - et(r)["original_ms"]), p, r) for p, r in piores)
        print("  the 5 worst in ABSOLUTE TIME (what a user would feel):")
        for d_ms, p, r in abs_all[-5:][::-1]:
            e = et(r)
            print(f"    +{d_ms:9.0f}ms ({p:9.1f}%)  {r['_cod']:8s} {r.get('outcome',''):16s} "
                  f"{e['original_ms']:9.0f} -> {e['optimized_ms']:9.0f}ms")
        aceitas = [p for p, r in piores if r.get("outcome") == "rewrite_correct"]
        print(f"  regressions ACCEPTED as a land: {len(aceitas)}" +
              ("   ⇒ the gain threshold is working" if not aceitas else "   INVESTIGATE"))

    # ── 3. AGGREGATE WORKLOAD REDUCTION, per cell ───────────────────────────────────────────
    # Per (cell, query): median of the baseline vs BEST accepted rewrite. Median, not a sum of
    #    runs: n varies per cell, and summing runs would give weight to whoever ran more times.
    print("\n" + "=" * 78)
    print("3. AGGREGATE WORKLOAD REDUCTION  (only queries with a measured-gain land)")
    print("=" * 78)
    porcel = defaultdict(lambda: defaultdict(lambda: {"base": [], "opt": []}))
    for r in medidos:
        s = porcel[r["_cod"]][r.get("query_hash")]
        s["base"].append(et(r)["original_ms"])
        s["opt"].append(et(r)["optimized_ms"])
    print(f"  {'cell':9s} {'queries':>7s} {'baseline(s)':>12s} {'best(s)':>11s} {'reduction':>9s}")
    agreg = {}
    for cod in sorted(porcel):
        qs = porcel[cod]
        b = sum(st.median(v["base"]) for v in qs.values()) / 1000
        o = sum(min(v["opt"]) for v in qs.values()) / 1000
        red = 100 * (b - o) / b if b else 0
        agreg[cod] = {"queries": len(qs), "baseline_s": round(b, 2), "melhor_s": round(o, 2),
                      "reducao_pct": round(red, 1)}
        print(f"  {cod:9s} {len(qs):7d} {b:12.2f} {o:11.2f} {red:8.1f}%")
    print("  `best` = the FASTEST accepted rewrite per query ⇒ it is a CEILING per cell,")
    print("     not what a single execution delivers. Declare it as such.")

    # ── 4. AMORTIZATION BREAK-EVEN ──────────────────────────────────────────────────────────
    # ceil(T_inference / (T_baseline - T_rewrite)) = repeated executions to pay for the advice.
    print("\n" + "=" * 78)
    print("4. AMORTIZATION BREAK-EVEN  (repeated executions to pay for the inference)")
    print("=" * 78)
    be_prod, be_tot = [], []
    for r in medidos:
        e, m = et(r), (r.get("metrics") or {})
        poupa = e["original_ms"] - e["optimized_ms"]
        if poupa <= 0:
            continue
        tot = m.get("total_inference_ms") or r.get("inference_ms")
        # The labeler is OUR instrument, not a user cost ⇒ out of the product number.
        prod = (tot - (m.get("labeler_inference_ms") or 0)) if tot else None
        if prod:
            be_prod.append(math.ceil(prod / poupa))
        if tot:
            be_tot.append(math.ceil(tot / poupa))
    for rot, xs in (("PRODUCT (FIND+WRITE, no labeler)", be_prod),
                    ("with the labeler included", be_tot)):
        if xs:
            print(f"  {rot:36s} n={len(xs):3d}  median {st.median(xs):6.0f}x  "
                  f"p25 {pct(xs,.25):5.0f}x · p75 {pct(xs,.75):6.0f}x  "
                  f"min {min(xs)}x · max {max(xs)}x")
    # MEASURED 21/11: the labeler does NOT move the median (134x in both) — it only moves the tail (p25 18 vs
    #    21, max 574k vs 724k). Do not write that "the labeler inflates the break-even": the data do not
    #    support that for the central tendency. Excluding it is still correct by DEFINITION (it is
    #    our instrument), not by effect size. Report the measured effect, not the presumed one.
    if be_prod and be_tot:
        d = st.median(be_tot) - st.median(be_prod)
        print(f"  effect of the labeler on the median: {d:+.0f} executions ⇒ "
              + ("negligible; excluding it is a matter of DEFINITION, not of magnitude"
                 if abs(d) < 5 else "material, use the PRODUCT line"))
    # THE BREAK-EVEN ONLY MEANS SOMETHING FOR A BASELINE >1s. With a sub-second baseline the saving is
    #    milliseconds, and dividing ~90 s of inference by 0.5 ms gives 574,457 executions — a number that
    #    describes the arithmetic, not the engineering. ⇒ The line below is the one that goes into the paper.
    be_pesado = []
    for r in medidos:
        e, m = et(r), (r.get("metrics") or {})
        poupa = e["original_ms"] - e["optimized_ms"]
        tot = m.get("total_inference_ms") or r.get("inference_ms")
        if poupa > 0 and tot and e["original_ms"] > 1000:
            be_pesado.append(math.ceil((tot - (m.get("labeler_inference_ms") or 0)) / poupa))
    if be_pesado:
        print(f"\n  baseline >1s ONLY (n={len(be_pesado)}): median {st.median(be_pesado):.0f}x · "
              f"p25 {pct(be_pesado,.25):.0f}x · p75 {pct(be_pesado,.75):.0f}x · max {max(be_pesado)}x")
        print(f"     {100*sum(1 for x in be_pesado if x<=10)/len(be_pesado):.0f}% pay for themselves in "
              f"≤10 executions · {100*sum(1 for x in be_pesado if x<=100)/len(be_pesado):.0f}% in ≤100")
        print("     THIS is the line to cite; the global one is contaminated by sub-second baselines")

    saida = {
        "runs_corpus": len(recs), "lands": len(lands),
        "ganho_medido": len(medidos), "so_limite_inferior": len(limite),
        "melhoria_pct": {"mediana": round(st.median(melhoria), 2) if melhoria else None,
                         "media": round(st.fmean(melhoria), 2) if melhoria else None,
                         "p25": pct(melhoria, .25), "p75": pct(melhoria, .75), "p90": pct(melhoria, .90)},
        "speedup": {"geometrico": round(geo(speedup), 3) if speedup else None,
                    "mediana": round(st.median(speedup), 3) if speedup else None,
                    "max": round(max(speedup), 2) if speedup else None},
        "regressoes": {"comparaveis": len(comparaveis), "n": len(piores),
                       "pct": round(100 * len(piores) / len(comparaveis), 2) if comparaveis else None,
                       "pior_pct": round(min(p for p, _ in piores), 2) if piores else None},
        "reducao_agregada_por_celula": agreg,
        "break_even": {"produto_mediana": st.median(be_prod) if be_prod else None,
                       "com_labeler_mediana": st.median(be_tot) if be_tot else None},
    }
    json.dump(saida, open(os.path.join(RAIZ, a.out), "w"), indent=1, ensure_ascii=False)
    print(f"\n  → {a.out}")

    if a.latex:
        print("\n" + "=" * 78)
        print("LaTeX BODY (appendix) — check against the output above before pasting")
        print("=" * 78)
        print(r"\textbf{Cell} & \textbf{Queries} & \textbf{Baseline (s)} & "
              r"\textbf{Best accepted (s)} & \textbf{Reduction} \\")
        print(r"\midrule")
        for cod, v in sorted(agreg.items()):
            print(f"{cod} & {v['queries']} & {v['baseline_s']:.2f} & {v['melhor_s']:.2f} & "
                  f"{v['reducao_pct']:.1f}\\% \\\\")


if __name__ == "__main__":
    main()
