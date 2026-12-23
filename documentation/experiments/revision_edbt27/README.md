# EDBT 2027 revision (Revise & Resubmit, paper #266) — added data and code

These stores and scripts were added for the revised manuscript. They are **not** part of the 28 cells,
the 2,014 runs, or the 560 discarded attempts reported in the campaign table; `gen_table_T1.py` reads
only the stores listed in its `CELLS` map.

## Equivalence gate (reviewer request: complete-result check)

- `src/pipeline/verification.py` and the `sample_hash(full_result_check=...)` branches in the
  PostgreSQL and MySQL backends: MD5 digest of the **complete** result multiset plus the exact row
  count, no tolerance. `FULL_RESULT_CHECK=off` restores the submitted 100-row prefix digest
  byte-for-byte (`tests/test_full_result_gate.py::test_ordered_sample_sql_v1_byte_identical`).
- `scripts/verify_full_resultset.py` re-executes accepted pairs under the complete digest;
  result in `.cache/_r2d1_full_resultset.json` (26 pairs: 23 equal, 3 not adjudicable).
- `gen_table_T1.py::t7` splits the 487 accepted runs by the scale that adjudicated equivalence
  (286 at full scale — SF20 on TPC-DS, the complete database on IMDb; 201 depend on SF1). These are the
  pre-revalidation counts (`P1_FRAME=base`); the revised paper uses frame F1 (447 = 280 + 167, below).

## Full revalidation of the 487 accepted runs and frame F1 (the numbers in the revised paper)

All 487 originally accepted runs were re-executed, read-only, under the complete-result gate imported
from `src/` (`scripts/revalidate_all_487.py`; MD5 of the complete result multiset, no tolerance, no
added `LIMIT`). Engines during the revalidation: **PostgreSQL 16.16** on all three PG instances (the
campaign reported 16.14 for TPC-DS and 15.18 for IMDb), MySQL 8.4.9 (TPC-DS) and 8.0.46 (IMDb).

What it found:

- **Both SF1 campaign instances had a truncated `store_returns`** — 5,663 rows on PostgreSQL and
  15,679 on MySQL, against the 287,514 that `dsdgen` produces at SF1. The current PostgreSQL SF1
  instance is intact (287,514); the MySQL check used a temporary intact copy (287,514).
- **q25**: the original Q returns no rows even on intact SF1, so 36 q25 SF1 matches were vacuous
  (empty vs. empty) and 1 had no verdict (Q' timeout). Three `L8` runs sharing one rewrite return
  3 rows against 0 (MISMATCH); the truncated table had masked this.
- **The remaining 447**: 446/446 adjudicable runs matched on intact data. The original of `C4`'s
  `q5` (MySQL) hits the 120 s cap on intact SF1, so it cannot be adjudicated there (it matched on the
  campaign instance).

**Frame F1** (the paper's numbers) is applied by one module, `scripts/f1_frame.py`, which reads the
manifest `f1_exclusions.json` (built by `scripts/build_f1_exclusions.py` from the snapshot):

| list in the manifest | runs | effect |
|---|---|---|
| `S2_q25_sf1` | 39 | excluded: 35 vacuous + 1 Q' timeout + 3 `L8` mismatches |
| `AL_q25` | 1 | excluded: pre-logging run, vacuous on intact SF1 |
| `pre_logging_para_sf1` | 6 | reclassified as SF1-dependent (untagged runs with SF1-range runtimes) |
| `C4_q5` | 1 | reference only (frame F2) |
| `controles_q25_sf1` | 11 | q25 lands of the uninformed-writer control arms, excluded for the same reason |

- **40 exclusions** (39 + 1). An excluded run stays in the 2,014-run denominator as a non-acceptance
  (effective outcome `excluded`, drawn as its own category in Figure 5); T1 and `mech_f` do not change.
- **5 reclassifications**: `AL_q25` is in both lists and exclusion takes precedence, so 6 − 1 = 5.
- Result: **447 = 280 full scale + 167 SF1-dependent**; 129/542 full-scale cell–query pairs;
  313 runs with a measured baseline (276 at full scale + 37 timed on SF1) and 134 lower bounds
  (130 TPC-DS); median gain 29.5%, geometric-mean speedup 2.19×.
- Sensitivity frames (in the snapshot): **F2** = F1 − `C4 q5` → 446 = 280 + 166; **F3** = F2 − 3 runs
  whose SF1 gain falls below the threshold on intact SF1 (`LA q1` ×2 on MySQL, `RAW q1` on PG)
  → 443 = 280 + 163. `P1_FRAME=F2` is supported by the scripts; F3 exists only in the snapshot.
- `P1_FRAME=base` turns every exclusion off and reproduces the pre-revalidation numbers (487 lands).
- With F1, the P1-1b control table above becomes A 13/21 (31/63; 8/21 at SF20) vs. B 9/21
  (19/63; 6/21), and the C1 control A 13/21 (28/63) vs. B 10/21 (24/63).

Files (`.cache/reval_487_full_gate/`): `manifest.json` (the 487 runs, their SQL and the instance used),
`results_q.jsonl` / `results_qprime.jsonl` (one verdict per distinct Q / Q'), `verdicts_487.csv`
(one row per run), `summary.json`, and `final_metrics_snapshot.json` (all F1/F2/F3 numbers and the
evidence behind each exclusion). `scripts/validate_f1_snapshot.py` checks 323 of these numbers against
the scripts and exits non-zero on any divergence.

> **Timing note (`time.time()`).** The `elapsed_s` fields in `results_q.jsonl` and
> `results_qprime.jsonl` were measured with `time.time()` (wall clock); the script was switched to
> `time.perf_counter()` after the run, and the `script_sha256` in `manifest.json` is the hash of that
> earlier copy. `elapsed_s` is a diagnostic only: **no number in the paper comes from it**. The
> verdicts (`status`, `row_count`, `digest`, `match_status`, `category`) do not depend on the clock,
> and the 120 s and 300 s figures are configured timeout caps, not measurements.

Glossary of the Portuguese keys kept verbatim in the snapshot and manifest: `evidencias` = evidence,
`exclusoes` = exclusions, `regras` = rules, `excluir` = exclude, `reclassificar_sf1` = reclassify as
SF1-dependent, `controles` = controls, `motivo` = reason, `contagens` = counts, `sobreposicoes` =
overlaps, `invariantes` = invariants, `medidos` = measured, `limite` = lower bound, `mediana_melhoria` =
median improvement, `reducao_carga_por_celula` = workload reduction per cell, `por_braco` = per arm,
`sem_q25` = without q25, `atual` = as recorded.

## New measurements

| store (`.cache/`) | runs | what |
|---|---|---|
| `suggestions_rev_r2_uninformed_flash` | 63 | uninformed-writer control, arm A (generic instruction) |
| `suggestions_rev_r2_paired_c1_flash` | 63 | arm B (exact recorded strategy of cell C1) |
| `suggestions_rev_r2b_uninformed_flash` | 63 | uninformed-writer control on P1-1b (`mistral:7b -> flash`), arm A (generic instruction) |
| `suggestions_rev_r2b_paired_p1_1b_flash` | 63 (+2 socket timeouts) | arm B (exact recorded strategy of cell P1-1b) |
| `suggestions_rev_r2b_paired_p1_1b_redo_flash` | 6 (+1 socket timeout) | arm B redo of 6 pairs that ran under a machine-load incident |
| `suggestions_rev_w2_ctx16k` | 63 | W2 with a 16,384-token local-writer window |
| `suggestions_rev_w2_ctx4k` | 63 | W2 contemporaneous control, 4,096-token window |
| `suggestions_rev_r1_sqlstorm_raw` | 120 | 40 SQLStorm TPC-DS variants × n=3, Raw |
| `suggestions_rev_r1_sqlstorm_aided` | 123 | same, Aided-Cloud; three queries have a 4th surplus run, excluded by the first-3 cut |

All were run with `DISABLE_SEMANTIC_CACHE=on` and the complete-result gate.
The 40 sampled queries are in `queries/sqlstorm/TPCDS/`; the sampling manifest is
`sqlstorm_tpcds_candidates.json` in this folder (produced by `scripts/sqlstorm_prepare.py`).

## Uninformed-writer control on the headline cell P1-1b (`mistral:7b -> flash`)

Same protocol as the C1 control (`rev_r2_d3_compare.py`); only the source cell of the recorded strategy changes
(C1 `qwen3:8b` -> P1-1b `mistral:7b`). Aided-Cloud, 21 TPC-DS queries, PostgreSQL SF20, n=3, writer
`deepseek-v4-flash`; arms A and B were run contemporaneously on 11-12/12. "SF20" uses the T7 rule
(accepted runs that depend on SF1 — floor, float-sensitive, or `perf_scale == "SF1"` — are excluded).

| arm | runs | coverage (total) | coverage (SF20) | accepted (total) | accepted (SF20) | mech_f | equiv. rejected | speedup median [IQR] (n measured · n LB) |
|---|---|---|---|---|---|---|---|---|
| A · generic strategy | 63 | **14/21** | **8/21** | **34/63** | **19/63** | 0 | 0 | 58.6% [44.6–72.7] (22 · 12) |
| B · P1-1b recorded strategy (6 pairs redone) | 63 | **10/21** | **6/21** | **20/63** | **10/63** | 0 | 0 | 35.0% [15.1–46.5] (10 · 10) |
| B as run (incl. the 6 pairs under load) | 63 | 11/21 | 7/21 | 22/63 | 12/63 | 2 | 0 | 26.6% [7.2–45.5] (12 · 10) |
| P1-1b original (Sep/2026) · same 63 positions | 63 | 16/21 | 12/21 | 35/63 | 23/63 | 3 | 0 | 24.0% [15.7–36.9] (24 · 11) |
| C1-control arm A (04/12) · replicate of A | 63 | 14/21 | 10/21 | 31/63 | 19/63 | 3 | 0 | 47.9% [29.0–72.7] (19 · 12) |

- Arm B has 5 pairs with a null strategy (the FIND timed out in the source cell); there the writer is not called
  and the original `timeout` outcome is kept. Excluding them, A 31/58 vs B 20/58.
- Strategy pairing verified on disk: manifest `sigma_id` = recorded `paired_strategy_id` in 58/58 non-null pairs.
- Redo: 6 arm-B pairs (q11 k2–k3, q18 k1–k3, q25 k1) overlapped a machine-load incident (11/12, ~18:30–20:05)
  and were re-run in a separate store with the same strategy and setup. The main row uses the redo records
  (matched by `paired_strategy_id`); the original records stay in the arm-B store as an audit trail.
- Pairing manifests: `arm_b_pairing_p1_1b.json` (63 pairs, built by `scripts/rev_r2_d3_build_manifest.py`) and
  `arm_b_pairing_p1_1b_redo.json` (6 pairs), with the matching `arm_b_progress_p1_1b*.jsonl`. Full consolidated
  output (failure split, strata, per-query table): `step2b_p1_1b_compare.md`.

## Reproducing the revision numbers (offline, no GPU or DBMS)

```bash
python scripts/validate_f1_snapshot.py       # 323 frame-F1 checks against the snapshot (exit 1 on divergence)
python scripts/build_f1_exclusions.py --check  # manifest == snapshot
python scripts/f1_kn_stable.py               # k/n structure and stable 3/3 coverage
python scripts/gen_figures_p1.py --out /tmp/figs  # Figures 3-5 under frame F1
python scripts/gen_table_T1.py               # T1..T6 unchanged + T7 (SF20 vs SF1)
python scripts/rev_r1_sf20_primary.py        # coverage/gain at full scale only
python scripts/rev_h4_spearman.py            # inference latency vs. baseline time, Spearman rho
python scripts/speedup_distribution_table.py --out /tmp/speedup.json  # speedup distribution, regressions, break-even (frame F1 by default; the F1 output is in .cache/_r1d3_speedup_distribution_F1.json)
python scripts/rev_r2_d3_compare.py          # uninformed-writer control, arms A vs B
python scripts/rev_r2_d3b_compare.py         # same control on P1-1b (mistral:7b -> flash)
python scripts/rev_r1_sqlstorm_consolidate.py
python scripts/f1_adherence.py --check       # adherence audit, 5 cells: 147 accepted, 144 on-menu, 3 additive, 0 substitutive (98.0%)
python scripts/f1_letter_tables.py --check   # letter Tables R1 (C2 vs C3) and R2 (per query), 335/1,067 + 10 = 340/1,077, control strata
# all of the above honour P1_FRAME=F1 (default) | F2 | base
python scripts/adherence_offmenu.py --claim-cells  # same audit over the stores as recorded (no frame): 161 / 157 / 3 / 1
python -m pytest -q tests/                   # DB-backed tests skip without TEST_PG_URI / TEST_MYSQL_URI
```

Campaign launchers: `scripts/campaigns/rev_{r2_d3,r2_d3_mistral,r2_d3_mistral_redo,w2_ctx,r1_sqlstorm}.sh`.
`scripts/run_fixed_strategy_arm.py` takes `--manifest`, `--progress` and `--store-tag` for the P1-1b arm B;
the defaults reproduce the C1 run unchanged.
