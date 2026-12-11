# EDBT 2027 revision (Revise & Resubmit, paper #266) — added data and code

These stores and scripts were added for the revised manuscript. They are **not** part of the 28 cells,
the 2,014 runs, or the 560 discarded attempts reported in the campaign table; `gen_table_T1.py` reads
only the stores listed in its `ROTULO` map.

## Equivalence gate (reviewer request: complete-result check)

- `src/pipeline/verification.py` and the `sample_hash(full_result_check=...)` branches in the
  PostgreSQL and MySQL backends: MD5 digest of the **complete** result multiset plus the exact row
  count, no tolerance. `FULL_RESULT_CHECK=off` restores the submitted 100-row prefix digest
  byte-for-byte (`tests/test_full_result_gate.py::test_ordered_sample_sql_v1_byte_identical`).
- `scripts/verify_full_resultset.py` re-executes accepted pairs under the complete digest;
  result in `.cache/_r2d1_full_resultset.json` (26 pairs: 23 equal, 3 not adjudicable).
- `gen_table_T1.py::t7` splits the 487 accepted runs by the scale that adjudicated equivalence
  (315 at SF20; 172 depend on SF1).

## New measurements

| store (`.cache/`) | runs | what |
|---|---|---|
| `suggestions_rev_r2_uninformed_flash` | 63 | uninformed-writer control, arm A (generic instruction) |
| `suggestions_rev_r2_paired_c1_flash` | 63 | arm B (exact recorded strategy of cell C1) |
| `suggestions_rev_w2_ctx16k` | 63 | W2 with a 16,384-token local-writer window |
| `suggestions_rev_w2_ctx4k` | 63 | W2 contemporaneous control, 4,096-token window |
| `suggestions_rev_r1_sqlstorm_raw` | 120 | 40 SQLStorm TPC-DS variants × n=3, Raw |
| `suggestions_rev_r1_sqlstorm_aided` | 123 | same, Aided-Cloud; three queries have a 4th surplus run, excluded by the first-3 cut |

All were run with `DISABLE_SEMANTIC_CACHE=on` and the complete-result gate.
The 40 sampled queries are in `queries/sqlstorm/TPCDS/`; the sampling manifest is
`sqlstorm_tpcds_candidates.json` in this folder (produced by `scripts/sqlstorm_prepare.py`).

## Reproducing the revision numbers (offline, no GPU or DBMS)

```bash
python scripts/gen_table_T1.py               # T1..T6 unchanged + T7 (SF20 vs SF1)
python scripts/rev_r1_sf20_primary.py        # coverage/gain at full scale only
python scripts/speedup_distribution_table.py # speedup distribution, regressions, break-even
python scripts/rev_r2_d3_compare.py          # uninformed-writer control, arms A vs B
python scripts/rev_r1_sqlstorm_consolidate.py
python -m pytest -q tests/                   # DB-backed tests skip without TEST_PG_URI / TEST_MYSQL_URI
```

Campaign launchers: `scripts/campanhas/rev_{r2_d3,w2_ctx,r1_sqlstorm}.sh`.
