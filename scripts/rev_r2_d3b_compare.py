#!/usr/bin/env python3
"""Step 2b (EDBT 2027 revision, #266): uninformed-writer control on P1-1b (mistral:7b -> flash).

Arm A (generic σ) × Arm B (σ recorded in P1-1b) × P1-1b original (Sep/2026, same 63 positions),
plus Step 2 Arm A (04/12) as a replicate of Arm A (same design: the finder plays no part in Arm A).

Criteria, identical to Step 2 (`rev_r2_d3_compare.py`), fixed before the results:
  - REAL run = any record EXCEPT a client socket timeout (`outcome=timeout`, no writer, not a replayed
    null σ). n = 3 per query; P1-1b is truncated to the 63 runs of the manifest.
  - coverage = queries with ≥1 `rewrite_correct`; acceptance = runs with `rewrite_correct`.
  - failures: `mech_f` = `mechanics_failed`; equivalence rejection = `equivalence_failed_*`;
    gain-threshold rejection = `no_gain` (passed S=1, gain below the proportional threshold);
    other = `unverified` / `timeout`.
  - full-scale (SF20) adjudication = the T7 rule (same as `gen_table_T1.py` / `rev_r1_sf20_primary.py`):
    an accepted run depends on SF1 when `original_floor_ms` is present OR `float_sensitive_sf1_only`
    is set OR `metrics.execution_time.perf_scale == "SF1"` (union, not sum).
  - speedup = median + IQR over MEASURED gain only; lower bounds counted apart.
  - strata by the P1-1b outcome of the same (query, k): G1 accepted at attempt 1 · G2 accepted at
    attempt 2–3 (the only place where a σ_final advantage is possible) · G3 not accepted · null σ.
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

MAN = json.load(open("documentation/experiments/revision_edbt27/arm_b_pairing_p1_1b.json"))
PAIRS = MAN["pairs"]
QNAME = {p["query_hash"]: p["query"] for p in PAIRS}
SRC_FILES = {p["c1_file"] for p in PAIRS}
ALLQ = sorted({p["query"] for p in PAIRS}, key=lambda q: int(q[1:]))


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
    e = ((r.get("metrics") or {}).get("execution_time") or {}) or {}
    return (bool(e.get("original_floor_ms")) or bool(r.get("float_sensitive_sf1_only"))
            or e.get("perf_scale") == "SF1")


def pct(xs, p):
    xs = sorted(xs); k = (len(xs) - 1) * p; lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def gain(r):
    e = (r.get("metrics") or {}).get("execution_time") or {}
    return e.get("improvement_pct"), e.get("improvement_lower_bound_pct")


def summary(name: str, per: dict, sock: int) -> dict:
    runs = [r for v in per.values() for r in v]
    oc = Counter(r.get("outcome") for r in runs)
    acc = [r for r in runs if r.get("outcome") == "rewrite_correct"]
    acc20 = [r for r in acc if not sf1_dependent(r)]
    landq = {QNAME[h] for h, v in per.items() if any(r.get("outcome") == "rewrite_correct" for r in v)}
    landq20 = {QNAME[h] for h, v in per.items()
               if any(r.get("outcome") == "rewrite_correct" and not sf1_dependent(r) for r in v)}
    med = [g for g, _ in map(gain, acc) if g is not None]
    lb = [l for g, l in map(gain, acc) if g is None and l is not None]
    tin = sum((r.get("metrics") or {}).get("writer_tokens_in") or 0 for r in runs)
    tout = sum((r.get("metrics") or {}).get("writer_tokens_out") or 0 for r in runs)
    calls = sum((r.get("metrics") or {}).get("writer_calls") or 0 for r in runs)
    return {"name": name, "runs": len(runs), "sock": sock, "cov": landq, "cov20": landq20,
            "acc": len(acc), "acc20": len(acc20), "oc": oc,
            "mech": oc["mechanics_failed"],
            "eq": oc["equivalence_failed_semantic"] + oc["equivalence_failed_structural"],
            "nogain": oc["no_gain"],
            "other": {k: v for k, v in oc.items() if k not in ("rewrite_correct", "no_gain", "mechanics_failed",
                      "equivalence_failed_semantic", "equivalence_failed_structural")},
            "med": round(st.median(med), 1) if med else None,
            "iqr": (round(pct(med, .25), 1), round(pct(med, .75), 1)) if len(med) >= 2 else None,
            "n_med": len(med), "n_lb": len(lb), "tin": tin, "tout": tout, "calls": calls,
            "vm": Counter(r.get("verification_mode") for r in runs),
            "sf": Counter(r.get("scale_factor") for r in acc)}


REDO = "suggestions_rev_r2b_paired_p1_1b_redo_flash"   # 6 pairs re-run after a load incident (Dec 11 ~18:30-20:05)


def substitute(base: dict, redo: dict):
    """Replace, in Arm B, each record whose (query_hash, paired_strategy_id) was re-run in the redo store."""
    out = {h: list(v) for h, v in base.items()}; swaps = []
    for h, rs in redo.items():
        for rr in rs:
            sid = rr.get("paired_strategy_id")
            idx = [i for i, r in enumerate(out.get(h, [])) if r.get("paired_strategy_id") == sid]
            assert len(idx) == 1, (QNAME.get(h), sid, idx)
            swaps.append((QNAME[h], sid, out[h][idx[0]].get("outcome"), rr.get("outcome")))
            out[h][idx[0]] = rr
    return out, swaps


def srt(s):
    return sorted(s, key=lambda q: int(q[1:]))


def main() -> None:
    A_per, A_s = load("suggestions_rev_r2b_uninformed_flash")
    B_per, B_s = load("suggestions_rev_r2b_paired_p1_1b_flash")
    Braw_per, Braw_s, swaps = B_per, B_s, []
    if os.path.isdir(f".cache/{REDO}"):
        Rd_per, Rd_s = load(REDO)
        B_per, swaps = substitute(Braw_per, Rd_per)
    S_per, S_s = load("suggestions_p1cloud_mistral_flash", only_files=SRC_FILES)
    A2_per, A2_s = load("suggestions_rev_r2_uninformed_flash")
    R = [summary("A · generic σ (Dec 11)", A_per, A_s),
         summary("B · P1-1b σ, re-run (Dec 11)", B_per, B_s),
         summary("P1-1b original (Sep) · same 63", S_per, S_s),
         summary("Step 2 Arm A (Dec 4) · replicate of A", A2_per, A2_s)]
    if swaps:
        R[1]["name"] = "B · P1-1b σ, re-run (Dec 11) · 6 window pairs redone"
        R.append(summary("B as run (incl. 6 pairs under the load incident)", Braw_per, Braw_s))

    print("## Main table\n")
    print("| arm | runs | coverage (total) | coverage (SF20) | accepted (total) | accepted (SF20) | "
          "mech_f | equiv. rejected | no_gain (threshold) | other | speedup median [IQR] (n meas. · n LB) | socket TO |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for x in R:
        iqr = f"[{x['iqr'][0]}–{x['iqr'][1]}]" if x["iqr"] else "—"
        oth = ", ".join(f"{k} {v}" for k, v in x["other"].items()) or "0"
        print(f"| {x['name']} | {x['runs']} | {len(x['cov'])}/21 | {len(x['cov20'])}/21 | {x['acc']}/{x['runs']} | "
              f"{x['acc20']}/{x['runs']} | {x['mech']} | {x['eq']} | {x['nogain']} | {oth} | "
              f"{x['med']}% {iqr} ({x['n_med']} · {x['n_lb']}) | {x['sock']} |")

    A, B, S, A2 = (x["cov"] for x in R[:4])
    A20, B20 = R[0]["cov20"], R[1]["cov20"]
    if swaps:
        print("\n## Redo substitution (Arm B, same σ, clean load)\n")
        for q, sid, old, new in swaps:
            print(f"- {q} σ={sid}: {old} → {new}")
    print("\n## Query intersection (coverage)\n")
    print(f"- A ∩ B: {len(A & B)} {srt(A & B)}")
    print(f"- only B (σ adds reach): {len(B - A)} {srt(B - A)}")
    print(f"- only A (generic suffices): {len(A - B)} {srt(A - B)}")
    print(f"- neither: {21 - len(A | B)} {srt(set(ALLQ) - (A | B))}")
    print(f"- SF20 only: A ∩ B {len(A20 & B20)} · only B {srt(B20 - A20)} · only A {srt(A20 - B20)}")
    print(f"- drift, same σ: only B (Dec) {srt(B - S)} · only P1-1b (Sep) {srt(S - B)}")
    print(f"- replicate of A: A (Dec 11) {len(A)}/21 vs Step 2 A (Dec 4) {len(A2)}/21 · "
          f"only Dec 11 {srt(A - A2)} · only Dec 4 {srt(A2 - A)}")

    # pairing verified on DISK
    ok = tot = 0; bad = []
    for h, v in B_per.items():
        for p, r in zip([p for p in PAIRS if p["query_hash"] == h], v):
            if p["sigma_null"]:
                continue
            tot += 1
            if r.get("paired_strategy_id") == p["sigma_id"]:
                ok += 1
            else:
                bad.append((p["query"], p["k"]))
    print(f"\n## Pairing σ manifest → trace (disk): {ok}/{tot} match" + (f" · mismatched {bad[:6]}" if bad else ""))

    def stratum(p):
        if p["sigma_null"]:
            return "null σ"
        if p["c1_outcome"] == "rewrite_correct":
            return "G1 accepted@1" if p["c1_strategy_attempts"] == 1 else "G2 accepted@2-3"
        return "G3 not accepted"

    print("\n## By stratum of the P1-1b outcome (same (q, k))\n")
    print("| stratum | n | A accepted | B accepted | A accepted (SF20) | B accepted (SF20) |")
    print("|---|---|---|---|---|---|")
    keys = ("G1 accepted@1", "G2 accepted@2-3", "G3 not accepted", "null σ")
    tab = {k: [0, 0, 0, 0, 0] for k in keys}
    for h in QNAME:
        ps = [p for p in PAIRS if p["query_hash"] == h]
        for p, ra, rb in zip(ps, A_per.get(h, []), B_per.get(h, [])):
            t = tab[stratum(p)]
            t[0] += 1
            t[1] += ra.get("outcome") == "rewrite_correct"
            t[2] += rb.get("outcome") == "rewrite_correct"
            t[3] += ra.get("outcome") == "rewrite_correct" and not sf1_dependent(ra)
            t[4] += rb.get("outcome") == "rewrite_correct" and not sf1_dependent(rb)
    for k in keys:
        n, a, b, a20, b20 = tab[k]
        print(f"| {k} | {n} | {a}/{n} | {b}/{n} | {a20}/{n} | {b20}/{n} |")
    nn = [t for k, t in tab.items() if k != "null σ"]
    print(f"\nWithout null σ: A {sum(t[1] for t in nn)}/{sum(t[0] for t in nn)} · "
          f"B {sum(t[2] for t in nn)}/{sum(t[0] for t in nn)}")
    et = lambda r: ((r.get("metrics") or {}).get("execution_time") or {})
    reg = lambda per: sum(r.get("outcome") == "no_gain" and (et(r).get("improvement_pct") or 0) < 0
                          for v in per.values() for r in v)
    print(f"Regressions (no_gain with improvement < 0): A {reg(A_per)} · B {reg(B_per)} · {F.describe()}")
    g2 = tab["G2 accepted@2-3"][2]
    nb = sum(t[0] for t in tab.values()); bb = sum(t[2] for t in tab.values())
    if nb:
        print(f"\nMaximum σ_final advantage: B {bb}/{nb}; worst case (G2 lands counted as not accepted) "
              f"{bb - g2}/{nb}")

    print("\n## Per query (accepted/3, median measured gain of the accepted runs)\n")
    print("| query | A generic | B P1-1b σ | P1-1b (Sep) | Step 2 A (Dec 4) |")
    print("|---|---|---|---|---|")
    for q in ALLQ:
        h = next(p["query_hash"] for p in PAIRS if p["query"] == q)
        cells = []
        for per in (A_per, B_per, S_per, A2_per):
            v = per.get(h, [])
            acc = [r for r in v if r.get("outcome") == "rewrite_correct"]
            gs = [g if g is not None else l for g, l in map(gain, acc)]
            gs = [g for g in gs if g is not None]
            n20 = sum(not sf1_dependent(r) for r in acc)
            cells.append(f"{len(acc)}/{len(v)}" + (f" ({st.median(gs):.0f}%, SF20 {n20})" if acc else ""))
        print(f"| {q} | " + " | ".join(cells) + " |")

    print("\n## Metadata")
    for x in R[:2]:
        print(f"- {x['name']}: verification_mode={dict(x['vm'])} · accepted scale_factor={dict(x['sf'])} · "
              f"tokens in {x['tin']:,} · out {x['tout']:,} · calls {x['calls']}")


if __name__ == "__main__":
    main()
