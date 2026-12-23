#!/usr/bin/env python3
"""Revalidates the 487 accepted P1 runs under the COMPLETE gate of `src/` (EDBT'27 revision, R2-D1/R1).

WHAT IT DOES
  For each distinct Q (original) and Q' (rewrite) of the 487 accepted runs, it runs the SAME gate
  that `src/` uses in `full_multiset` mode:
      SQL   = SQLBackend._ordered_sample_sql(conn, Q, None)   => SELECT * FROM (Q) AS _sample ORDER BY 1..n
      hash  = verification.full_multiset_digest(rows)         => streaming MD5 of str(row)+"\\n" ... + "#rows=N"
  No tolerance, no added LIMIT. The functions are IMPORTED from `src/` (not copied): the strict verdict
  is exactly the gate's. The secondary diagnosis (only on non-MATCH) never changes the verdict.

WHAT IT DOES NOT DO
  It does not modify `.env`, `src/`, the `.cache/suggestions_*` stores or `.cache/_r2d1_full_resultset.json`.
  It does not call any LLM. It does not write to the databases: PG with `default_transaction_read_only=on`;
  MySQL with `SET SESSION TRANSACTION READ ONLY` (init_command). One query at a time (sequential).

ROUTING (explicit; credentials read from the URI lines of `.env` — commented ones included — by port)
  PG    TPC-DS SF20  127.0.0.1:5438/tpcds      | MySQL TPC-DS SF20  127.0.0.1:3308/tpcds
  PG    TPC-DS SF1   127.0.0.1:5437/tpcds_sf1  | MySQL TPC-DS SF1   127.0.0.1:3309/tpcds
  PG    IMDb         127.0.0.1:5436/imdb       | MySQL IMDb         127.0.0.1:3307/imdb
  Each run is revalidated at the scale it was CLASSIFIED at: full scale -> SF20 (or the complete IMDb);
  SF1-dependent -> SF1 instance.

OUTPUT (`.cache/reval_487_full_gate/`, or `.../smoke/` with --smoke)
  manifest.json · results_q.jsonl · results_qprime.jsonl · verdicts_487.csv · summary.json · runner.log

TIMING NOTE: `elapsed_s` is a wall-clock diagnostic, never a reported number. The published run
  (2026-12-22, 14:48-16:36 local time) used `time.time()`; this version uses `time.perf_counter()`.
  The verdicts (`status`, `row_count`, `digest`, `match_status`) do not depend on the clock. The
  `script_sha256` recorded in `manifest.json` is the hash of that earlier (Portuguese-commented) copy.

USAGE
  .venv/bin/python scripts/revalidate_all_487.py --manifest-only      # manifest + sanity check only
  .venv/bin/python scripts/revalidate_all_487.py --smoke              # 1 Q/Q' pair per instance
  .venv/bin/python scripts/revalidate_all_487.py                      # full batch (resumable)
  .venv/bin/python scripts/revalidate_all_487.py --retry-timeouts --timeout-s 900
  .venv/bin/python scripts/revalidate_all_487.py --report             # re-aggregate and print
"""
from __future__ import annotations

import argparse
import collections
import csv
import datetime as dt
import decimal
import glob
import hashlib
import inspect
import json
import math
import os
import platform
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from gen_table_T1 import CELLS, STORE_FILTER  # noqa: E402
from rev_r1_sf20_primary import full_scale  # noqa: E402

METHOD_VERSION = "reval487-v1 (src full_multiset gate, no tolerance, no added LIMIT)"
EXPECTED = {"runs": 487, "full_scale": 286, "sf1_dep": 201, "q": 61, "qprime": 453}
ROW_CAP = 200_000  # rows kept in memory for the diagnosis (TPC-DS <=100, JOB = 1)

# The 6 pre-logging runs (no `perf_scale`, before 2026-08-24) identified by hand on 2026-12-13.
PRE_LOGGING_SUSPECTS = {("M2b", "q18"), ("M2b", "q85"), ("M2b", "q96"),
                        ("RAW", "q69"), ("AL", "q25"), ("L0c", "q69")}

INSTANCES = {
    # (engine, workload, scale) -> instance
    ("PG", "TPC-DS", "SF20"): dict(name="pg_tpcds_sf20", kind="pg", port=5438, db="tpcds"),
    ("PG", "TPC-DS", "SF1-dep"): dict(name="pg_tpcds_sf1", kind="pg", port=5437, db="tpcds_sf1"),
    ("PG", "IMDb", "IMDb"): dict(name="pg_imdb", kind="pg", port=5436, db="imdb"),
    ("MySQL", "TPC-DS", "SF20"): dict(name="mysql_tpcds_sf20", kind="mysql", port=3308, db="tpcds"),
    ("MySQL", "TPC-DS", "SF1-dep"): dict(name="mysql_tpcds_sf1", kind="mysql", port=3309, db="tpcds"),
    ("MySQL", "IMDb", "IMDb"): dict(name="mysql_imdb", kind="mysql", port=3307, db="imdb"),
}


# ───────────────────────────────────────────── utilidades ─────────────────────────────────────────────

def now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


class Log:
    def __init__(self, path):
        self.f = open(path, "a", buffering=1)

    def __call__(self, msg):
        line = f"[{now()}] {msg}"
        print(line, flush=True)
        self.f.write(line + "\n")


def ws(sql: str | None) -> str:
    return " ".join((sql or "").split()).rstrip(";").strip()


def sha12(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()[:12]


def append_jsonl(path, rec):
    with open(path, "a") as f:
        f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
        f.flush()
        os.fsync(f.fileno())


def load_latest(path) -> dict:
    out = {}
    if os.path.exists(path):
        for line in open(path):
            line = line.strip()
            if line:
                r = json.loads(line)
                out[r["key"]] = r
    return out


def query_ids() -> dict:
    m = collections.defaultdict(set)
    for p in glob.glob("queries/**/*.json", recursive=True):
        try:
            d = json.load(open(p))
        except Exception:
            continue
        if isinstance(d, dict) and "sql" in d:
            m[sha12(d["sql"])].add(os.path.splitext(os.path.basename(p))[0])
    return {k: sorted(v)[0] for k, v in m.items()}


# ───────────────────────────────────────────── manifesto ─────────────────────────────────────────────

def build_manifest(log) -> dict:
    qid = query_ids()
    runs = []
    for store, (cod, arm, ds, eng, acha, escreve) in CELLS.items():
        for f in sorted(glob.glob(f".cache/suggestions_{store}/*.json")):
            try:
                r = json.load(open(f))
            except Exception:
                continue
            fl = STORE_FILTER.get(store)
            if fl and fl not in str(r.get("model")):
                continue
            w = r.get("writer")
            w = w.get("model") if isinstance(w, dict) else w
            if r.get("outcome") == "timeout" and not w:
                continue
            if r.get("outcome") != "rewrite_correct":
                continue
            e = ((r.get("metrics") or {}).get("execution_time") or {}) or {}
            full = full_scale(r, e, ds)
            scale = "IMDb" if ds == "IMDb" else ("SF20" if full else "SF1-dep")
            qh = r.get("query_hash")
            q = qid.get(qh, "?")
            pre = (cod, q) in PRE_LOGGING_SUSPECTS and "perf_scale" not in e and full \
                and str(r.get("timestamp", ""))[:10] < "2026-08-24"
            runs.append(dict(
                run_file=f, store=store, cell=cod, arm=arm, workload=ds, engine=eng, finder=acha,
                writer=escreve, timestamp=r.get("timestamp"), query_id=q, query_hash=qh,
                full_scale=full, scale=scale, pre_logging_suspected_sf1=pre,
                original_ms=e.get("original_ms"), optimized_ms=e.get("optimized_ms"),
                original_floor_ms=e.get("original_floor_ms"), perf_scale=e.get("perf_scale"),
                float_sensitive_sf1_only=bool(r.get("float_sensitive_sf1_only")),
                raw_sql=r.get("raw_sql"), optimized_sql=r.get("optimized_sql"),
            ))
    # chaves
    for x in runs:
        inst = INSTANCES[(x["engine"], x["workload"], x["scale"])]["name"]
        x["instance"] = inst
        x["q_key"] = f"{inst}|{x['query_hash']}"
        x["qp_key"] = f"{x['q_key']}|{sha12(ws(x['optimized_sql']))}"
        x["qp_key_lower"] = f"{x['q_key']}|{sha12(ws(x['optimized_sql']).lower())}"
    n_full = sum(x["full_scale"] for x in runs)
    counts = dict(runs=len(runs), full_scale=n_full, sf1_dep=len(runs) - n_full,
                  q=len({x["q_key"] for x in runs}),
                  qprime=len({x["qp_key_lower"] for x in runs}),
                  qprime_case_sensitive=len({x["qp_key"] for x in runs}),
                  qprime_bytes_exact=len({(x["q_key"], x["optimized_sql"]) for x in runs}),
                  pre_logging_suspects=sum(x["pre_logging_suspected_sf1"] for x in runs),
                  unmapped_query_ids=sum(x["query_id"] == "?" for x in runs),
                  missing_sql=sum(not x["raw_sql"] or not x["optimized_sql"] for x in runs))
    log(f"manifesto: {counts}")
    return dict(runs=runs, counts=counts)


def sanity(counts, log) -> None:
    bad = [f"{k}={counts[k]} (esperado {v})" for k, v in EXPECTED.items() if counts[k] != v]
    if counts["pre_logging_suspects"] != 6:
        bad.append(f"pre_logging_suspects={counts['pre_logging_suspects']} (esperado 6)")
    if counts["missing_sql"] or counts["unmapped_query_ids"]:
        bad.append(f"missing_sql={counts['missing_sql']} unmapped={counts['unmapped_query_ids']}")
    diff = counts["qprime_case_sensitive"] - counts["qprime"]
    if diff:
        bad.append(f"Q' case-sensitive={counts['qprime_case_sensitive']} vs 453 (Δ={diff}) — confirmar antes")
    if bad:
        for b in bad:
            log(f"SANITY: {b}")
        sys.exit("sanity check failed — nothing was executed.")
    log("sanity OK: 487 runs · 286 full scale · 201 SF1-dep · 61 Q · 453 Q' · 6 pre-logging")


# ───────────────────────────────────────────── connections ──────────────────────────────────────────

def env_credentials() -> dict:
    """port -> (user, password), from ALL the URI lines of .env (commented ones included)."""
    creds = {}
    for line in open(".env"):
        m = re.search(r"(postgresql|mysql\+pymysql)://([^:/@]+):([^@]*)@[^:/]+:(\d+)/", line)
        if m:
            creds.setdefault(int(m.group(4)), (m.group(2), m.group(3)))
    return creds


class Instance:
    def __init__(self, spec, creds, timeout_s):
        from sqlalchemy import create_engine
        from sqlalchemy.pool import NullPool
        self.spec, self.name, self.kind = spec, spec["name"], spec["kind"]
        user, pw = creds[spec["port"]]
        self.timeout_s = timeout_s
        if self.kind == "pg":
            url = f"postgresql+psycopg2://{user}:{pw}@127.0.0.1:{spec['port']}/{spec['db']}"
            self.engine = create_engine(url, poolclass=NullPool, connect_args={
                "options": "-c default_transaction_read_only=on"})
        else:
            url = f"mysql+pymysql://{user}:{pw}@127.0.0.1:{spec['port']}/{spec['db']}"
            self.engine = create_engine(url, poolclass=NullPool, connect_args={
                "init_command": "SET SESSION TRANSACTION READ ONLY",
                "read_timeout": timeout_s + 30, "write_timeout": timeout_s + 30})

    def connect(self):
        from sqlalchemy import text
        conn = self.engine.connect()
        if self.kind == "pg":
            conn.execute(text(f"SET statement_timeout = '{int(self.timeout_s)}s'"))
        else:
            conn.execute(text(f"SET SESSION MAX_EXECUTION_TIME = {int(self.timeout_s * 1000)}"))
        return conn

    def info(self) -> dict:
        from sqlalchemy import text
        with self.connect() as c:
            v = c.execute(text("SELECT version()")).scalar()
            if self.kind == "pg":
                ro = c.execute(text("SHOW transaction_read_only")).scalar()
                to = c.execute(text("SHOW statement_timeout")).scalar()
            else:
                ro = c.execute(text("SELECT @@session.transaction_read_only")).scalar()
                to = c.execute(text("SELECT @@session.max_execution_time")).scalar()
        return dict(instance=self.name, port=self.spec["port"], db=self.spec["db"], version=v,
                    read_only=str(ro), timeout=str(to))


def classify_exc(e) -> tuple[str, str | None, str]:
    msg = str(getattr(e, "orig", None) or e).strip()
    code = None
    orig = getattr(e, "orig", None)
    if orig is not None:
        code = getattr(orig, "pgcode", None)
        if code is None and getattr(orig, "args", None):
            code = orig.args[0] if isinstance(orig.args[0], int) else None
    low = msg.lower()
    timeout = ("statement timeout" in low or "maximum statement execution time" in low
               or code in (3024, "57014") or ("timed out" in low) or code == 2013)
    return ("TIMEOUT" if timeout else "ERROR"), (str(code) if code is not None else None), msg[:2000]


def execute_gate(inst: Instance, sql: str):
    """The src/ gate, verbatim: _ordered_sample_sql(.., None) + streaming full_multiset_digest.
    It only adds a 'tap' that keeps up to ROW_CAP rows for the diagnosis."""
    from sqlalchemy import text
    from src.pipeline.backends.relational.sql import SQLBackend
    from src.pipeline.verification import full_multiset_digest
    stripped = sql.strip().rstrip(";").strip()
    kept = []
    t0 = time.perf_counter()
    try:
        with inst.connect() as conn:
            wrapped = SQLBackend._ordered_sample_sql(None, conn, stripped, None)
            res = conn.execution_options(stream_results=True, max_row_buffer=5000).execute(text(wrapped))

            def tap(rows):
                for row in rows:
                    if len(kept) < ROW_CAP:
                        kept.append(tuple(row))
                    yield row
            digest, n = full_multiset_digest(tap(res))
        return dict(status="OK", row_count=n, digest=digest, elapsed_s=round(time.perf_counter() - t0, 3),
                    error=None, error_code=None), kept
    except Exception as e:
        st, code, msg = classify_exc(e)
        return dict(status=st, row_count=None, digest=None, elapsed_s=round(time.perf_counter() - t0, 3),
                    error=msg, error_code=code), None


def execute_direct(inst: Instance, sql: str):
    """ERROR diagnosis: runs the SQL WITHOUT the `_sample` wrapper and returns the rows (database order)."""
    from sqlalchemy import text
    stripped = sql.strip().rstrip(";").strip()
    t0 = time.perf_counter()
    try:
        with inst.connect() as conn:
            res = conn.execution_options(stream_results=True, max_row_buffer=5000).execute(text(stripped))
            rows = []
            n = 0
            for row in res:
                n += 1
                if len(rows) < ROW_CAP:
                    rows.append(tuple(row))
        return dict(status="OK", row_count=n, elapsed_s=round(time.perf_counter() - t0, 3)), rows
    except Exception as e:
        st, code, msg = classify_exc(e)
        return dict(status=st, error=msg, error_code=code, elapsed_s=round(time.perf_counter() - t0, 3)), None


def q3_rows_without_limit(inst: Instance, sql: str):
    import sqlglot
    from sqlalchemy import text
    t = sqlglot.parse_one(sql.strip().rstrip(";"), read="postgres")
    t.set("limit", None)
    try:
        with inst.connect() as conn:
            return conn.execute(text(f"SELECT count(*) FROM ({t.sql('postgres')}) AS _nolimit")).scalar()
    except Exception as e:
        return f"erro: {classify_exc(e)[2][:200]}"


# ───────────────────────────────────────────── diagnosis ────────────────────────────────────────────

def _num_norm(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, decimal.Decimal):
        return v.normalize() if v.is_finite() else v
    if isinstance(v, float):
        return decimal.Decimal(repr(v)).normalize() if math.isfinite(v) else v
    if isinstance(v, int):
        return decimal.Decimal(v)
    return v


def _isclose_row(a, b, tol=1e-9):
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        nx = isinstance(x, (int, float, decimal.Decimal)) and not isinstance(x, bool)
        ny = isinstance(y, (int, float, decimal.Decimal)) and not isinstance(y, bool)
        if nx and ny:
            if not math.isclose(float(x), float(y), rel_tol=tol, abs_tol=tol):
                return False
        elif x != y:
            return False
    return True


def col_types(rows):
    if not rows:
        return []
    out = [set() for _ in rows[0]]
    for r in rows[:1000]:
        for i, v in enumerate(r):
            out[i].add(type(v).__name__)
    return [sorted(s) for s in out]


def diagnose(q_res, q_rows, p_res, p_rows, query_id, q3_nolimit):
    d = dict(row_count_q=q_res.get("row_count"), row_count_qprime=p_res.get("row_count"),
             col_types_q=col_types(q_rows or []), col_types_qprime=col_types(p_rows or []))
    if q_rows is None or p_rows is None:
        d["note"] = "rows unavailable for diagnosis"
        return d
    complete = len(q_rows) == q_res["row_count"] and len(p_rows) == p_res["row_count"]
    d["rows_fully_captured"] = complete
    sq, sp = [str(r) for r in q_rows], [str(r) for r in p_rows]
    d["first_divergent_rows_db_order"] = [
        dict(pos=i, q=a, qprime=b) for i, (a, b) in enumerate(zip(sq, sp)) if a != b][:5]
    cq, cp = collections.Counter(sq), collections.Counter(sp)
    d["only_in_q"] = list((cq - cp).elements())[:5]
    d["only_in_qprime"] = list((cp - cq).elements())[:5]
    d["distinct_rows_q"], d["distinct_rows_qprime"] = len(cq), len(cp)
    if q_res["row_count"] == p_res["row_count"] and complete:
        # (b) multiset sorted in Python (catches ai_ci collation / musl vs glibc in the database order)
        d["b_python_sorted_multiset_equal"] = sorted(sq) == sorted(sp)
        # (a) Decimal.normalize() / exact numeric conversion
        nq = sorted(str(tuple(_num_norm(v) for v in r)) for r in q_rows)
        np_ = sorted(str(tuple(_num_norm(v) for v in r)) for r in p_rows)
        d["a_numeric_normalized_equal"] = nq == np_
        # (c) 1e-9 tolerance (flag only)
        kq = sorted(q_rows, key=lambda r: str(tuple(_num_norm(v) for v in r)))
        kp = sorted(p_rows, key=lambda r: str(tuple(_num_norm(v) for v in r)))
        d["c_tolerance_1e-9_equal"] = all(_isclose_row(a, b) for a, b in zip(kq, kp))
    if query_id == "q3":
        d["d_q3_rows_without_limit"] = q3_nolimit
    return d


# ───────────────────────────────────────────── execution ────────────────────────────────────────────

def plan(runs):
    """Unique Q and unique Q' (representative = 1st run in file order)."""
    qs, qps = {}, {}
    for x in sorted(runs, key=lambda r: r["run_file"]):
        qs.setdefault(x["q_key"], dict(key=x["q_key"], instance=x["instance"], query_id=x["query_id"],
                                       query_hash=x["query_hash"], sql=x["raw_sql"], n_runs=0))
        qs[x["q_key"]]["n_runs"] += 1
        qps.setdefault(x["qp_key"], dict(key=x["qp_key"], q_key=x["q_key"], instance=x["instance"],
                                         query_id=x["query_id"], sql=x["optimized_sql"], n_runs=0,
                                         sql_text_variants=set()))
        qps[x["qp_key"]]["n_runs"] += 1
        qps[x["qp_key"]]["sql_text_variants"].add(x["optimized_sql"])
    for v in qps.values():
        v["sql_text_variants"] = len(v["sql_text_variants"])
    return qs, qps


def match_status(qr, pr):
    if qr is None:
        return "Q_MISSING", None
    if qr["status"] != "OK":
        return f"Q_{qr['status']}", ("TIMEOUT" if qr["status"] == "TIMEOUT" else "ERROR")
    if pr["status"] != "OK":
        return pr["status"], pr["status"]
    if pr["row_count"] == qr["row_count"] and pr["digest"] == qr["digest"]:
        if qr["row_count"] == 0:
            return "MATCH_VACUOUS_EMPTY", "MATCH_VACUOUS_EMPTY"
        return "MATCH", "MATCH"
    return "MISMATCH", "MISMATCH"


def run(args, outdir, log, manifest, insts):
    qs, qps = plan(manifest["runs"])
    rq_path, rp_path = os.path.join(outdir, "results_q.jsonl"), os.path.join(outdir, "results_qprime.jsonl")
    done_q, done_p = load_latest(rq_path), load_latest(rp_path)

    if args.smoke:
        sel_q, sel_p = [], []
        for spec in INSTANCES.values():
            cands = [q for q in qs.values() if q["instance"] == spec["name"]]
            # the fastest Q by recorded time
            t = {x["q_key"]: x["original_ms"] or 1e12 for x in manifest["runs"]}
            q = min(cands, key=lambda c: (t.get(c["key"], 1e12), c["key"]))
            sel_q.append(q["key"])
            sel_p.append(sorted(k for k, p in qps.items() if p["q_key"] == q["key"])[0])
        q_order = sel_q
        p_by_q = collections.defaultdict(list)
        for k in sel_p:
            p_by_q[qps[k]["q_key"]].append(k)
    else:
        order = [s["name"] for s in INSTANCES.values()]
        q_order = sorted(qs, key=lambda k: (order.index(qs[k]["instance"]), qs[k]["query_id"], k))
        p_by_q = collections.defaultdict(list)
        for k in sorted(qps):
            p_by_q[qps[k]["q_key"]].append(k)

    def needs(rec):
        if rec is None:
            return True
        return args.retry_timeouts and rec["status"] == "TIMEOUT"

    total_p = sum(len(p_by_q[k]) for k in q_order)
    log(f"plan: {len(q_order)} Q · {total_p} Q' · timeout {args.timeout_s}s · already done: "
        f"{len(done_q)} Q / {len(done_p)} Q'")
    q_rows_mem, q3_nolimit_mem = {}, {}
    i_p = 0
    for qk in q_order:
        q = qs[qk]
        inst = insts[q["instance"]]

        def get_q_rows():
            if qk not in q_rows_mem:
                _, rows = execute_gate(inst, q["sql"])
                if rows is None:
                    _, rows = execute_direct(inst, q["sql"])
                q_rows_mem[qk] = rows
            return q_rows_mem[qk]

        if needs(done_q.get(qk)):
            res, rows = execute_gate(inst, q["sql"])
            rec = dict(key=qk, instance=q["instance"], query_id=q["query_id"], query_hash=q["query_hash"],
                       n_runs=q["n_runs"], timeout_s=args.timeout_s, finished_at=now(), **res)
            if rows is not None:
                q_rows_mem[qk] = rows
                rec["col_types"] = col_types(rows)
            if res["status"] == "ERROR":
                dres, drows = execute_direct(inst, q["sql"])
                rec["diagnostic"] = dict(direct=dres)
                q_rows_mem[qk] = drows
            if q["query_id"] == "q3" and inst.kind == "pg":
                q3_nolimit_mem[qk] = q3_rows_without_limit(inst, q["sql"])
                rec["q3_rows_without_limit"] = q3_nolimit_mem[qk]
            append_jsonl(rq_path, rec)
            done_q[qk] = rec
            log(f"Q  {q['instance']:17s} {q['query_id']:5s} {res['status']:7s} rows={res['row_count']} "
                f"{res['elapsed_s']}s {('· ' + (res['error'] or '')[:120]) if res['error'] else ''}")
        qr = done_q[qk]
        for pk in p_by_q[qk]:
            i_p += 1
            if not needs(done_p.get(pk)) and not (args.retry_timeouts and done_q[qk]["status"] == "OK"
                                                 and done_p[pk].get("match_status", "").startswith("Q_")):
                continue
            p = qps[pk]
            res, rows = execute_gate(inst, p["sql"])
            ms, cat = match_status(qr, res)
            rec = dict(key=pk, q_key=qk, instance=p["instance"], query_id=p["query_id"], n_runs=p["n_runs"],
                       sql_text_variants=p["sql_text_variants"], timeout_s=args.timeout_s,
                       finished_at=now(), **res, match_status=ms, category=cat,
                       vacuous_empty=bool(res.get("row_count") == 0 and qr.get("row_count") == 0))
            if cat != "MATCH":
                diag = {}
                if res["status"] == "OK" and qr["status"] == "OK":
                    if q["query_id"] == "q3" and inst.kind == "pg" and qk not in q3_nolimit_mem:
                        q3_nolimit_mem[qk] = q3_rows_without_limit(inst, q["sql"])
                    diag = diagnose(qr, get_q_rows(), res, rows, q["query_id"], q3_nolimit_mem.get(qk))
                elif res["status"] == "ERROR":
                    dres, drows = execute_direct(inst, p["sql"])
                    diag["direct"] = dres
                    qrows = get_q_rows()
                    if drows is not None and qrows is not None:
                        diag["direct_multiset_match"] = sorted(map(str, drows)) == sorted(map(str, qrows))
                        diag["direct_row_count_qprime"] = dres.get("row_count")
                        diag["row_count_q"] = qr.get("row_count") if qr["status"] == "OK" else len(qrows)
                elif qr["status"] != "OK" and res["status"] == "OK":
                    qrows = get_q_rows()
                    if qrows is not None and rows is not None:
                        diag["q_direct_multiset_match"] = sorted(map(str, rows)) == sorted(map(str, qrows))
                rec["diagnostic"] = diag
            append_jsonl(rp_path, rec)
            done_p[pk] = rec
            log(f"Q' [{i_p}/{total_p}] {p['instance']:17s} {p['query_id']:5s} {res['status']:7s} "
                f"rows={res['row_count']} {res['elapsed_s']}s → {ms}"
                f"{(' · ' + (res['error'] or '')[:120]) if res['error'] else ''}")
        q_rows_mem.pop(qk, None)
    log("end of pass.")


# ───────────────────────────────────────────── aggregation ──────────────────────────────────────────

CATS = ["MATCH", "MATCH_VACUOUS_EMPTY", "MISMATCH", "ERROR", "TIMEOUT", "NOT_RUN"]


def aggregate(outdir, manifest, log, smoke=False):
    done_q = load_latest(os.path.join(outdir, "results_q.jsonl"))
    done_p = load_latest(os.path.join(outdir, "results_qprime.jsonl"))
    rows = []
    for x in manifest["runs"]:
        qr, pr = done_q.get(x["q_key"]), done_p.get(x["qp_key"])
        if pr is None:
            ms, cat = "NOT_RUN", "NOT_RUN"
        else:
            ms, cat = match_status(qr, pr)
        rows.append(dict(run_file=x["run_file"], cell=x["cell"], store=x["store"], engine=x["engine"],
                         workload=x["workload"], scale=x["scale"], full_scale=x["full_scale"],
                         instance=x["instance"], query_id=x["query_id"], query_hash=x["query_hash"],
                         q_key=x["q_key"], qp_key=x["qp_key"],
                         pre_logging_suspected_sf1=x["pre_logging_suspected_sf1"],
                         category=cat, match_status=ms,
                         q_rows=qr and qr.get("row_count"), qprime_rows=pr and pr.get("row_count"),
                         q_status=qr and qr.get("status"), qprime_status=pr and pr.get("status"),
                         q_elapsed_s=qr and qr.get("elapsed_s"), qprime_elapsed_s=pr and pr.get("elapsed_s")))
    if smoke:
        rows = [r for r in rows if r["category"] != "NOT_RUN"]
    with open(os.path.join(outdir, "verdicts_487.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    def tab(key):
        t = collections.defaultdict(collections.Counter)
        for r in rows:
            t[key(r)][r["category"]] += 1
        return {str(k): dict(v) for k, v in sorted(t.items(), key=lambda kv: str(kv[0]))}

    summary = dict(
        generated_at=now(), method=METHOD_VERSION, n_runs=len(rows),
        totals=dict(collections.Counter(r["category"] for r in rows)),
        by_block=tab(lambda r: f"{r['engine']} {r['workload']} {r['scale']}"),
        by_cell=tab(lambda r: r["cell"]),
        full_vs_sf1=tab(lambda r: "full_scale_286" if r["full_scale"] else "sf1_dep_201"),
        pre_logging_6=[r for r in rows if r["pre_logging_suspected_sf1"]],
        unique=dict(q=collections.Counter(v["status"] for v in done_q.values()),
                    qprime=collections.Counter(v["category"] for v in done_p.values())),
        non_match_runs=[r for r in rows if r["category"] not in ("MATCH",)],
        zero_row_runs=[r for r in rows if r["q_rows"] == 0 or r["qprime_rows"] == 0],
    )
    json.dump(summary, open(os.path.join(outdir, "summary.json"), "w"), indent=1, ensure_ascii=False,
              default=str)
    log(f"agregado: {summary['totals']}")
    return summary, done_q, done_p


def report(summary, done_q, done_p):
    print("\n=== TOTAIS (runs) ===")
    for c in CATS:
        print(f"  {c:20s} {summary['totals'].get(c, 0):4d}")
    for title, k in (("BLOCK", "by_block"), ("286 vs 201", "full_vs_sf1"), ("CELL", "by_cell")):
        print(f"\n=== por {title} ===")
        print(f"  {'':24s}" + "".join(f"{c[:12]:>13s}" for c in CATS))
        for name, cnt in summary[k].items():
            print(f"  {name:24s}" + "".join(f"{cnt.get(c, 0):13d}" for c in CATS))
    print("\n=== 6 pre-logging ===")
    for r in summary["pre_logging_6"]:
        print(f"  {r['cell']:4s} {r['query_id']:5s} {r['instance']:17s} {r['category']:20s} "
              f"Q rows={r['q_rows']} Q' rows={r['qprime_rows']}")
    print("\n=== unique Q not OK ===")
    for v in done_q.values():
        if v["status"] != "OK":
            print(json.dumps(v, ensure_ascii=False, default=str, indent=1))
    print("\n=== unique Q' not MATCH (full detail) ===")
    for v in done_p.values():
        if v.get("category") != "MATCH":
            print(json.dumps(v, ensure_ascii=False, default=str, indent=1))
    print("\n=== unique Q with row_count == 0 ===")
    for v in done_q.values():
        if v.get("row_count") == 0:
            print(" ", v["key"], v["query_id"])


# ───────────────────────────────────────────── main ─────────────────────────────────────────────

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--timeout-s", type=int, default=300)
    ap.add_argument("--smoke", action="store_true", help="1 Q/Q' pair per instance, in .../smoke/")
    ap.add_argument("--manifest-only", action="store_true")
    ap.add_argument("--retry-timeouts", action="store_true", help="redo only the keys with TIMEOUT")
    ap.add_argument("--report", action="store_true", help="only re-aggregate and print")
    ap.add_argument("--outdir", default=".cache/reval_487_full_gate")
    a = ap.parse_args()
    outdir = os.path.join(a.outdir, "smoke") if a.smoke else a.outdir
    os.makedirs(outdir, exist_ok=True)
    log = Log(os.path.join(outdir, "runner.log"))
    log(f"=== start · args={vars(a)} · pid={os.getpid()}")

    m = build_manifest(log)
    sanity(m["counts"], log)
    if a.report:
        s, dq, dp = aggregate(outdir, json.load(open(os.path.join(outdir, "manifest.json"))), log, a.smoke)
        report(s, dq, dp)
        return

    from sqlalchemy import __version__ as sa_v
    from src.pipeline.backends.relational.sql import SQLBackend
    from src.pipeline.verification import full_multiset_digest
    src_method = inspect.getsource(full_multiset_digest) + inspect.getsource(SQLBackend._ordered_sample_sql)
    try:
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        dirty_src = subprocess.check_output(["git", "status", "--porcelain", "src"], text=True).strip()
    except Exception:
        head, dirty_src = None, None
    creds = env_credentials()
    insts = {s["name"]: Instance(s, creds, a.timeout_s) for s in INSTANCES.values()}
    versions = {}
    for name, inst in insts.items():
        versions[name] = inst.info()
        log(f"instance {name}: {versions[name]}")
        ro = versions[name]["read_only"].lower()
        if ro not in ("on", "1"):
            sys.exit(f"{name} is not read-only ({ro}) — aborted.")
    manifest = dict(
        created_at=now(), method=dict(
            version=METHOD_VERSION, gate_source_sha256=hashlib.sha256(src_method.encode()).hexdigest(),
            script_sha256=hashlib.sha256(open(__file__, "rb").read()).hexdigest(),
            git_head=head, src_dirty=bool(dirty_src), timeout_s=a.timeout_s, row_cap_for_diag=ROW_CAP,
            python=platform.python_version(), sqlalchemy=sa_v),
        instances=versions, counts=m["counts"], runs=m["runs"])
    mpath = os.path.join(outdir, "manifest.json")
    if os.path.exists(mpath) and not a.smoke:
        old = json.load(open(mpath))
        manifest.setdefault("previous_sessions", old.get("previous_sessions", []))
        manifest["previous_sessions"].append(dict(created_at=old.get("created_at"), method=old.get("method"),
                                                  instances=old.get("instances")))
    json.dump(manifest, open(mpath, "w"), indent=1, ensure_ascii=False, default=str)
    log(f"manifest.json gravado ({len(m['runs'])} runs)")
    if a.manifest_only:
        return
    run(a, outdir, log, manifest, insts)
    s, dq, dp = aggregate(outdir, manifest, log, a.smoke)
    report(s, dq, dp)


if __name__ == "__main__":
    main()
