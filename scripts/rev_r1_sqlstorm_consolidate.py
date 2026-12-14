"""Consolidation of Step 3B (SQLStorm TPC-DS, 40 queries × n=3 × 2 arms). Reads only the stores and the manifest.

No database, no LLM, no server.

Rules (pre-defined in `step3_sqlstorm_generalization.md` §4):
  - CLIENT timeout marker (outcome=timeout, writer=None, empty errors) ⇒ DROPPED; the server's real record
    counts (ss_20186 run1, ss_21190 run2) or the repetition (ss_25074 run1).
  - remaining `timeout` = the LAST FIND pass blew past ARCHITECT_TIMEOUT_S=450 (input_router._classify_outcome).
  - coverage = queries with ≥1 `rewrite_correct` / 40; acceptance = `rewrite_correct` / runs.
  - gain = median [IQR] of `metrics.execution_time.improvement_pct` (measured); lower bound reported separately.
  - full SF20 = same criterion as T7 (no `original_floor_ms`, no `float_sensitive_sf1_only`).
  - >100 rows = `rows` measured by the filter at SF20 (manifest `selection.queries`).
"""
import collections, glob, json, statistics as st

MAN = "documentation/experiments/revision_edbt27/sqlstorm_tpcds_candidates.json"
FIX_TS = "2026-12-06T08:00"     # fix of the FIND counter (_strategy_counters)
FIND_TIMEOUT_MS = 450_000


def norm(s):
    return " ".join((s or "").split())


def pct(v, q):
    v = sorted(v); k = (len(v) - 1) * q; f = int(k)
    return v[f] + (v[min(f + 1, len(v) - 1)] - v[f]) * (k - f)


def fmt(v):
    if not v:
        return "—"
    if len(v) == 1:
        return f"{v[0]:.1f}% (n=1)"
    return f"{st.median(v):.1f}% [{pct(v, .25):.1f}–{pct(v, .75):.1f}] (n={len(v)})"


def main():
    sel = json.load(open(MAN))["selection"]["queries"]
    meta = {}
    for q in sel:
        sid = "ss_" + q["query"].replace(".sql", "")
        sql = json.load(open(f"queries/sqlstorm/TPCDS/{sid}.json"))["sql"]
        meta[norm(sql)] = (sid, q["rows"], q["more_than_100_rows"])
    big = {v[0] for v in meta.values() if v[2]}
    print(f"queries: {len(meta)} · with >100 rows at SF20: {len(big)}\n")

    # records without raw_sql (client markers) are mapped by the query_hash of the other records
    h2s = {}
    for f in glob.glob(".cache/suggestions_rev_r1_sqlstorm_*/*.json"):
        r = json.load(open(f))
        if norm(r.get("raw_sql")) in meta:
            h2s[r["query_hash"]] = meta[norm(r["raw_sql"])][0]
    res = {}
    for arm in ("aided", "raw"):
        per = collections.defaultdict(list); markers = []
        for f in sorted(glob.glob(f".cache/suggestions_rev_r1_sqlstorm_{arm}/*.json")):
            r = json.load(open(f))
            sid = h2s[r["query_hash"]]
            if r["outcome"] == "timeout" and not r.get("writer") and not r.get("errors"):
                markers.append((sid, r["timestamp"][:19])); continue
            per[sid].append(r)
        runs = [r for v in per.values() for r in v]
        oc = collections.Counter(r["outcome"] for r in runs)
        cov = {s for s, v in per.items() if any(r["outcome"] == "rewrite_correct" for r in v)}
        g, lb, g20 = [], [], []; land20 = 0; cov20 = set()
        for s, v in per.items():
            for r in v:
                if r["outcome"] != "rewrite_correct":
                    continue
                e = (r.get("metrics") or {}).get("execution_time") or {}
                sf20 = not e.get("original_floor_ms") and not r.get("float_sensitive_sf1_only")
                if e.get("improvement_pct") is not None:
                    g.append(e["improvement_pct"])
                    if sf20:
                        g20.append(e["improvement_pct"])
                elif e.get("improvement_lower_bound_pct") is not None:
                    lb.append(e["improvement_lower_bound_pct"])
                if sf20:
                    land20 += 1; cov20.add(s)
        # >100 rows
        rb = [r for s, v in per.items() if s in big for r in v]
        ocb = collections.Counter(r["outcome"] for r in rb)
        covb = {s for s in cov if s in big}
        # check of the pre-fix passes (Aided only): total FIND > attempts × 450 s ⇒ extra pass confirmed
        extra = []
        for s, v in per.items():
            for r in v:
                if r["timestamp"] >= FIX_TS:
                    continue
                m = r.get("metrics") or {}
                find_ms = (m.get("total_inference_ms") or 0) - (m.get("writer_inference_ms") or 0) \
                    - (m.get("labeler_inference_ms") or 0) - (m.get("index_advisor_inference_ms") or 0)
                if find_ms > (r.get("strategy_attempts") or 1) * FIND_TIMEOUT_MS:
                    extra.append((s, r["outcome"], r.get("strategy_attempts"), round(find_ms / 1000)))
        pre = sum(1 for r in runs if r["timestamp"] < FIX_TS)
        res[arm] = dict(runs=len(runs), q=len(per), cov=len(cov), cov20=len(cov20), land=oc["rewrite_correct"],
                        land20=land20, oc=oc, g=g, lb=lb, g20=g20, markers=markers, nb=len(rb), ocb=ocb,
                        covb=len(covb), extra=extra, pre=pre,
                        n_per_q=collections.Counter(len(v) for v in per.values()))

    print("| | Aided-Cloud | Raw |\n|---|---|---|")
    A, R = res["aided"], res["raw"]
    row = lambda k, f: print(f"| {k} | {f(A)} | {f(R)} |")
    row("runs (after removing client markers)", lambda x: f"{x['runs']} ({x['q']} queries; runs/query {dict(x['n_per_q'])})")
    row("client markers removed", lambda x: ", ".join(f"{s} {t}" for s, t in x["markers"]) or "—")
    row("**coverage k/40**", lambda x: f"**{x['cov']}/40**")
    row("coverage, full SF20 only", lambda x: f"{x['cov20']}/40")
    row("**acceptance m/120**", lambda x: f"**{x['land']}/{x['runs']}**")
    row("acceptance, full SF20 only", lambda x: f"{x['land20']}/{x['runs']}")
    for o in ("rewrite_correct", "no_gain", "equivalence_failed_semantic", "equivalence_failed_structural",
              "mechanics_failed", "timeout", "unverified"):
        row(f"`{o}`", lambda x, o=o: x["oc"].get(o, 0))
    row("**measured gain, median [IQR]**", lambda x: f"**{fmt(x['g'])}**")
    row("measured gain, full SF20 only", lambda x: fmt(x["g20"]))
    row("lands with a lower bound only", lambda x: f"{len(x['lb'])}" + (f" (median {st.median(x['lb']):.1f}%)" if x["lb"] else ""))
    row("queries >100 rows: coverage", lambda x: f"{x['covb']}/{len(big)}")
    row("queries >100 rows: runs", lambda x: x["nb"])
    row("queries >100 rows: `equivalence_failed_semantic`", lambda x: x["ocb"].get("equivalence_failed_semantic", 0))
    row("queries >100 rows: `rewrite_correct`", lambda x: x["ocb"].get("rewrite_correct", 0))
    row("queries ≤100 rows: `equivalence_failed_semantic`",
        lambda x: x["oc"].get("equivalence_failed_semantic", 0) - x["ocb"].get("equivalence_failed_semantic", 0))
    row("pre-fix FIND runs", lambda x: x["pre"])
    row("pre-fix with a confirmed extra FIND pass", lambda x: x["extra"] or "0")


if __name__ == "__main__":
    main()
