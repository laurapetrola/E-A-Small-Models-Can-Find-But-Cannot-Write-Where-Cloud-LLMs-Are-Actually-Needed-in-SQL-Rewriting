#!/usr/bin/env python3
"""R2-D1 — EQUIVALENCE ON THE COMPLETE RESULT SET, without the gate's `LIMIT 100`.

WHAT THIS ANSWERS. Reviewer #2 asks: *what if the result set diverges AFTER row 100?*
   The production gate has two layers (digest of the first 100 rows + total cardinality from
   `EXPLAIN ANALYZE`), so a VOLUME divergence is already caught. ONE hole remains: same cardinality,
   different values after the hundredth row. This script measures exactly that hole.

THE WORKLOAD IS SMALL, AND THAT IS A FINDING — NOT A SHORTCUT. Of the 19 queries with a land in the five
   audited cells, 16 carry `LIMIT 100` + `ORDER BY` in the query ITSELF (TPC-DS specification) ⇒ the
   result set has at most 100 rows ⇒ there is NO row 101 and the gate's sample was already the complete
   set. Only 2 queries have no `LIMIT` of their own, and one of them returns 1 row by construction.
   ⇒ The substantive test is ~20 distinct rewrites, of which 4 are the only unlimited query.
   That is why the default of `--scope` is `nolimit`. Do not switch to `all` without a reason: re-running 156
   pairs at SF20 to confirm what the shape of the query already guarantees is spending with no information.
   Details and the sentences for the paper in
   documentation/article/experimentation_article/corrections/correction.md

A DIGEST DIVERGENCE IS NOT PROOF OF NON-EQUIVALENCE. `(t.*)::text` renders types: `numeric`
   and `double precision` with the same value come out as `1.50` and `1.5`. That is why each divergence keeps
   a SAMPLE of the rows for MANUAL adjudication. Never report the raw number of divergences
   as "non-equivalent rewrites" without looking at the sample.

TOTAL ORDER WITH `COLLATE "C"`. Group A runs at SF20 and B at SF1 — DIFFERENT instances. Without
   `COLLATE "C"` the default collation may differ between them and produce a FALSE divergence.

Usage:
    .venv/bin/python scripts/verify_full_resultset.py --dry-run
    .venv/bin/python scripts/verify_full_resultset.py --group A --yes
    .venv/bin/python scripts/verify_full_resultset.py --group B --yes     # requires VERIFY_DB_URI != DB_URI
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import sys
import time
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# The FIVE cells of the adherence audit (= the 161 lands cited in §4.4 of the paper).
# This is not the corpus: the corpus has 487 lands in 28 cells. If you widen it, declare it in the paper.
CELLS = {
    "p1cloud_llama_flash": "P1-1a",
    "p1cloud_mistral_flash": "P1-1b",
    "p1cloud_deepseek_flash": "P1-1c",
    "p1cloud_qwen_flash": "C1",
    "p1_qwen_aided_local_schemalink": "SL1",
}

# The digest must be computed INSIDE the database: at SF20 the complete set is millions of
#    rows, and bringing them into Python measures the network, not the database.
SQL_DIGEST = """
SELECT count(*) AS n,
       md5(coalesce(string_agg(row_txt, E'\\n' ORDER BY row_txt COLLATE "C"), '')) AS digest
FROM (SELECT (t.*)::text AS row_txt FROM ({inner}) t) s
"""

SQL_SAMPLE = """
SELECT row_txt FROM (SELECT (t.*)::text AS row_txt FROM ({inner}) t) s
ORDER BY row_txt COLLATE "C" OFFSET {off} LIMIT {lim}
"""


def norm(sql: str | None) -> str:
    return " ".join((sql or "").split()).lower()


def h(sql: str | None) -> str:
    return hashlib.md5(norm(sql).encode()).hexdigest()


def limit_class(sql: str | None) -> str:
    """How the ORIGINAL query behaves with respect to `LIMIT` — decides whether the test makes sense.

    `lim_ord`    → `LIMIT n` preceded by `ORDER BY`: result set <= n rows, deterministic.
                   Nothing exists after row 100: the test is VACUOUS.
    `lim_noord`  → `LIMIT n` without `ORDER BY`: the query itself is non-deterministic (which n rows
                   is up to the plan) ⇒ SQL-level equivalence is ill-defined. Declare it.
    `nolimit`    → no `LIMIT` of its own ⇒ the only case in which there can be a row 101. The real test.
    """
    s = norm(sql).rstrip(";").strip()
    m = re.search(r"\blimit\s+(\d+)\s*$", s)
    if not m:
        return "nolimit"
    return "lim_ord" if re.search(r"\border\s+by\b", s[: m.start()][-400:]) else "lim_noord"


def load_pairs() -> list[dict]:
    """The lands of the five cells, deduplicated by (query, normalized rewritten SQL).

    Deduplicating matters: there are 5 pairs whose rewritten SQL is identical to another ⇒ 161 runs are 156
    distinct rewrites. Re-running the 161 would repeat work with no new information."""
    seen: dict[tuple, dict] = {}
    for store, cell in CELLS.items():
        for f in sorted(glob.glob(f".cache/suggestions_{store}/*.json")):
            try:
                r = json.load(open(f))
            except Exception:
                continue
            if r.get("outcome") != "rewrite_correct":
                continue
            orig, rewritten = r.get("raw_sql"), r.get("optimized_sql")
            if not orig or not rewritten:
                continue
            k = (r.get("query_hash"), h(rewritten))
            if k in seen:
                seen[k]["runs"] += 1
                continue
            et = (r.get("metrics") or {}).get("execution_time") or {}
            seen[k] = {
                "pair_id": f"{r.get('query_hash', '?')[:12]}_{h(rewritten)[:8]}",
                "cell": cell,
                "store": store,
                "query_hash": r.get("query_hash"),
                "class": limit_class(orig),
                # No full-scale baseline (the original blew up) ⇒ group B ⇒ adjudicate at SF1,
                #    where the original COMPLETES. This is the path executor.py:512 already uses.
                "group": "B" if et.get("original_floor_ms") else "A",
                "float_sensitive": bool(r.get("float_sensitive_sf1_only")),
                "raw_sql": orig,
                "optimized_sql": rewritten,
                "runs": 1,
            }
    return list(seen.values())


def preflight(uri: str, group: str, verify_uri: str | None) -> None:
    """THE MATRIX GUARD. Running the wrong cell is the most expensive failure mode of this project:
    the result COMES OUT, looks valid, and is measured against the wrong database. Here we refuse early."""
    from sqlalchemy import create_engine, text

    if group == "B":
        if not verify_uri:
            sys.exit("group B requires VERIFY_DB_URI in .env (the SF1 instance).")
        if verify_uri.strip() == (os.getenv("DB_URI") or "").strip():
            sys.exit(
                "VERIFY_DB_URI == DB_URI. The 'SF1 fallback' would point to the SAME instance,\n"
                "   and group B (original in timeout) would have nowhere to complete. Fix the .env."
            )
    try:
        eng = create_engine(uri, pool_pre_ping=True)
        conn_ctx = eng.connect()
    except Exception as e:
        # A running database is a prerequisite, not a detail: the TPC-DS containers live OUTSIDE this repo
        # (`find -iname "*docker*"` here = empty). A short message instead of a traceback.
        target = re.sub(r"(://[^:]*:)[^@]*@", r"\1***@", uri)
        sys.exit(f"could not connect to {target}\n   {str(e).splitlines()[0][:160]}\n"
                 "   Bring up the TPC-DS SF20 container and check DB_URI in .env.")
    with conn_ctx as c:
        db = c.execute(text("select current_database()")).scalar()
        # TPC-DS has `store_sales`; IMDb/JOB does not. The 5 cells are 100% TPC-DS ⇒ if there is no
        # `store_sales`, the .env is pointing at another workload.
        tpcds = c.execute(text("select to_regclass('store_sales') is not null")).scalar()
        print(f"  database={db}  store_sales={'yes' if tpcds else 'NO'}")
        if not tpcds:
            sys.exit(
                "`store_sales` does not exist in this database ⇒ it is not TPC-DS.\n"
                "   The 5 audited cells are 100% TPC-DS/PostgreSQL. Check DB_URI/DB_TYPE."
            )
        # Without a fresh ANALYZE the planner goes flat, the original stalls and the result is garbage —
        # a SILENT failure that has already cost a day on this project. Warn, do not guess.
        empty = c.execute(
            text(
                "select count(*) from pg_stats s join pg_class r on r.relname=s.tablename "
                "where s.tablename='store_sales'"
            )
        ).scalar()
        if not empty:
            print("  `store_sales` has NO statistics ⇒ run scripts/analyze_dbs.py FIRST.")


def digest(eng, sql: str, budget_s: int) -> tuple[int | None, str | None, str | None]:
    """OWN CONNECTION PER SIDE, not a shared one. If the ORIGINAL blows past the
    `statement_timeout`, PostgreSQL aborts the transaction and EVERY following command returns
    `InFailedSqlTransaction` — the rewrite inherited the original's error and it became impossible to know whether
    IT would have completed. It bit on pair 1aaf0913/P1-1c (21/11): original in timeout ⇒ rewrite
    reported as an error without ever having been executed."""
    from sqlalchemy import text

    inner = (sql or "").strip().rstrip(";").strip()
    try:
        with eng.connect() as conn:
            conn.execute(text(f"SET statement_timeout = '{int(budget_s)}s'"))
            row = conn.execute(text(SQL_DIGEST.format(inner=inner))).fetchone()
            return int(row[0]), row[1], None
    except Exception as e:
        return None, None, str(e).splitlines()[0][:300]


def sample(eng, sql: str, off: int, lim: int, budget_s: int) -> list[str]:
    """Also with its own connection, for the same reason as `digest`."""
    from sqlalchemy import text

    inner = (sql or "").strip().rstrip(";").strip()
    try:
        with eng.connect() as conn:
            conn.execute(text(f"SET statement_timeout = '{int(budget_s)}s'"))
            return [r[0] for r in conn.execute(text(SQL_SAMPLE.format(inner=inner, off=off, lim=lim)))]
    except Exception:
        return []


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", choices=["A", "B"], default="A",
                    help="A = measured SF20 baseline (runs on DB_URI) · B = original in timeout (SF1, VERIFY_DB_URI)")
    ap.add_argument("--scope", choices=["nolimit", "all"], default="nolimit",
                    help="nolimit (default) = only the queries WITHOUT their own `LIMIT`, the only test with "
                         "information · all = the 156 pairs, including the vacuous ones")
    ap.add_argument("--budget", type=int, default=1800, help="statement_timeout per side, in seconds")
    ap.add_argument("--out", default=".cache/_r2d1_full_resultset.json")
    ap.add_argument("--limit", type=int, help="runs only the first N pairs (pilot)")
    ap.add_argument("--dry-run", action="store_true", help="shows the plan and exits, without touching the database")
    ap.add_argument("--yes", action="store_true", help="confirms the execution after the preflight")
    a = ap.parse_args()

    pairs = load_pairs()
    per_class = defaultdict(int)
    for p in pairs:
        per_class[p["class"]] += 1

    print("=== INVENTORY (the 5 cells of the adherence audit) ===")
    print(f"  distinct pairs: {len(pairs)}  (runs: {sum(p['runs'] for p in pairs)})")
    for k, label in (("lim_ord", "LIMIT+ORDER BY → VACUOUS"),
                      ("lim_noord", "LIMIT without ORDER BY → ill-defined"),
                      ("nolimit", "no LIMIT → THE REAL TEST")):
        print(f"    {per_class[k]:3d}  {label}")

    queue = [p for p in pairs if p["group"] == a.group]
    if a.scope == "nolimit":
        queue = [p for p in queue if p["class"] == "nolimit"]
    queue.sort(key=lambda p: p["pair_id"])
    if a.limit:
        queue = queue[: a.limit]

    done = {}
    if os.path.exists(a.out):
        # Resume from an existing output; never overwrite one this version cannot read (the historical
        #    `.cache/_r2d1_full_resultset.json` predates the English key names) — pass another --out.
        prev = json.load(open(a.out))
        if prev and "pair_id" not in prev[0]:
            sys.exit(f"{a.out} uses an older key schema — not overwriting it; pass a different --out")
        done = {r["pair_id"]: r for r in prev}
    queue = [p for p in queue if p["pair_id"] not in done]

    print(f"\n=== QUEUE: group {a.group} · scope {a.scope} ===")
    print(f"  to run: {len(queue)}   (already done and resumed: {len(done)})")
    if a.group == "B":
        print("  group B = equivalence at SF1, NOT at full scale. Declare it separately in the paper.")
    nf = sum(1 for p in queue if p["float_sensitive"])
    if nf:
        print(f"  {nf} of these have float_sensitive_sf1_only (#17) ⇒ PROVISIONAL land. Count separately.")
    if not queue:
        print("  nothing to do.")
        return
    if a.dry_run:
        for p in queue:
            print(f"    {p['pair_id']}  {p['cell']:6s} {p['class']:9s} runs={p['runs']}")
        return

    uri = os.getenv("VERIFY_DB_URI") if a.group == "B" else os.getenv("DB_URI")
    if not uri:
        sys.exit("missing DB_URI (or VERIFY_DB_URI for group B) in the environment.")
    print("\n=== PREFLIGHT ===")
    preflight(uri, a.group, os.getenv("VERIFY_DB_URI"))
    if not a.yes:
        sys.exit("\npass --yes to execute (the preflight passed).")

    from sqlalchemy import create_engine

    eng = create_engine(uri, pool_pre_ping=True)
    res = list(done.values())
    print(f"\n=== RUNNING {len(queue)} pairs (budget {a.budget}s per side) ===")
    for i, p in enumerate(queue, 1):
        t0 = time.time()
        # No shared connection here: `digest` and `sample` open their own. See the comment in
        #    `digest` — the original in timeout aborted the transaction and contaminated the rewrite.
        n_o, d_o, e_o = digest(eng, p["raw_sql"], a.budget)
        n_n, d_n, e_n = digest(eng, p["optimized_sql"], a.budget)
        if e_o or e_n:
            verdict = "error"
            div = []
        elif n_o != n_n:
            verdict = "cardinality_differs"
            div = []
        elif d_o != d_n:
            # It may be FORMATTING (numeric vs float). Keep a sample BEYOND row 100 —
            # that is where the reviewer's question lives — for MANUAL adjudication.
            verdict = "digest_differs"
            div = [{"original": o, "rewritten": r}
                   for o, r in zip(sample(eng, p["raw_sql"], 100, 10, a.budget),
                                   sample(eng, p["optimized_sql"], 100, 10, a.budget))
                   if o != r][:10]
        else:
            verdict = "equal"
            div = []
        p2 = {k: v for k, v in p.items() if k not in ("raw_sql", "optimized_sql")}
        p2 |= {"verdict": verdict, "n_original": n_o, "n_rewritten": n_n,
               "digest_original": d_o, "digest_rewritten": d_n,
               "error_original": e_o, "error_rewritten": e_n,
               "divergent_sample": div, "seconds": round(time.time() - t0, 1)}
        res.append(p2)
        json.dump(res, open(a.out, "w"), indent=1, ensure_ascii=False)  # writes after each pair: resumable
        print(f"  [{i}/{len(queue)}] {p['pair_id']} {p['cell']:6s} {verdict:22s} "
              f"n={n_o}/{n_n}  {p2['seconds']}s")

    print(f"\n=== SUMMARY ({a.out}) ===")
    tot = defaultdict(int)
    for r in res:
        tot[r["verdict"]] += 1
    for k, v in sorted(tot.items(), key=lambda x: -x[1]):
        print(f"  {v:4d}  {k}")
    if tot["digest_differs"] or tot["cardinality_differs"]:
        print("\nDo NOT report these as 'non-equivalent' without looking at `divergent_sample`:")
        print("   `numeric` and `double precision` with the same value render differently in ::text.")


if __name__ == "__main__":
    main()
