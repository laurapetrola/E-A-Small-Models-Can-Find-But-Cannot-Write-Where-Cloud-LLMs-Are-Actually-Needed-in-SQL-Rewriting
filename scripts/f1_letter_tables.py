#!/usr/bin/env python3
"""Tables and numbers of the response letter (EDBT 2027 #266) under the active frame (`P1_FRAME`, default F1).

Offline: reads only `.cache/suggestions_*`, `queries/**` and the versioned manifests in
`documentation/experiments/revision_edbt27/`. No exclusion list lives here: everything goes through
`f1_frame` (manifest `f1_exclusions.json`).

Outputs:
  R1  - C2 (decomposed) vs C3 (monolithic), TPC-DS/PG, n=5 (LaTeX rows of Table R1);
  R2  - per-query summary over the 2,014 primary runs (LaTeX rows of Table R2);
  REG - regression denominators: completed runs (335/1,067) + discarded timeout records with both
        timings (10, 5 of them negative) = the paper's 340/1,077;
  STR - strata of the uninformed-writer controls (C1 and P1-1b), with q25 SF1 voided by the frame.

  python scripts/f1_letter_tables.py            # print
  python scripts/f1_letter_tables.py --check    # assert the letter's numbers (frame F1 only)
"""
from __future__ import annotations

import collections
import glob
import json
import os
import statistics as st
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)  # the rev_r2_d3* modules open their manifests by a path relative to the root
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import f1_frame as F  # noqa: E402
import rev_r2_d3_compare as D3  # noqa: E402
import rev_r2_d3b_compare as D3B  # noqa: E402
from gen_table_T1 import CELLS, STORE_FILTER  # noqa: E402
from revalidate_all_487 import query_ids  # noqa: E402

Q = query_ids()
SNAPSHOT = ".cache/reval_487_full_gate/final_metrics_snapshot.json"


def et(r):
    return ((r.get("metrics") or {}).get("execution_time") or {}) or {}


def primary(r, store) -> bool:
    """Same filter as T1: the P1 regime in the mixed store, and no writer-less socket timeouts."""
    fl = STORE_FILTER.get(store)
    if fl and fl not in str(r.get("model")):
        return False
    w = r.get("writer")
    w = w.get("model") if isinstance(w, dict) else w
    return not (r.get("outcome") == "timeout" and not w)


def runs_per_query(store):
    per = collections.defaultdict(list)
    for f in sorted(glob.glob(f".cache/suggestions_{store}/*.json")):
        r = json.load(open(f))
        if primary(r, store):
            per[r.get("query_hash")].append((f, r))
    return per


def qnum(q):
    return int(q[1:]) if q[1:].isdigit() else 10 ** 6


# ─────────────────────────────── R1 ───────────────────────────────
def table_r1():
    cells = {"C2": "p1cloud_ceiling_flash", "C3": "control_monolithic_flash_p1"}
    res = {}
    for c, store in cells.items():
        out = {}
        for h, v in runs_per_query(store).items():
            l5 = [(f, r) for f, r in v[:5] if F.accepted(r, f)]
            g = [r["improvement_pct"] for _, r in l5 if r.get("improvement_pct") is not None]
            scale = {"SF20" if F.full_scale(r, "TPC-DS", f) else "SF1"
                     for f, r in v if F.accepted(r, f)}
            out[Q[h]] = dict(k5=len(l5), med=round(st.median(g), 1) if g else None, scale=scale)
        res[c] = out
    rows = []
    for q in sorted(res["C2"], key=qnum):
        a, b = res["C2"][q], res["C3"][q]
        fm = lambda v: "--" if v is None else f"{v:.1f}"  # noqa: E731
        d = "" if a["med"] is None or b["med"] is None else f"{a['med'] - b['med']:+.1f}"
        dd = ("\\textbf{" + d + "}") if d and abs(float(d)) > 5 else d
        sc = lambda s: "/".join(sorted(s))  # noqa: E731
        rows.append(f"\\texttt{{{q}}} & {a['k5']}/5 & {fm(a['med'])} & {sc(a['scale'])} & "
                    f"{b['k5']}/5 & {fm(b['med'])} & {sc(b['scale'])} & {dd} \\\\")
    return res, rows


# ─────────────────────────────── R2 + REG ───────────────────────────────
def table_r2():
    agg = collections.defaultdict(lambda: dict(acc=0, meas=[], lb=0, comp=0, reg=0, cells=set(), ds=None))
    discarded = collections.Counter()
    for store, lab in CELLS.items():
        ds = lab[2]
        for f in glob.glob(f".cache/suggestions_{store}/*.json"):
            r = json.load(open(f))
            fl = STORE_FILTER.get(store)
            if fl and fl not in str(r.get("model")):
                continue
            x = et(r)
            both = bool(x.get("original_ms") and x.get("optimized_ms"))
            if not primary(r, store):  # discarded timeout: not a run, but counted in 340/1,077
                if both:
                    discarded["comp"] += 1
                    discarded["reg"] += (x.get("improvement_pct") or 0) < 0
                continue
            A = agg[Q[r["query_hash"]]]
            A["ds"] = ds
            if both:
                A["comp"] += 1
                A["reg"] += x.get("improvement_pct") is not None and x["improvement_pct"] < 0
            if F.accepted(r, f):
                A["acc"] += 1
                A["cells"].add(store)
                if both:
                    A["meas"].append(x["improvement_pct"])
                elif x.get("improvement_lower_bound_pct") is not None:
                    A["lb"] += 1
    rows = []
    for q, A in sorted(((q, A) for q, A in agg.items() if A["ds"] == "TPC-DS"), key=lambda kv: qnum(kv[0])):
        m = A["meas"]
        rows.append(f"\\texttt{{{q}}} & {len(A['cells'])} & {A['acc']} & {len(m)} & "
                    f"{('%.1f' % st.median(m)) if m else '--'} & {A['lb']} & {A['reg']}/{A['comp']} \\\\")
    J = [A for A in agg.values() if A["ds"] == "IMDb"]
    mj = [v for A in J for v in A["meas"]]
    rows.append(f"JOB ({len(J)}) & -- & {sum(A['acc'] for A in J)} & {len(mj)} & {st.median(mj):.1f} & "
                f"{sum(A['lb'] for A in J)} & {sum(A['reg'] for A in J)}/{sum(A['comp'] for A in J)} \\\\")
    T = list(agg.values())
    mt = [v for A in T for v in A["meas"]]
    tot = dict(acc=sum(A["acc"] for A in T), meas=len(mt), med=round(st.median(mt), 1),
               lb=sum(A["lb"] for A in T), reg=sum(A["reg"] for A in T), comp=sum(A["comp"] for A in T))
    rows.append(f"TOTAL & & {tot['acc']} & {tot['meas']} & {tot['med']:.1f} & {tot['lb']} & "
                f"{tot['reg']}/{tot['comp']} \\\\")
    return tot, dict(discarded), rows


# ─────────────────────────────── STR ───────────────────────────────
OK = lambda r: r.get("outcome") == "rewrite_correct"  # noqa: E731  (q25 SF1 already arrives as "excluded")


def strata(PAIRS, QNAME, A, B):
    def stratum(p):
        if p["sigma_null"]:
            return "null"
        if p["c1_outcome"] == "rewrite_correct":
            return "G1" if p["c1_strategy_attempts"] == 1 else "G2"
        return "G3"
    tab = collections.Counter()
    cov = {"A": set(), "B": set()}
    cov20 = {"A": set(), "B": set()}
    for h, q in QNAME.items():
        ps = [p for p in PAIRS if p["query_hash"] == h]
        for p, ra, rb in zip(ps, A.get(h, []), B.get(h, [])):
            s = stratum(p)
            tab[(s, "n")] += 1
            tab[("all", "n")] += 1
            for arm, r in (("A", ra), ("B", rb)):
                ok = OK(r)
                tab[(s, arm)] += ok
                tab[("all", arm)] += ok
                if ok:
                    cov[arm].add(q)
                    if not D3B.sf1_dependent(r):
                        cov20[arm].add(q)
    tri = lambda s: (tab[(s, "A")], tab[(s, "B")], tab[(s, "n")])  # noqa: E731
    return {
        "runs": tab[("all", "n")], "A": tab[("all", "A")], "B": tab[("all", "B")],
        "cov": (len(cov["A"]), len(cov["B"])), "cov20": (len(cov20["A"]), len(cov20["B"])),
        "invoked": (tab[("all", "A")] - tab[("null", "A")], tab[("all", "B")] - tab[("null", "B")],
                    tab[("all", "n")] - tab[("null", "n")]),
        "G1": tri("G1"), "G2": tri("G2"), "G3": tri("G3"), "null": tri("null"),
        "G1+G2": tuple(x + y for x, y in zip(tri("G1"), tri("G2"))),
    }


def controls():
    out = {}
    for lab, M, a_st, b_st, s_st, redo in (
            ("C1", D3, "suggestions_rev_r2_uninformed_flash", "suggestions_rev_r2_paired_c1_flash",
             "suggestions_p1cloud_qwen_flash", False),
            ("P1-1b", D3B, "suggestions_rev_r2b_uninformed_flash", "suggestions_rev_r2b_paired_p1_1b_flash",
             "suggestions_p1cloud_mistral_flash", True)):
        PAIRS = M.MAN["pairs"]
        QNAME = {p["query_hash"]: p["query"] for p in PAIRS}
        A, _ = M.load(a_st)
        B, _ = M.load(b_st)
        if redo:
            Rd, _ = D3B.load(D3B.REDO)
            B, _ = D3B.substitute(B, Rd)
        S, _ = M.load(s_st, only_files={p["c1_file"] for p in PAIRS})
        res = strata(PAIRS, QNAME, A, B)
        res["original"] = (sum(OK(r) for v in S.values() for r in v), sum(len(v) for v in S.values()))
        res["nq"] = len(set(QNAME.values()))
        out[lab] = res
    return out


# ─────────────────────────────── check ───────────────────────────────
EXPECTED_F1 = {
    "R2_total": dict(acc=447, meas=313, med=29.5, lb=134, reg=335, comp=1067),
    "discarded": dict(comp=10, reg=5),
    "C1": {"cov": (13, 10), "A": 28, "B": 24, "runs": 63, "invoked": (28, 24, 61), "G1+G2": (18, 19, 29)},
    "P1-1b": {"cov": (13, 9), "cov20": (8, 6), "A": 31, "B": 19, "runs": 63, "invoked": (30, 19, 58),
              "G1": (18, 13, 24), "original": (34, 63)},
}


def main():
    print(F.describe())
    r1, l1 = table_r1()
    print("\n%% -- Table R1 (C2 vs C3, TPC-DS/PG, n=5)")
    print("\n".join(l1))
    tot, disc, l2 = table_r2()
    print("\n%% -- Table R2 (per-query summary)")
    print("\n".join(l2))
    print("\n## REG - regression denominators")
    print(f"completed runs with both timings: {tot['reg']}/{tot['comp']} negative")
    print(f"discarded timeout records with both timings: {disc.get('comp', 0)} ({disc.get('reg', 0)} negative)")
    print(f"paper (all records): {tot['reg'] + disc.get('reg', 0)}/{tot['comp'] + disc.get('comp', 0)}")
    ctl = controls()
    print("\n## STR - uninformed-writer controls (A = generic instruction, B = recorded sigma)")
    for lab, s in ctl.items():
        print(f"[{lab}] A {s['cov'][0]}/{s['nq']} queries ({s['A']}/{s['runs']} runs; {s['cov20'][0]}/{s['nq']} SF20) "
              f"vs B {s['cov'][1]}/{s['nq']} ({s['B']}/{s['runs']}; {s['cov20'][1]}/{s['nq']} SF20)")
        ia, ib, n = s["invoked"]
        print(f"   invoked (non-null sigma): {ia}/{n} vs {ib}/{n}")
        for g in ("G1", "G2", "G3", "G1+G2", "null"):
            a, b, n = s[g]
            print(f"   {g:6s}: {a}/{n} vs {b}/{n}")
        print(f"   original cell (same {s['original'][1]} runs): {s['original'][0]}/{s['original'][1]}"
              f" · B {s['B']}/{s['runs']} vs original {s['original'][0]}/{s['original'][1]}")
    if "--check" in sys.argv[1:]:
        assert F.FRAME == "F1", "--check applies to frame F1 only"
        snap = json.load(open(SNAPSHOT))["frames"]["F1_principal"]["c2_vs_c3"]
        for c in ("C2", "C3"):
            for q, v in snap[c]["per_query"].items():
                assert (r1[c][q]["k5"], r1[c][q]["med"]) == (v["k5"], v["med_gain"]), (c, q)
        E = EXPECTED_F1
        assert tot == E["R2_total"], tot
        assert disc == E["discarded"], disc
        for lab in ("C1", "P1-1b"):
            for k, v in E[lab].items():
                assert ctl[lab][k] == v, (lab, k, ctl[lab][k], v)
        print("\nCHECK OK (frame F1; R1 also matches the snapshot)")


if __name__ == "__main__":
    main()
