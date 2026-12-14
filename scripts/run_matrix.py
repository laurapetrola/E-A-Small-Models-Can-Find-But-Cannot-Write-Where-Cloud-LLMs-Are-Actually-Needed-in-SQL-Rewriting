#!/usr/bin/env python3
"""Characterization-matrix runner (the thing that replaces ~1000 manual curls).

Set MODEL_FAMILY + DB_TYPE/DB_URI (+ DISABLE_SEMANTIC_CACHE=on, APPLY_HEURISTICS) in .env, restart
the server, then run this for that config. It walks the query corpus and sends each query to /pipeline
N times; the server saves every run to .cache/suggestions. Repeat per config (model x engine), swapping
.env + restarting between. A failing query is logged to .cache/matrix_failures.log and skipped, never
halting the matrix; --preflight runs EXPLAIN only (no LLM) to find engine-dialect breakage first.

--resume relies on `_done_counts` matching the server's own (model, db_type, apply_mode) labeling, and
`RUN_ATTEMPT_FACTOR` bounds retries on queries whose original never finishes (see cell-doc tooling,
which treats both as ground truth). The process exits 2 only when zero runs were measured AND there
were real failures, so an orchestrating chain never mistakes an empty cell for a completed one.
"""
import argparse
import glob
import json
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dotenv import load_dotenv
load_dotenv()

URL = os.getenv("PIPELINE_URL", "http://localhost:8000/pipeline/input")
STREAM_URL = os.getenv("PIPELINE_STREAM_URL", "http://localhost:8000/pipeline/stream")
FAIL_LOG = ".cache/matrix_failures.log"


def _run_stream(sql, timeout):
    """POST to /pipeline/stream (SSE) and print each node event live; return the final result dict."""
    body = json.dumps({"sql": sql}).encode()
    req = urllib.request.Request(STREAM_URL, data=body, headers={"Content-Type": "application/json"})
    result = None
    with urllib.request.urlopen(req, timeout=timeout) as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            try:
                ev = json.loads(line[5:].strip())
            except Exception:
                continue
            if ev.get("done"):
                result = ev.get("result")
            else:
                node, status = ev.get("node", "?"), ev.get("status", "")
                el = ev.get("node_elapsed_s")
                tail = f" ({el:.0f}s)" if isinstance(el, (int, float)) else ""
                print(f"      ↳ {node}: {status}{tail}")
    return result or {}


def _benchmark_subdir(benchmark):
    """TPC-DS and JOB live in separate databases; only run queries matching the connected DB_URI."""
    if benchmark == "both":
        return None
    if benchmark in ("tpcds", "job"):
        return benchmark.upper().replace("TPCDS", "TPCDS")
    uri = (os.getenv("DB_URI") or "").lower()
    return "JOB" if "imdb" in uri or "job" in uri else "TPCDS"


def _collect(dirs, only, benchmark):
    sub = _benchmark_subdir(benchmark)
    files = []
    for d in dirs:
        pat = f"queries/{d}/{sub}/**/*.json" if sub else f"queries/{d}/**/*.json"
        files += sorted(glob.glob(pat, recursive=True))
    files = [f for f in files if os.path.basename(f) != "workload_registry.json"]
    if only:
        stems = set(only)
        files = [f for f in files if os.path.splitext(os.path.basename(f))[0] in stems]
    return files


def _stem(f):
    return os.path.splitext(os.path.basename(f))[0]


def preflight(files):
    """Runs EXPLAIN on each original query against the current engine (no LLM); catches dialect breakage fast."""
    from src.pipeline.backends import get_backend
    backend = get_backend()
    engine = os.getenv("DB_TYPE", "?")
    print(f"== PREFLIGHT (EXPLAIN, no LLM) | engine={engine} | {len(files)} queries ==")
    broken = []
    for f in files:
        sql = json.load(open(f))["sql"]
        try:
            ex = backend.explain(sql)
            if ex.get("error"):
                broken.append(_stem(f)); print(f"  FAIL {_stem(f)}: {str(ex['error'])[:90]}")
            else:
                print(f"  OK {_stem(f)}")
        except Exception as e:
            broken.append(_stem(f)); print(f"  FAIL {_stem(f)}: {str(e)[:90]}")
    print(f"\n== {len(files)-len(broken)} ok, {len(broken)} broken on this engine ==")
    if broken:
        print(f"broken: {sorted(broken)}\n→ fix the dialect of these before running the matrix here.")


def _done_counts(model, apply_mode_now):
    """For --resume: count completed runs per query_hash already in the store for this
    (model, engine, arm). A run counts as done only once the server saved it (it carries a
    suggestion/outcome); HTTP/timeout failures (never saved) are correctly not counted, so they
    get retried. db_type uses the same source the server tags with (get_db_type)."""
    from src.pipeline.discovery.suggestion_store import load_all
    try:
        from src.pipeline.backends import get_db_type
        eng = get_db_type() or None
    except Exception:
        eng = os.getenv("DB_TYPE") or None
    counts = {}
    baseline_timeouts = {}
    for r in load_all():
        if r.get("model") != model or (r.get("db_type") or None) != eng:
            continue
        if bool(r.get("apply_mode", False)) != apply_mode_now:
            continue
        h = r.get("query_hash")
        if not h:
            continue
        if r.get("outcome") == "timeout" and not r.get("writer"):
            baseline_timeouts[h] = baseline_timeouts.get(h, 0) + 1
            continue
        counts[h] = counts.get(h, 0) + 1
    for h, n in baseline_timeouts.items():
        print(f"   [resume] {h[:10]}: {n} client-side timeout(s) not counted as runs "
              f"({counts.get(h, 0)} real run(s) on record) — the RUN exceeded the {'{}'.format(os.getenv('RUN_HTTP_TIMEOUT_HINT', '~40min'))} "
              f"HTTP budget (this says nothing about the original query), retrying")
    return counts, baseline_timeouts


def _wait_server_idle(max_wait_s: int = 4 * 3600, poll_s: int = 15) -> None:
    """Wait until the server has NO request in flight (GET /pipeline/inflight).
    After a client timeout the server keeps running the abandoned request and saves it; launching the next
    run in that window makes two pipelines compete for GPU and database, contaminating latencies.
    An older server without the endpoint: warn and continue (previous behaviour)."""
    url = URL.rsplit("/", 1)[0] + "/inflight"
    t0, warned = time.monotonic(), False
    while True:
        try:
            with urllib.request.urlopen(url, timeout=10) as r:
                n = json.loads(r.read()).get("inflight", 0)
        except Exception as e:
            print(f"  /pipeline/inflight unavailable ({str(e)[:60]}) - not waiting for idle")
            return
        if n == 0:
            if warned:
                print(f"  server idle after waiting {time.monotonic() - t0:.0f}s - continuing")
            return
        if not warned:
            print(f"  server has {n} request(s) in flight (abandoned run?) - waiting before launching")
            warned = True
        if time.monotonic() - t0 > max_wait_s:
            sys.exit(f"server busy for more than {max_wait_s}s - aborting instead of measuring concurrently")
        time.sleep(poll_s)


def matrix(files, runs, timeout, resume=False, stream=False):
    from src.routers.input_router import _model_label
    model = _model_label() or os.getenv("MODEL_FAMILY", "?")
    engine = os.getenv("DB_TYPE", "?")
    arm = "guided" if os.getenv("APPLY_HEURISTICS", "").strip().lower() in ("1", "true", "on", "yes") else "unaided"
    if os.getenv("DISABLE_SEMANTIC_CACHE", "").strip().lower() not in ("1", "true", "on", "yes"):
        print("DISABLE_SEMANTIC_CACHE is NOT on in the server's .env — repeated runs may hit the cache "
              "(cache_hit skips the model). Set it + restart the server before measuring.")
    from src.pipeline.nodes.corrector import two_agent_mode, writer_label
    writer_tag = f" writer={writer_label()}" if two_agent_mode() else ""
    run_arm = os.getenv("RUN_ARM", "raw")
    from src.pipeline.masking import masking_enabled, mask_scope
    mask_tag = f" · MASKING={mask_scope()}" if (masking_enabled() and writer_label().startswith("cloud")) else ""
    print(f"== MATRIX | model={model} engine={engine} run_arm={run_arm} · heuristics={arm}{writer_tag}{mask_tag} | {len(files)} queries × {runs} runs"
          f"{' | --resume' if resume else ''} ==")
    from src.pipeline.discovery.suggestion_store import _query_hash
    done, timed_out = _done_counts(model, arm == "guided") if resume else ({}, {})
    ok = fail = skipped = capped = 0

    attempt_factor = float(os.getenv("RUN_ATTEMPT_FACTOR", "2"))
    attempt_budget = max(runs + 1, int(runs * attempt_factor))
    failures = []
    for f in files:
        stem = _stem(f)
        sql = json.load(open(f))["sql"]
        already = done.get(_query_hash(sql), 0) if resume else 0
        todo = max(0, runs - already)
        if resume and todo == 0:
            print(f"  {stem}: already has {already}/{runs} in the store for ({model},{engine},{arm}) — skipping")
            skipped += 1
            continue
        _to = timed_out.get(_query_hash(sql), 0) if resume else 0
        if resume and (already + _to) >= attempt_budget:
            print(f"  {stem}: ATTEMPT CEILING reached — {already} real run(s) + {_to} baseline "
                  f"timeout(s) = {already + _to} attempts, budget {attempt_budget} "
                  f"({attempt_factor:g} x {runs}). The original does not finish inside the gate; "
                  f"further retries re-measure the same fact. Stopping this query at n={already}.")
            capped += 1
            continue
        if resume and already:
            print(f"  {stem}: {already}/{runs} done — running +{todo}")
        for k in range(todo):
            i = already + k + 1
            _wait_server_idle()      # never launch while an (abandoned) pipeline is still running
            t0 = time.monotonic()    # time.time() jumps under WSL (2400 s timeouts showed as ~2182 s)
            try:
                if stream:
                    print(f"  {stem} run{i}: …")
                    res = _run_stream(sql, timeout)
                else:
                    data = json.dumps({"sql": sql}).encode()
                    req = urllib.request.Request(URL, data=data, headers={"Content-Type": "application/json"})
                    with urllib.request.urlopen(req, timeout=timeout) as r:
                        res = json.loads(r.read())
                appr = res.get("approved")
                pp = res.get("production_path") or ""
                em = (res.get("metrics") or {}).get("execution_time", {})
                gain = em.get("improvement_pct") if em.get("improvement_pct") is not None else em.get("improvement_lower_bound_pct")
                it = (res.get("metrics") or {}).get("reflection_iterations")
                techs = res.get("discovered_techniques") or []
                print(f"  {stem} run{i}: approved={appr} path={pp} gain={gain} iter={it} ({time.monotonic()-t0:.0f}s)")
                if techs:
                    print(f"      rule(s): {techs}")
                ok += 1
            except Exception as e:
                msg = str(e)[:200]
                elapsed = time.monotonic() - t0
                print(f"  {stem} run{i}: FAILED → {msg} ({elapsed:.0f}s)")
                if "timed out" in msg.lower() or "timeout" in msg.lower():
                    try:
                        from src.pipeline.discovery.suggestion_store import save_run
                        from src.pipeline.backends import get_db_type
                        save_run(suggestions=[], improvement_pct=None, raw_sql=sql, model=model,
                                 outcome="timeout", db_type=get_db_type(),
                                 rules_in_prompt=(["guided"] if arm == "guided" else None),
                                 inference_ms=round(elapsed * 1000, 1))
                    except Exception:
                        pass
                failures.append({"query": stem, "file": f, "model": model, "engine": engine,
                                 "arm": arm, "run": i, "error": msg})
                fail += 1
    if failures:
        os.makedirs(".cache", exist_ok=True)
        with open(FAIL_LOG, "a") as lg:
            for x in failures:
                lg.write(json.dumps(x) + "\n")
    print(f"\n== done: {ok} ok, {fail} failed"
          f"{f', {skipped} queries skipped (resume)' if resume else ''}"
          f"{f', {capped} CAPPED by the attempt ceiling (report their reduced n)' if capped else ''} ==")
    if failures:
        bad = sorted({x["query"] for x in failures})
        print(f"failures logged in {FAIL_LOG}. queries: {bad}")
        print(f"→ re-run only them after fixing: python scripts/run_matrix.py --runs {runs} --only {' '.join(bad)}")

    if ok == 0 and fail:
        print("NO run was measured and there were FAILURES — exiting with code 2 so the chain does NOT treat this as complete.")
        return 2
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--dirs", nargs="*", default=["curated", "heldout", "non-curated"])
    ap.add_argument("--only", nargs="*", default=None, help="query stems (e.g.: q5 13d)")
    ap.add_argument("--timeout", type=int, default=2400, help="timeout per request in s (slow models)")
    ap.add_argument("--preflight", action="store_true", help="only EXPLAIN each query (finds dialect breakage, no LLM)")
    ap.add_argument("--resume", action="store_true", help="skips queries that already have --runs runs in the store for this (model, engine, arm); re-runs only what's missing")
    ap.add_argument("--stream", action="store_true", help="use /pipeline/stream and print each node LIVE (schema_analyst → architect → executor) instead of the blocking POST")
    ap.add_argument("--benchmark", choices=["tpcds", "job", "both", "auto"], default="auto",
                    help="which benchmark to run (TPC-DS and JOB are in separate DBs); auto = detect from DB_URI")
    args = ap.parse_args()

    bench = args.benchmark if args.benchmark != "auto" else "auto"
    files = _collect(args.dirs, args.only, bench if bench != "auto" else None)
    if not files:
        print("no queries found (check --dirs/--only)."); return
    rc = (preflight if args.preflight else lambda fs: matrix(fs, args.runs, args.timeout, args.resume, args.stream))(files)
    sys.exit(rc or 0)


if __name__ == "__main__":
    main()
