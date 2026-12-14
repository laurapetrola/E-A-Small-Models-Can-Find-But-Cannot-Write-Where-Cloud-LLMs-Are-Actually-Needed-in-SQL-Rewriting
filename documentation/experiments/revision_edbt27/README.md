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
  (286 at full scale — SF20 on TPC-DS, the complete database on IMDb; 201 depend on SF1).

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
python scripts/gen_table_T1.py               # T1..T6 unchanged + T7 (SF20 vs SF1)
python scripts/rev_r1_sf20_primary.py        # coverage/gain at full scale only
python scripts/rev_h4_spearman.py            # inference latency vs. baseline time, Spearman rho
python scripts/speedup_distribution_table.py --out /tmp/speedup.json  # speedup distribution, regressions, break-even (default --out overwrites the historical .cache/_r1d3_speedup_distribution.json)
python scripts/rev_r2_d3_compare.py          # uninformed-writer control, arms A vs B
python scripts/rev_r2_d3b_compare.py         # same control on P1-1b (mistral:7b -> flash)
python scripts/rev_r1_sqlstorm_consolidate.py
python -m pytest -q tests/                   # DB-backed tests skip without TEST_PG_URI / TEST_MYSQL_URI
```

Campaign launchers: `scripts/campaigns/rev_{r2_d3,r2_d3_mistral,r2_d3_mistral_redo,w2_ctx,r1_sqlstorm}.sh`.
`scripts/run_fixed_strategy_arm.py` takes `--manifest`, `--progress` and `--store-tag` for the P1-1b arm B;
the defaults reproduce the C1 run unchanged.
