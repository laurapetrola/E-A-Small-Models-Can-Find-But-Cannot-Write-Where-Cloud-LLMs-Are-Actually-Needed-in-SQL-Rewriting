#!/usr/bin/env python3
"""Can the originals of q1, q30 and q81 finish at full scale, given more time?

Those three queries are the only ones whose lands are provisional: their originals never finish
inside the 45s gate, so the S=1 comparison falls back to the reduced-scale instance, which by
policy #17 can refute but never certify. Executes only the original SQL (warm-up run discarded,
then a timed run); no model is involved. Run it alone — a heavy query competing with a live
campaign distorts both timings.

Usage:
  python scripts/probe_original_timeout.py [timeout_seconds]      # default 600
"""
import glob
import json
import os
import sys
import time

sys.path.insert(0, ".")
from dotenv import load_dotenv

load_dotenv(".env")
from sqlalchemy import text  # noqa: E402

from src.connections import get_engine  # noqa: E402
from src.pipeline.discovery.suggestion_store import _query_hash  # noqa: E402

TARGETS = ("q1", "q30", "q81")


def main():
    budget = int(sys.argv[1]) if len(sys.argv) > 1 else 600
    sqls = {}
    for f in glob.glob("queries/*/TPCDS/*.json"):
        name = os.path.basename(f).replace(".json", "")
        if name not in TARGETS:
            continue
        d = json.load(open(f))
        sqls[name] = d.get("sql") or d.get("query") or ""

    print(f"budget = {budget}s per execution (the gate uses 45s) · warms up then times the 2nd run\n")
    for name in TARGETS:
        sql = sqls.get(name)
        if not sql:
            print(f"  {name}: query file not found")
            continue
        with get_engine().connect() as conn:
            conn.execute(text(f"SET statement_timeout = {budget * 1000}"))
            warm_ok, warm_dt = True, None
            t0 = time.monotonic()
            try:
                conn.execute(text(sql)).fetchall()
                warm_dt = time.monotonic() - t0
                print(f"  {name}: warm-up (discarded) in {warm_dt:.1f}s")
            except Exception as e:
                warm_ok = False
                warm_dt = time.monotonic() - t0
                print(f"  {name}: ❌ not even the WARM-UP completed in {warm_dt:.0f}s ({str(e)[:50]})")
            if not warm_ok:
                print(f"  {name}: -> full-scale verification is IMPOSSIBLE even with warm-up; "
                      f"the provisional mark is correct")
                continue
            t0 = time.monotonic()
            try:
                rows = conn.execute(text(sql)).fetchall()
                dt = time.monotonic() - t0
                print(f"  {name}: ✅ WARM completed in {dt:.1f}s · {len(rows)} rows "
                      f"(cold {warm_dt:.1f}s → warm {dt:.1f}s = {warm_dt/max(dt,0.001):.0f}× faster) "
                      f"-> the land CAN become DEFINITIVE")
            except Exception as e:
                dt = time.monotonic() - t0
                print(f"  {name}: ❌ WARM did not complete in {dt:.0f}s ({str(e)[:50]}) "
                      f"-> the provisional mark is correct")


if __name__ == "__main__":
    main()
