#!/usr/bin/env python3
"""Step 3B (EDBT 2027 revision, #266) — DIAGNOSTIC, not a selection criterion.

Measures, for each query in the SQLStorm manifest's `selection`, the `full_multiset` hash of the ORIGINAL exactly
as the executor does it (same `backend.sample_hash`, same `SAMPLE_HASH_TIMEOUT_S` budget, SF20 primary).
If the original's hash does not finish within the budget, ALL runs of that query end up `unverified` (that is what
happened to q1 in Step 2, via the SF1 fallback). Know this BEFORE spending ~40 h of machine time.

Read-only. Refuses to run while a measurement chain is live.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, ROOT)
MANIFEST = "documentation/experiments/revision_edbt27/sqlstorm_tpcds_candidates.json"


def main() -> None:
    live = subprocess.run(["bash", "-c", "ps -eo args --no-headers | grep -E "
                            "'[r]ev_r2_d3[.]sh|[r]un_matrix[.]py|[r]un_fixed_strategy_arm[.]py|"
                            "[r]ev_r1_sqlstorm[.]sh|[s]qlstorm_prepare[.]py'"],
                           capture_output=True, text=True).stdout.strip()
    if live:
        sys.exit(f"a measurement is running:\n{live}")
    from dotenv import load_dotenv
    load_dotenv(".env")
    from src.pipeline.backends import get_backend
    budget = int(os.getenv("SAMPLE_HASH_TIMEOUT_S", "120"))
    b = get_backend()
    man = json.load(open(MANIFEST))
    sel = man["selection"]["queries"]
    out, failures = [], 0
    print(f"== HASH PRECHECK · {len(sel)} queries · full_multiset · budget {budget}s · SF20")
    for q in sel:
        sql = open(f"external/sqlstorm/v1.0/tpcds/queries/{q['query']}").read().strip().rstrip(";").strip()
        t = time.perf_counter()
        h, err = b.sample_hash(sql, timeout_s=budget, full_result_check=True)
        dt = time.perf_counter() - t
        ok = h is not None
        failures += not ok
        out.append({"query": q["query"], "rows": q["rows"], "latency_s": q["latency_s"],
                    "hash_s": round(dt, 2), "hash_ok": ok, "error": (str(err).splitlines()[0][:160] if err else None)})
        print(f"  {'OK  ' if ok else 'FAIL'} {q['query']:>10}  {q['rows']:>8} rows  query {q['latency_s']:6.2f}s  "
              f"hash {dt:6.2f}s" + ("" if ok else f"  {out[-1]['error']}"))
    man["selection"]["hash_precheck"] = {"budget_s": budget, "measured_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                                       "failures": failures, "queries": out}
    json.dump(man, open(MANIFEST, "w"), indent=1, ensure_ascii=False)
    print(f"== {len(sel) - failures}/{len(sel)} finish the hash within the budget · {failures} would end up `unverified`")


if __name__ == "__main__":
    main()
