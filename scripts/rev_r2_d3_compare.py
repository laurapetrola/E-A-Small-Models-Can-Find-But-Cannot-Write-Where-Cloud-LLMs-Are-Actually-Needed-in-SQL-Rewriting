#!/usr/bin/env python3
"""R2-D3 / R2-R2 (EDBT 2027 revision, #266) — consolidation: Arm A (generic σ) × Arm B (real σ from C1)
× original C1 (August, drift reference).

CRITERIA FIXED BEFORE SEEING THE RESULTS (written while the batch was running, 04/12):
  - REAL run = any record EXCEPT a client socket timeout (`outcome=timeout` with no writer
    and no σ). This is the v1 rule; those records are counted separately, never in the denominator.
  - n = 3 per query in ALL arms. C1 has n=5 ⇒ truncated to the FIRST 3 real runs in chronological
    order — the SAME 63 that fed Arm B (manifest `arm_b_pairing_c1.json`).
  - coverage (k/21)    = queries with ≥1 `rewrite_correct` in their 3 runs.
  - coverage SF20      = same, counting only full-scale lands (T7 rule, added 13/12 in the revision:
                         SF1-dependent = floor OR float_sensitive OR perf_scale == "SF1").
  - acceptance (m/63)  = runs with `rewrite_correct`.
  - mech_f             = runs with `mechanics_failed`.
  - S=1 (equivalence)  = runs that PASSED the gate: `rewrite_correct` + `no_gain`
                         (`no_gain` = S=1 with no gain above the proportional threshold).
  - speedup            = median + IQR over MEASURED gain only; lower bounds (`original_floor_ms`)
                         counted separately, NEVER mixed (lesson of the "89%" that did not exist).
  - pairing            = in Arm B, the trace's `paired_strategy_id` must match the manifest's
                         `sigma_id`. Read from DISK (the HTTP response has already dropped fields once).
"""
from __future__ import annotations

import glob
import json
import os
import statistics as st
import sys
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
# 2026-12-22, FRAME F1: q25 lands on SF1 (vacuous) are removed through the manifest `f1_exclusions.json`:
#   `controles_q25_sf1` in arms A/B and `S2_q25_sf1` in the original cell. The run stays in the
#   denominator (effective outcome = "excluded"). `P1_FRAME=base` reproduces the pre-revalidation numbers.
import f1_frame as F  # noqa: E402

MAN = json.load(open("documentation/experiments/revision_edbt27/arm_b_pairing_c1.json"))
QNAME = {p["query_hash"]: p["query"] for p in MAN["pairs"]}
C1_FILES = {p["c1_file"] for p in MAN["pairs"]}


def is_socket_timeout(r: dict) -> bool:
    return r.get("outcome") == "timeout" and not r.get("writer") and not r.get("replay_null_sigma")


def load(store: str, only_files: set[str] | None = None, n: int = 3):
    per = defaultdict(list); sock = 0
    for f in sorted(glob.glob(f".cache/{store}/*.json")):
        if only_files is not None and os.path.basename(f) not in only_files:
            continue
        r = json.load(open(f))
        if is_socket_timeout(r):
            sock += 1; continue
        if r.get("outcome") == "rewrite_correct" and (F.control_excluded(f) or F.excluded(f)):
            r["outcome"] = "excluded"
        per[r.get("query_hash")].append(r)
    return {h: v[:n] for h, v in per.items()}, sock


def sf1_dependent(r: dict) -> bool:
    """Full-scale (SF20) rule — same as `gen_table_T1.py` / `rev_r1_sf20_primary.py`."""
    e = ((r.get("metrics") or {}).get("execution_time") or {}) or {}
    return (bool(e.get("original_floor_ms")) or bool(r.get("float_sensitive_sf1_only"))
            or e.get("perf_scale") == "SF1")


def pct(xs, p):
    xs = sorted(xs); k = (len(xs) - 1) * p; lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def summarize(name: str, per: dict, sock: int) -> dict:
    runs = [r for v in per.values() for r in v]
    oc = Counter(r.get("outcome") for r in runs)
    landq = {QNAME.get(h, h[:8]) for h, v in per.items() if any(r.get("outcome") == "rewrite_correct" for r in v)}
    landq_sf20 = {QNAME.get(h, h[:8]) for h, v in per.items()
                  if any(r.get("outcome") == "rewrite_correct" and not sf1_dependent(r) for r in v)}
    med, lb = [], []
    for r in runs:
        if r.get("outcome") != "rewrite_correct":
            continue
        e = (r.get("metrics") or {}).get("execution_time") or {}
        if e.get("improvement_pct") is not None:
            med.append(e["improvement_pct"])
        elif e.get("improvement_lower_bound_pct") is not None:
            lb.append(e["improvement_lower_bound_pct"])
    m = (r.get("metrics") or {} for r in runs)
    tin = tout = calls = 0
    for x in m:
        tin += x.get("writer_tokens_in") or 0; tout += x.get("writer_tokens_out") or 0
        calls += x.get("writer_calls") or 0
    return {"arm": name, "queries": len(per), "runs": len(runs), "socket_timeouts": sock,
            "coverage": len(landq), "coverage_sf20": len(landq_sf20), "acceptance": oc["rewrite_correct"],
            "mech_f": oc["mechanics_failed"], "s1": oc["rewrite_correct"] + oc["no_gain"],
            "sem_d": oc["equivalence_failed_semantic"] + oc["equivalence_failed_structural"],
            "other": {k: v for k, v in oc.items() if k not in ("rewrite_correct", "no_gain",
                       "mechanics_failed", "equivalence_failed_semantic", "equivalence_failed_structural")},
            "med": round(st.median(med), 1) if med else None,
            "iqr": (round(pct(med, .25), 1), round(pct(med, .75), 1)) if len(med) >= 2 else None,
            "n_med": len(med), "n_lb": len(lb), "lb_med": round(st.median(lb), 1) if lb else None,
            "land_queries": landq, "tok_in": tin, "tok_out": tout, "calls": calls}


def main() -> None:
    A_per, A_sock = load("suggestions_rev_r2_uninformed_flash")
    B_per, B_sock = load("suggestions_rev_r2_paired_c1_flash")
    C_per, C_sock = load("suggestions_p1cloud_qwen_flash", only_files=C1_FILES)
    R = [summarize("A · generic σ (Dec)", A_per, A_sock),
         summarize("B · σ from C1, re-run (Dec)", B_per, B_sock),
         summarize("original C1 (Aug) · same 63", C_per, C_sock)]

    print("| arm | runs | coverage | coverage (SF20) | acceptance | S=1 | sem_d | mech_f | speedup median [IQR] (n measured · n LB) | socket TO |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for x in R:
        iqr = f"[{x['iqr'][0]}–{x['iqr'][1]}]" if x["iqr"] else "—"
        print(f"| {x['arm']} | {x['runs']} | **{x['coverage']}/21** | {x['coverage_sf20']}/21 | {x['acceptance']}/{x['runs']} | "
              f"{x['s1']}/{x['runs']} | {x['sem_d']} | {x['mech_f']} | {x['med']}% {iqr} "
              f"({x['n_med']} · {x['n_lb']}) | {x['socket_timeouts']} |")
    for x in R:
        if x["other"]:
            print(f"  other outcomes in {x['arm']}: {x['other']}")

    A, B, C = (set(x["land_queries"]) for x in R)
    srt = lambda s: sorted(s, key=lambda q: int(q[1:]) if q[1:].isdigit() else 999)
    print("\n── per-query intersection (coverage) ──")
    print(f"  A ∩ B (both)         : {len(A & B):2d}  {srt(A & B)}")
    print(f"  B only (real σ helps): {len(B - A):2d}  {srt(B - A)}")
    print(f"  A only (generic does): {len(A - B):2d}  {srt(A - B)}")
    print(f"  neither              : {21 - len(A | B):2d}  {srt(set(MAN_Q) - (A | B))}")
    print(f"\n── API drift: B (Dec) × C1 (Aug), SAME σ ──  B only: {srt(B - C)} · C1 only: {srt(C - B)}")

    # pairing verified on DISK
    matched = tot = 0; failures = []
    for h, v in B_per.items():
        pairs_q = [p for p in MAN["pairs"] if p["query_hash"] == h]
        for p, r in zip(pairs_q, v):
            if p["sigma_null"]:
                continue
            tot += 1
            if r.get("paired_strategy_id") == p["sigma_id"]:
                matched += 1
            else:
                failures.append((p["query"], p["k"], p["sigma_id"], r.get("paired_strategy_id")))
    print(f"\n── σ pairing manifest→trace (DISK): {matched}/{tot} match" + (f" · {failures[:4]}" if failures else ""))

    # ── STRATIFICATION by the advantage of σ_final — 3 STRATA (amendment 04/12 19:08, BEFORE the results) ──
    # The previous version compared 23 × 38, and the 38 mixed 6 accepted with 32 not accepted in C1: it did not
    # isolate the advantage. The advantage only exists where σ_final SURVIVED the feedback AND was accepted (G2).
    #   G1 = accepted on attempt 1 (σ_final = σ₁, no advantage) · G2 = accepted on 2–3 (the only possible
    #   advantage) · G3 = not accepted in C1 (the 3rd failed σ) · nulls separately.
    def stratum(p):
        if p["sigma_null"]:
            return "null"
        if p["c1_outcome"] == "rewrite_correct":
            return "G1 accepted@1" if p["c1_strategy_attempts"] == 1 else "G2 accepted@2-3"
        return "G3 not accepted"
    strata = {k: [0, 0] for k in ("G1 accepted@1", "G2 accepted@2-3", "G3 not accepted", "null")}
    for h, v in B_per.items():
        for p, r in zip([p for p in MAN["pairs"] if p["query_hash"] == h], v):
            e = strata[stratum(p)]
            e[1] += 1
            e[0] += r.get("outcome") == "rewrite_correct"
    print("── Arm B per stratum (the σ_final advantage is only possible in G2):")
    for k, (a, n) in strata.items():
        print(f"   {k:15s} acceptance {a}/{n}" + (f" = {100*a/n:.0f}%" if n else ""))
    tot_land = sum(a for a, _ in strata.values()); tot = sum(n for _, n in strata.values())
    g2_land = strata["G2 accepted@2-3"][0]
    if tot:
        print(f"   MAXIMUM impact of the advantage: overall acceptance {tot_land}/{tot} = {100*tot_land/tot:.0f}% · "
              f"worst case (the {g2_land} G2 lands counted as not accepted) "
              f"{tot_land-g2_land}/{tot} = {100*(tot_land-g2_land)/tot:.0f}%")

    # ── A × B per stratum (same (q, k)) + cut without null σ ──
    tab = {k: [0, 0, 0] for k in strata}
    for h, v in B_per.items():
        ps = [p for p in MAN["pairs"] if p["query_hash"] == h]
        for p, ra, rb in zip(ps, A_per.get(h, []), v):
            t = tab[stratum(p)]
            t[0] += 1; t[1] += ra.get("outcome") == "rewrite_correct"; t[2] += rb.get("outcome") == "rewrite_correct"
    print("── A × B per stratum:")
    for k, (n, a, b) in tab.items():
        print(f"   {k:15s} A {a}/{n} · B {b}/{n}")
    ok = [t for k, t in tab.items() if k in ("G1 accepted@1", "G2 accepted@2-3")]
    nn = [t for k, t in tab.items() if k != "null"]
    print(f"   original σ accepted (G1+G2): A {sum(t[1] for t in ok)}/{sum(t[0] for t in ok)} · "
          f"B {sum(t[2] for t in ok)}/{sum(t[0] for t in ok)}")
    print(f"   without null σ: A {sum(t[1] for t in nn)}/{sum(t[0] for t in nn)} · B {sum(t[2] for t in nn)}/{sum(t[0] for t in nn)}"
          f"   ({F.describe()})")

    vm = Counter(r.get("verification_mode") for per in (A_per, B_per) for v in per.values() for r in v)
    sf = Counter(r.get("scale_factor") for per in (A_per, B_per) for v in per.values() for r in v)
    print(f"── metadata: verification_mode={dict(vm)} · scale_factor={dict(sf)}")
    for x in R[:2]:
        print(f"── tokens {x['arm']}: in {x['tok_in']:,} · out {x['tok_out']:,} · calls {x['calls']}")


MAN_Q = {p["query"] for p in MAN["pairs"]}

if __name__ == "__main__":
    main()
