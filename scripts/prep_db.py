#!/usr/bin/env python
"""DB-switch tooling — prepares and validates a database switch (avoids ANALYZE's silent failure).

Pointing DB_URI/VERIFY_DB_URI at a new database without running ANALYZE leaves the planner flat,
degrading FIND and stalling the original at S=1 — zero lands everywhere, looking like a bad model
when it is only missing statistics. Safe flow:

  1. `python scripts/prep_db.py --show tpcds-mysql`   → prints the target's .env block (paste into .env)
  2. (edit .env, RESTART the server)
  3. `python scripts/prep_db.py`                      → ANALYZE main+verify + CANARY (stats present?)

The canary confirms, before running the campaign, that the stats exist (otherwise it stops and warns).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
from sqlalchemy import create_engine, text

load_dotenv()

PRESETS = {
    "tpcds-pg":    ("postgresql://postgres:mysecretpassword@localhost:5435/tpcds",
                    "postgresql://postgres:mysecretpassword@localhost:5437/tpcds", "postgres"),
    "tpcds-mysql": ("mysql+pymysql://root:mysecretpassword@localhost:3308/tpcds",
                    "mysql+pymysql://root:mysecretpassword@localhost:3309/tpcds", "mysql"),
    "imdb-pg":     ("postgresql://postgres:postgres@localhost:5436/imdb", "", "postgres"),
    "imdb-mysql":  ("mysql+pymysql://root:mysql@localhost:3307/imdb", "", "mysql"),
}


def show(target: str) -> None:
    if target not in PRESETS:
        sys.exit(f"unknown target '{target}'. options: {', '.join(PRESETS)}")
    uri, verify, dbtype = PRESETS[target]
    bench = "tpcds" if "tpcds" in target else "imdb"
    print(f"# --- .env block for {target} (paste into .env and RESTART the server) ---")
    print(f"DB_TYPE={dbtype}")
    print(f"DB_URI={uri}")
    print(f"VERIFY_DB_URI={verify}" + ("" if verify else "   # (no verify for this target)"))
    print(f"SUGGESTION_STORE_DIR=.cache/suggestions_{target.replace('-', '_')}")
    print(f"INDEX_SUGGESTION_STORE_DIR=.cache/index_suggestions_{target.replace('-', '_')}")
    print(f"# then: python scripts/analyze_dbs.py  (or this script with no args) — {bench}")


def _canary(label: str, uri: str | None) -> bool:
    """After ANALYZE, do the planner's stats exist? PG: rows in pg_stats (user schema). MySQL:
    table_rows populated on the largest table. Returns True if OK; empty (no verify) skips rather
    than failing."""
    if not uri:
        print(f"  {label}: (not set — skipped)")
        return True
    try:
        engine = create_engine(uri)
        with engine.connect() as conn:
            conn.execute(text("commit"))
            if uri.startswith("mysql"):
                row = conn.execute(text(
                    "SELECT table_name, table_rows FROM information_schema.tables "
                    "WHERE table_schema = DATABASE() ORDER BY table_rows DESC LIMIT 1")).fetchone()
                ok = bool(row and (row[1] or 0) > 0)
                detail = f"largest table {row[0]}={row[1]} rows" if row else "no tables"
            else:
                n = conn.execute(text(
                    "SELECT count(*) FROM pg_stats WHERE schemaname NOT IN "
                    "('pg_catalog','information_schema')")).scalar()
                mx = conn.execute(text(
                    "SELECT relname, reltuples::bigint FROM pg_class WHERE relkind='r' "
                    "ORDER BY reltuples DESC LIMIT 1")).fetchone()
                ok = (n or 0) > 0 and bool(mx and (mx[1] or 0) > 0)
                detail = f"{n} columns with stats · largest table {mx[0]}={mx[1]} rows" if mx else f"{n} stats"
        mark = "✅ stats OK" if ok else "❌ FLAT (stats missing — DO NOT run the campaign!)"
        print(f"  {label}: {mark} — {detail}  ({uri.split('@')[-1]})")
        return ok
    except Exception as e:
        print(f"  {label}: ERROR — {str(e)[:120]}")
        return False


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--show":
        show(sys.argv[2] if len(sys.argv) > 2 else "")
        return
    from scripts.analyze_dbs import analyze
    print(f"Current DB: DB_TYPE={os.getenv('DB_TYPE')} · {(os.getenv('DB_URI') or '?').split('@')[-1]}")
    print("\n1) ANALYZE:")
    analyze("primary (DB_URI)", os.getenv("DB_URI"))
    analyze("verify  (VERIFY_DB_URI)", os.getenv("VERIFY_DB_URI"))
    print("\n2) CANARY (stats present?):")
    ok_main = _canary("primary", os.getenv("DB_URI"))
    ok_verify = _canary("verify ", os.getenv("VERIFY_DB_URI"))
    print()
    if ok_main and ok_verify:
        print("✅ READY — stats OK on main and verify. You can run the campaign.")
    else:
        print("❌ STOP — stats missing. Run ANALYZE / check the DB before any run (silent failure).")
        sys.exit(1)


if __name__ == "__main__":
    main()
