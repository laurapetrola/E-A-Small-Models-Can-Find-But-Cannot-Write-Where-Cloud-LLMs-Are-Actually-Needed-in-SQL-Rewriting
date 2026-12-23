#!/usr/bin/env python3
"""Checks, BY CODE, that the P1 scripts (already wired to the manifest `f1_exclusions.json`)
reproduce exactly the frame-F1 numbers in `final_metrics_snapshot.json`.

Reads only the stores and the snapshot; writes nothing to `.cache/` (the speedup JSON goes to a
temporary directory). Exits with code 1 if any number diverges.

The snapshot's keys are in Portuguese (data, byte-identical to the harness copy); the glossary is in
`documentation/experiments/revision_edbt27/README.md`.

Usage: P1_FRAME=F1 .venv/bin/python scripts/validate_f1_snapshot.py
"""
import contextlib, importlib.util, io, json, os, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
os.environ.setdefault("P1_FRAME", "F1")
import f1_frame as F  # noqa: E402
assert F.FRAME == "F1", "the validator checks frame F1"
import gen_table_T1 as T  # noqa: E402
import f1_kn_stable as K  # noqa: E402

SNAP = json.load(open(".cache/reval_487_full_gate/final_metrics_snapshot.json"))
F1 = SNAP["frames"]["F1_principal"]; G = F1["global_"]
failures, ok = [], 0


def check(name, got, expected):
    global ok
    if got == expected:
        ok += 1
    else:
        failures.append(f"{name}: got {got!r} != snapshot {expected!r}")


def mod(name, path):
    s = importlib.util.spec_from_file_location(name, path); m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m); return m


quiet = contextlib.redirect_stdout(io.StringIO())

# 0. manifest = snapshot
r = subprocess.run([sys.executable, "scripts/build_f1_exclusions.py", "--check"], capture_output=True, text=True)
check("manifest matches the snapshot", r.returncode, 0)
check("n excluded", len(F.EXCLUDED), F1["n_excluidos"])

# 1. per cell (T1 `_cell_stats` / `_reach_full`) — all 28
for key, c in F1["cells"].items():
    cell, store = key.split("|")
    a3, q, runs, _, out3, _ = T._cell_stats(store, 3)
    a5, _, _, cons5, _, _ = T._cell_stats(store, 5)
    aall, _, runs_all, cons, out, _ = T._cell_stats(store)
    got = dict(q=q, runs=runs_all, lands=out["rewrite_correct"], reach3=a3, reach3_fs=T._reach_full(store, 3),
               reach5=a5, reach_all=aall, reach_fs_all=T._reach_full(store, 10 ** 6), cons=cons)
    for k, v in got.items():
        check(f"{cell} ({store}) {k}", v, c[k])

# 2. T7 (447 / 280 / 167 / 129/542) and total runs (2,014)
with quiet:
    tot = T.t7()
check("lands (T7)", tot["lands"], G["lands"]); check("full scale (T7)", tot["full"], G["full"])
check("SF1-dep (T7)", tot["lands"] - tot["full"], G["sf1_dep"])
check("full-scale pairs (T7)", (tot["pairs_full"], tot["pairs"]), (G["pairs_fs"], G["pairs_q"]))
runs_tot = sum(T.measure(s)[1] for s in T.CELLS if T.measure(s))
check("primary runs (T1)", runs_tot, 2014)

# 3. rev_r1: totals + medians
R1 = mod("r1", "scripts/rev_r1_sf20_primary.py")
with quiet:
    o = R1.main()
check("rev_r1 lands", o["T"]["la"], G["lands"]); check("rev_r1 full scale", o["T"]["l20"], G["full"])
check("rev_r1 SF20 pairs", o["T"]["c20"], G["pairs_fs"])
check("rev_r1 pairs with >=1 land (182)", o["T"]["ca"], 182)
med = lambda v: R1.fmt(v)
check("median over all lands", med(o["gall"]), "58.2% [18.9–94.4] (n=447)")
check("median at full scale", med(o["g20"]), "30.1% [11.4–71.7] (n=276)")

# 4. speedup (313, 134, 29.5%, 2.19x, 2.56x n=223, 6.6–88.3%, 35x, 31%)
with tempfile.TemporaryDirectory() as td:
    out = os.path.join(td, "spd.json")
    subprocess.run([sys.executable, "scripts/speedup_distribution_table.py", "--out", out],
                   check=True, capture_output=True)
    S = json.load(open(out))
check("measured", S["measured_gain"], G["medidos"])
check("measured at full scale", S["measured_gain_full_scale"], G["medidos_full"])
check("lower bound", S["lower_bound_only"], G["limite"])
check("lower bound TPC-DS", S["lower_bound_only_tpcds"], G["limite_tpcds"])
check("median improvement", S["improvement_pct"]["median"], G["mediana_melhoria"])
check("geo", S["speedup"]["geometric"], G["geo"])
check("geo >1s", (S["speedup"]["geometric_baseline_gt1s"], S["speedup"]["n_baseline_gt1s"]), (G["geo_1s"], G["n_1s"]))
red = {k: v["reduction_pct"] for k, v in S["aggregate_reduction_per_cell"].items()}
check("reduction per cell", red, G["reducao_carga_por_celula"])
check("reduction range", [min(red.values()), max(red.values())], G["red_range"])
check("break-even >1s", (S["break_even"]["baseline_gt1s_median"], S["break_even"]["baseline_gt1s_pct_le10"],
                         S["break_even"]["baseline_gt1s_n"]), (G["be_med"], G["be_le10"], G["be_n"]))
check("regressions (invariant 340/1,077)", (S["regressions"]["n"], S["regressions"]["comparable"]), (340, 1077))

# 5. k/n and stable coverage
Kr = K.calc()
check("k/n", (Kr["pairs_1or2"], Kr["pairs_covered_n3"]), (G["pairs_1or2"], G["pairs_cov3"]))
check("stable 3/3 per arm", Kr["stable_3of3_per_arm"], F1["stable3_common19_por_braco"])
for key, c in F1["cells"].items():
    if key in Kr["stable_3of3_per_cell"]:
        check(f"{key} stable3∩19", Kr["stable_3of3_per_cell"][key], c["stable3_common19"])

# 6. C2 vs C3 (16=16 n=5; 15 vs 16 n=3; 11=11 consistent; 53 vs 58 lands)
cc = F1["c2_vs_c3"]
for cell, store in (("C2", "p1cloud_ceiling_flash"), ("C3", "control_monolithic_flash_p1")):
    a5, _, _, cons5, out5, _ = T._cell_stats(store, 5); a3 = T._cell_stats(store, 3)[0]
    check(f"{cell} reach n=5", a5, cc[cell]["reach_n5"]); check(f"{cell} reach n=3", a3, cc[cell]["reach_n3"])
    check(f"{cell} consistent >=3/5", cons5, cc[cell]["consistent_ge3of5"])
    check(f"{cell} lands n=5", out5["rewrite_correct"], cc[cell]["lands_n5"])

# 7. figures F3/F4 (reach) — same numbers as the tables
GF = mod("gf", "scripts/gen_figures_p1.py")
for name, sr, sl, sc in (("mistral", "p1_mistral_raw", "p1_mistral_aided_local", "p1cloud_mistral_flash"),
                         ("llama", "p1_llama_raw", "p1_llama_aided_local", "p1cloud_llama_flash"),
                         ("qwen", "p1_qwen_aided_local_raw", "p1_qwen_aided_local", "p1cloud_qwen_flash"),
                         ("deepseek", "p1_deepseek_raw", "p1_deepseek_aided_local", "p1cloud_deepseek_flash")):
    for s in (sr, sl, sc):
        cell = next(k for k in F1["cells"] if k.endswith("|" + s))
        check(f"F3 {name} {s}", GF.reach(s)[0], F1["cells"][cell]["reach3"])

# 8. uninformed-writer controls
D3 = mod("d3", "scripts/rev_r2_d3_compare.py"); D3B = mod("d3b", "scripts/rev_r2_d3b_compare.py")
Bp, _ = D3B.load("suggestions_rev_r2b_paired_p1_1b_flash"); Rd, _ = D3B.load(D3B.REDO); Bp, _ = D3B.substitute(Bp, Rd)
arms = {"C1_A_uninformed": D3.load("suggestions_rev_r2_uninformed_flash")[0],
        "C1_B_paired": D3.load("suggestions_rev_r2_paired_c1_flash")[0],
        "P1-1b_A_uninformed": D3B.load("suggestions_rev_r2b_uninformed_flash")[0], "P1-1b_B_paired_redo": Bp}
L = lambda r: r.get("outcome") == "rewrite_correct"
for nm, per in arms.items():
    got = dict(coverage=sum(any(L(r) for r in v) for v in per.values()),
               accepted=sum(L(r) for v in per.values() for r in v), runs=sum(len(v) for v in per.values()),
               coverage_sf20=sum(any(L(r) and not D3.sf1_dependent(r) for r in v) for v in per.values()))
    check(f"control {nm}", got, SNAP["uninformed_writer"][nm]["sem_q25"])
S0, _ = D3B.load("suggestions_p1cloud_mistral_flash", only_files={p["c1_file"] for p in D3B.PAIRS})
check("P1-1b drift: B vs original (19/63 vs 34/63)",
      (sum(L(r) for v in Bp.values() for r in v), sum(L(r) for v in S0.values() for r in v)), (19, 34))

print(f"{F.describe()}\nOK: {ok} checks match" + (f" · {len(failures)} diverge:" if failures else " · 0 divergences"))
for x in failures:
    print("   DIVERGES:", x)
sys.exit(1 if failures else 0)
